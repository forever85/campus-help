"""迁移执行器——``database/migrate.py`` 与应用启动自动补跑共用。

为什么抽出这个模块：
    Altare 这类托管平台没有 shell，Build command 又必须留空
    （见 database/migrations/README.md 与 README「服务器部署」），
    于是 ``database/migrate.py`` 没人跑得了。而表结构变更的批次如果
    不等迁移跑完就上线，新代码一 SELECT 新列就报 ``no such column``，
    整站 500——2026-12-29 第 4 批就撞上了这个。

    所以把"找出待执行的迁移并执行"这段逻辑抽出来，两处共用：
      * ``database/migrate.py``：手动执行（自建服务器的主路径）；
      * ``app/db_migrate.py``：应用启动时自动补跑（托管平台的兜底）。

**只依赖标准库**：``migrate.py`` 要能在没装 Flask 的机器上跑。

执行规则（与 migrate.py 原先的口径一致，务必一起改）：
    1. 迁移文件按文件名前缀的数字顺序执行，例如 001_xxx.sql、002_xxx.sql；
    2. 只执行编号大于数据库当前 ``PRAGMA user_version`` 的迁移；
    3. 每个迁移文件必须**自己**用 BEGIN TRANSACTION / COMMIT 包住所有 DDL
       与 DML——本模块无法代劳：``sqlite3.executescript()`` 在执行前会隐式提交
       当前事务，因此脚本中途失败时，失败点之前的语句已经落库，
       外层 ``rollback()`` 收不回来；
    4. 迁移成功后由本模块统一更新 ``PRAGMA user_version``（迁移文件内的写法
       仅作说明）。
"""

from __future__ import annotations

import os
import re
import sqlite3
import time
from pathlib import Path

MIGRATION_PATTERN = re.compile(r"^(\d+)_.*\.sql$")

# 跨进程迁移锁：放在库文件旁边（instance/ 被 gitignore，不进仓库）。
# 后缀跟库文件区分开，别被当成库。
MIGRATE_LOCK_SUFFIX = ".migrate.lock"
# 抢不到锁时最多等多久（秒）。超过就认为锁是残留的，强行接管。
LOCK_WAIT_SECONDS = 60.0

# 迁移文件必须自带事务：sqlite3.executescript() 在执行前会隐式提交，
# 中途失败时失败点之前的语句已经落库，靠外层 rollback() 收不回来。
# 这里只看真正的 "BEGIN TRANSACTION/IMMEDIATE/EXCLUSIVE"，避免误匹配触发器体内的 BEGIN。
TRANSACTION_RE = re.compile(
    r"^\s*BEGIN\s+(?:DEFERRED|IMMEDIATE|EXCLUSIVE|TRANSACTION)\b", re.I | re.M
)
COMMIT_RE = re.compile(r"^\s*COMMIT\b", re.I | re.M)


class MigrationError(RuntimeError):
    """迁移没跑成。调用方据此决定是中断还是只记日志。"""


def discover_migrations(migrations_dir: Path) -> list[tuple[int, Path]]:
    """返回按编号排序的迁移文件列表。"""
    if not migrations_dir.exists():
        return []
    found = []
    for path in migrations_dir.iterdir():
        match = MIGRATION_PATTERN.match(path.name)
        if match:
            found.append((int(match.group(1)), path))
    return sorted(found, key=lambda item: item[0])


def current_version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def pending_migrations(
    conn: sqlite3.Connection, migrations_dir: Path
) -> list[tuple[int, Path]]:
    """当前库还没跑过的迁移。"""
    version = current_version(conn)
    return [
        (num, path)
        for num, path in discover_migrations(migrations_dir)
        if num > version
    ]


def apply_migration(conn: sqlite3.Connection, num: int, path: Path) -> None:
    """执行一个迁移文件，并把它自己的事务提交掉。"""
    sql = path.read_text(encoding="utf-8")
    if not (TRANSACTION_RE.search(sql) and COMMIT_RE.search(sql)):
        raise MigrationError(
            f"{path.name}：文件内没有 BEGIN TRANSACTION ... COMMIT。"
            "本模块无法代它开启事务：sqlite3.executescript() 执行前会隐式提交，"
            "中途失败时失败点之前的语句已经落库，rollback() 收不回来。"
            "请在文件内用 BEGIN TRANSACTION / COMMIT 包住全部语句。"
        )
    try:
        conn.executescript(sql)
    except sqlite3.Error as exc:
        conn.rollback()
        raise MigrationError(f"{path.name}：{exc}") from exc
    conn.execute(f"PRAGMA user_version = {num}")
    conn.commit()


def apply_pending(db_path: Path, migrations_dir: Path) -> list[str]:
    """补跑所有待执行的迁移，返回实际执行了的文件名（按编号顺序）。

    **库文件不存在就直接返回空**——这里绝不创建库文件：
    空库要走 ``database/init_db.py``，那是另一条路径；
    托管平台上更不能由应用随手在旁边建一个空库出来。

    **同一时刻只允许一个进程跑迁移**（2026-12-29 线上踩过）：
    托管平台用 gunicorn 起 2 个 worker，两个进程会**同时**跑启动迁移，
    谁都没来得及把 ``user_version`` 推进去，于是同一条迁移被执行了两遍。
    结构迁移第二遍会撞 "duplicate column name" 而报错（被下面的
    版本号检查兜住），但**数据迁移不会报错**——它会安安静静地做两遍，
    线上历史时间戳就被多拨了 8 小时。

    所以这里加一把跨进程的锁：抢不到锁的进程等另一个跑完，
    等不到（对方崩了、锁文件残留）就按超时强行接管。
    """
    if not db_path.is_file():
        return []

    lock_path = db_path.with_name(db_path.name + MIGRATE_LOCK_SUFFIX)
    deadline = time.monotonic() + LOCK_WAIT_SECONDS
    while not _acquire_lock(lock_path):
        # 别的进程正在迁移。等它把版本号推进上去就轮到我们了。
        if _version_reached(db_path, migrations_dir):
            return []
        if time.monotonic() > deadline:
            # 锁可能是上次进程崩了留下的残留：超时后强行接管。
            try:
                lock_path.unlink()
            except FileNotFoundError:
                pass
            deadline = time.monotonic() + LOCK_WAIT_SECONDS
            continue
        time.sleep(0.2)

    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        applied: list[str] = []
        for num, path in pending_migrations(conn, migrations_dir):
            try:
                apply_migration(conn, num, path)
            except MigrationError:
                # 多 worker 同时启动时，可能另一个进程刚把同一个迁移跑掉了。
                # 这时以数据库里的实际版本号为准，别把它当成故障报出去。
                if current_version(conn) >= num:
                    continue
                raise
            applied.append(path.name)
        return applied
    finally:
        conn.close()
        try:
            lock_path.unlink()
        except FileNotFoundError:
            pass


def _acquire_lock(lock_path: Path) -> bool:
    """抢迁移锁。抢到返回 True，已经有人拿着返回 False。"""
    try:
        fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False
    try:
        os.write(fd, str(os.getpid()).encode("ascii"))
    finally:
        os.close(fd)
    return True


def _version_reached(db_path: Path, migrations_dir: Path) -> bool:
    """库是不是已经到最新迁移了（另一个进程刚跑完）。

    对方正在写库时读版本号可能被锁住（WAL 模式下不会，别的模式会），
    读不到就当"还没到"，继续等——等不到就超时接管。
    """
    try:
        conn = sqlite3.connect(db_path, timeout=1.0)
    except sqlite3.Error:  # pragma: no cover - 连不上就当没到
        return False
    try:
        return not pending_migrations(conn, migrations_dir)
    except sqlite3.Error:
        return False
    finally:
        conn.close()
