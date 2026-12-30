"""启动时自动补跑数据库迁移（托管平台没有 shell 时的兜底）。

背景：Altare 上 Build command 必须留空，没人跑得了 database/migrate.py；
改表结构的批次不等迁移跑完就上线，新代码一 SELECT 新列就报 no such column，
整站 500。所以应用启动时要自己把待执行的迁移补上。

这里盯住的是三条硬约束：
  * 只补跑编号大于 user_version 的迁移，不建表；
  * 库文件不存在就跳过，**绝不新建空库**；
  * 迁移失败只记日志，应用照常启动（/health 还得能用）。
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from database.migrations_runner import (  # noqa: E402
    MigrationError,
    apply_pending,
    discover_migrations,
)

MIGRATIONS_DIR = PROJECT_ROOT / "database" / "migrations"


def _build_db(path: Path, schema_sql: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.executescript(schema_sql)
    conn.commit()
    return conn


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _latest_migration_number() -> int:
    return max(num for num, _ in discover_migrations(MIGRATIONS_DIR))


def _latest_migration_name() -> str:
    latest = _latest_migration_number()
    return [path.name for num, path in discover_migrations(MIGRATIONS_DIR) if num == latest][0]


def _old_db(path: Path) -> None:
    """造一个"还没跑最新迁移"的库：按 schema.sql 建库，再把版本号退回去。

    这里用"按 schema.sql 建库再回退"来模拟旧库，比手写一份旧结构可靠：
    结构只有一处来源（schema.sql）。
    版本号退回去就够了——最新迁移是加列（004）还是改数据（005）都一样，
    迁移执行器只认编号。
    """
    schema_sql = (PROJECT_ROOT / "database" / "schema.sql").read_text(encoding="utf-8")
    conn = _build_db(path, schema_sql)
    latest = _latest_migration_number()
    conn.execute(f"PRAGMA user_version = {latest - 1}")
    conn.commit()
    conn.close()


# ------------------------------------------------------------
# 迁移执行器本身
# ------------------------------------------------------------
def test_apply_pending_runs_the_pending_migration(tmp_path):
    """旧库上跑一次，待执行的那条迁移要真的执行，版本号也要跟上。"""
    db_path = tmp_path / "campus.db"
    _old_db(db_path)

    applied = apply_pending(db_path, MIGRATIONS_DIR)
    assert applied == [_latest_migration_name()]

    conn = sqlite3.connect(db_path)
    try:
        assert "contact_visibility" in _columns(conn, "users")
        assert conn.execute("PRAGMA user_version").fetchone()[0] == (
            _latest_migration_number()
        )
    finally:
        conn.close()


def test_apply_pending_is_a_noop_when_already_current(tmp_path):
    """已经是最新的库，不该重复执行。"""
    db_path = tmp_path / "campus.db"
    schema_sql = (PROJECT_ROOT / "database" / "schema.sql").read_text(encoding="utf-8")
    conn = _build_db(db_path, schema_sql)
    conn.close()

    assert apply_pending(db_path, MIGRATIONS_DIR) == []


def test_apply_pending_does_not_create_a_missing_db(tmp_path):
    """库文件不存在时直接跳过——绝不能新建空库顶掉真库。"""
    db_path = tmp_path / "not_there.db"
    assert apply_pending(db_path, MIGRATIONS_DIR) == []
    assert not db_path.exists()


def test_migration_file_without_own_transaction_is_refused(tmp_path):
    """没有自带事务的迁移文件要拒绝执行。"""
    db_path = tmp_path / "campus.db"
    conn = _build_db(
        db_path,
        (PROJECT_ROOT / "database" / "schema.sql").read_text(encoding="utf-8"),
    )
    conn.close()

    bad_dir = tmp_path / "migrations"
    bad_dir.mkdir()
    # 编号要比库里的 user_version 大，才会被当成待执行的迁移
    bad_name = f"{_latest_migration_number() + 1:03d}_bad.sql"
    (bad_dir / bad_name).write_text(
        "ALTER TABLE users ADD COLUMN bad TEXT;\n", encoding="utf-8"
    )

    with pytest.raises(MigrationError) as excinfo:
        apply_pending(db_path, bad_dir)
    assert "BEGIN TRANSACTION" in str(excinfo.value)


# ------------------------------------------------------------
# 应用启动时自动补跑
# ------------------------------------------------------------
def test_app_startup_applies_pending_migration(tmp_path):
    """create_app 之后，旧库应该已经被补上迁移了。"""
    db_path = tmp_path / "campus.db"
    _old_db(db_path)

    from app import create_app

    app = create_app(
        "testing",
        config_overrides={
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path}",
            "WTF_CSRF_ENABLED": False,
        },
    )

    conn = sqlite3.connect(db_path)
    try:
        assert "contact_visibility" in _columns(conn, "users")
        assert conn.execute("PRAGMA user_version").fetchone()[0] == (
            _latest_migration_number()
        )
    finally:
        conn.close()


def test_app_startup_does_not_create_a_missing_db(tmp_path):
    """库文件不在时，应用启动不能把它建出来。"""
    db_path = tmp_path / "missing.db"

    from app import create_app

    create_app(
        "testing",
        config_overrides={
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path}",
            "WTF_CSRF_ENABLED": False,
        },
    )

    assert not db_path.exists()


def test_schema_user_version_matches_latest_migration():
    """schema.sql 的 user_version 必须等于最新迁移编号。

    对不上会有两种坏结果：
      * 偏小 -> 新建的库会被 migrate.py 当成"落后"，把已经包含在
        schema.sql 里的迁移再跑一遍，撞 duplicate column name；
      * 偏大 -> 真实的旧库永远等不到那一条迁移。
    """
    import re

    schema_sql = (PROJECT_ROOT / "database" / "schema.sql").read_text(encoding="utf-8")
    match = re.search(r"PRAGMA user_version\s*=\s*(\d+)", schema_sql)
    assert match, "schema.sql 里没有 PRAGMA user_version"
    assert int(match.group(1)) == _latest_migration_number()


# ------------------------------------------------------------
# 多 worker 同时启动：迁移只能跑一遍
# ------------------------------------------------------------
def test_concurrent_startup_migrations_run_only_once(tmp_path):
    """两个进程同时跑启动迁移时，同一条迁移只该执行一遍。

    2026-12-29 线上踩过：托管平台用 gunicorn 起 2 个 worker，两个进程同时
    跑启动迁移，谁都没来得及把 user_version 推进去，于是同一条迁移被执行了两遍。
    结构迁移第二遍会撞 "duplicate column name" 报错（还有版本号检查兜底），
    但**数据迁移不会报错**——它安安静静地做两遍，线上时间戳就多拨了 8 小时。
    """
    import subprocess
    import sys
    import textwrap

    db_path = tmp_path / "campus.db"
    conn = _build_db(
        db_path,
        (PROJECT_ROOT / "database" / "schema.sql").read_text(encoding="utf-8"),
    )
    conn.execute("CREATE TABLE _counter (n INTEGER NOT NULL)")
    conn.execute("INSERT INTO _counter (n) VALUES (0)")
    conn.execute("PRAGMA user_version = 4")
    conn.commit()
    conn.close()

    mig_dir = tmp_path / "migrations"
    mig_dir.mkdir()
    # 迁移里塞一段耗时的计算，把竞态窗口撑到秒级——不然两个进程很容易错开
    (mig_dir / "005_count.sql").write_text(
        textwrap.dedent(
            """
            BEGIN TRANSACTION;
            UPDATE _counter SET n = n + 1;
            WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c WHERE x < 3000000)
            SELECT count(*) FROM c;
            COMMIT;
            """
        ).strip(),
        encoding="utf-8",
    )

    script = textwrap.dedent(
        f"""
        import sys
        sys.path.insert(0, {str(PROJECT_ROOT)!r})
        from pathlib import Path
        from database.migrations_runner import apply_pending
        apply_pending(Path({str(db_path)!r}), Path({str(mig_dir)!r}))
        """
    ).strip()

    procs = [subprocess.Popen([sys.executable, "-c", script]) for _ in range(2)]
    for proc in procs:
        assert proc.wait(timeout=120) == 0

    conn = sqlite3.connect(db_path)
    try:
        assert conn.execute("SELECT n FROM _counter").fetchone()[0] == 1, (
            "同一条迁移被执行了不止一遍——多 worker 同时启动时的竞态没挡住"
        )
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 5
    finally:
        conn.close()
