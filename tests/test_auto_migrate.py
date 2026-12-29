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


def _old_db(path: Path) -> None:
    """造一个"还没跑最新迁移"的库：把最新迁移加的列去掉、版本号退回去。

    这里用"按 schema.sql 建库再回退"来模拟旧库，比手写一份旧结构可靠：
    结构只有一处来源（schema.sql）。
    """
    schema_sql = (PROJECT_ROOT / "database" / "schema.sql").read_text(encoding="utf-8")
    conn = _build_db(path, schema_sql)
    latest = _latest_migration_number()
    assert latest == 4, (
        f"最新迁移已经不是 004 了（现在是 {latest}），"
        "这个回退方式要跟着改——它假设最新迁移加的是 users.contact_visibility"
    )
    conn.execute("ALTER TABLE users DROP COLUMN contact_visibility")
    conn.execute(f"PRAGMA user_version = {latest - 1}")
    conn.commit()
    conn.close()


# ------------------------------------------------------------
# 迁移执行器本身
# ------------------------------------------------------------
def test_apply_pending_runs_the_pending_migration(tmp_path):
    """v3 的库上跑一次，列和版本号都要到位。"""
    db_path = tmp_path / "campus.db"
    _old_db(db_path)

    applied = apply_pending(db_path, MIGRATIONS_DIR)
    assert applied == ["004_add_user_contact_visibility.sql"]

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
    (bad_dir / "005_bad.sql").write_text(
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
