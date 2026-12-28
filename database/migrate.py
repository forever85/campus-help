"""
校园帮数据库迁移脚本
用法：
    python database/migrate.py                  # 对 instance/campus.db 应用待执行的迁移
    python database/migrate.py --db data/app.db
    python database/migrate.py --status         # 只查看当前版本与待执行迁移

规则：
    1. 迁移文件按文件名前缀的数字顺序执行，例如 001_xxx.sql、002_xxx.sql；
    2. 只执行编号大于数据库当前 PRAGMA user_version 的迁移；
    3. 每个迁移文件在**自己的文件内**需要用 BEGIN TRANSACTION / COMMIT 包住所有 DDL
       与 DML——本脚本无法代劳：sqlite3.executescript() 在执行前会隐式提交当前事务，
       因此脚本中途失败时，失败点之前的语句已经落库，本脚本的 rollback() 收不回来。
       迁移文件必须自带事务，才能保证要么整份生效、要么整份不生效；
    4. 迁移成功后由本脚本统一更新 PRAGMA user_version（迁移文件内的写法仅作说明）。
       注意：因为第 3 条，user_version 的更新在文件自带事务提交之后单独执行，
       所以“迁移成功但进程被强杀”这种极端情况下可能漏更新，重跑即可（脚本按编号去重）。

新建空库请直接使用 init_db.py（会直接执行最新的 schema.sql），不需要再跑迁移。
"""

import argparse
import os
import re
import sqlite3
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent
MIGRATIONS_DIR = BASE_DIR / "migrations"


def default_db_path() -> Path:
    """默认迁移哪个库。

    优先看 DATABASE_URL，口径与 app/config.py 的 resolve_db_url 一致：
      * sqlite:///<相对路径>  -> 相对路径按**项目根**解析
      * sqlite:////<绝对路径> -> 原样使用
      * 裸路径                 -> 当 SQLite 文件处理
    没配就退回 instance/campus.db。
    """
    raw = (os.environ.get("DATABASE_URL") or "").strip()
    if raw:
        value = raw if "://" in raw else f"sqlite:///{raw}"
        if not value.startswith("sqlite:///"):
            print(f"DATABASE_URL 不是 SQLite 文件库（{raw}），本脚本不适用。")
            sys.exit(0)
        path_text = value[len("sqlite:///"):]
        candidate = Path(path_text)
        if not candidate.is_absolute():
            candidate = PROJECT_ROOT / candidate
        return candidate
    return PROJECT_ROOT / "instance" / "campus.db"

MIGRATION_PATTERN = re.compile(r"^(\d+)_.*\.sql$")

# 迁移文件必须自带事务：sqlite3.executescript() 在执行前会隐式提交，
# 中途失败时失败点之前的语句已经落库，靠本脚本 rollback() 收不回来。
# 这里只看真正的 "BEGIN TRANSACTION/IMMEDIATE/EXCLUSIVE"，避免误匹配触发器体内的 BEGIN。
TRANSACTION_RE = re.compile(r"^\s*BEGIN\s+(?:DEFERRED|IMMEDIATE|EXCLUSIVE|TRANSACTION)\b", re.I | re.M)
COMMIT_RE = re.compile(r"^\s*COMMIT\b", re.I | re.M)


def discover_migrations() -> list[tuple[int, Path]]:
    """返回按编号排序的迁移文件列表。"""
    if not MIGRATIONS_DIR.exists():
        return []
    found = []
    for path in MIGRATIONS_DIR.iterdir():
        match = MIGRATION_PATTERN.match(path.name)
        if match:
            found.append((int(match.group(1)), path))
    return sorted(found, key=lambda item: item[0])


def current_version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def main() -> None:
    parser = argparse.ArgumentParser(description="应用校园帮数据库迁移")
    parser.add_argument(
        "--db",
        default=str(default_db_path()),
        help="数据库文件路径，默认取 DATABASE_URL，没有则用 instance/campus.db",
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="只显示当前版本与待执行迁移，不实际执行",
    )
    args = parser.parse_args()

    db_path = Path(args.db)
    if not db_path.exists():
        print(f"数据库不存在：{db_path}")
        print("新建数据库请执行：python database/init_db.py")
        sys.exit(1)

    migrations = discover_migrations()
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        version = current_version(conn)
        pending = [(num, path) for num, path in migrations if num > version]

        print(f"数据库：{db_path}")
        print(f"当前版本：{version}，迁移文件 {len(migrations)} 个，待执行 {len(pending)} 个")
        for num, path in pending:
            print(f"  - {path.name}")
        if not pending:
            print("没有待执行的迁移。")
            return
        if args.status:
            return

        for num, path in pending:
            print(f"\n执行迁移 {path.name} ...")
            sql = path.read_text(encoding="utf-8")
            if not (TRANSACTION_RE.search(sql) and COMMIT_RE.search(sql)):
                print(f"[失败] {path.name}：文件内没有 BEGIN TRANSACTION ... COMMIT。")
                print("        本脚本无法代它开启事务：sqlite3.executescript() 执行前会隐式提交，")
                print("        中途失败时失败点之前的语句已经落库，rollback() 收不回来。")
                print("        请在文件内用 BEGIN TRANSACTION / COMMIT 包住全部语句后重试；")
                print("        涉及重建表、需要临时关外键时的写法见 002_add_governance_tables.sql。")
                sys.exit(1)
            try:
                conn.executescript(sql)
            except sqlite3.Error as exc:
                conn.rollback()
                print(f"[失败] {path.name}：{exc}")
                print("已回滚该文件事务内未提交的改动；请确认数据库状态后再重试。")
                sys.exit(1)
            conn.execute(f"PRAGMA user_version = {num}")
            conn.commit()
            print(f"[OK] {path.name} 执行完成，user_version = {num}")

        print("\n全部迁移执行完毕。")
        print("请同步更新 schema.sql、seed.sql、check_schema.py 与数据字典.md。")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
