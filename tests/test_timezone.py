"""时区：进程时区必须钉在 +08（SRS 8.1）。

2026-12-29 线上实测的问题：托管平台（Altare）跑在境外，容器预设 ``TZ=UTC``，
而代码写的是 ``os.environ.setdefault("TZ", "Asia/Shanghai")``——``setdefault``
不会覆盖已经存在的环境变量，于是进程一直跑在 UTC。

项目里有两套时钟：

  * ``app/models/base.py`` 的 ``now()``：写死 +08，与宿主机无关；
  * SQLite 的 ``datetime('now','localtime')``：用**宿主机**时区。
    ``database/schema.sql`` 里 39 个列默认值和 11 个 ``updated_at`` 触发器
    都靠它写时间戳。

差 8 小时不是"显示不好看"，是逻辑失灵：登录锁定、IP 限流、订单超时这些
"拿库里时间戳跟当前时间比"的判断会整个判错（线上实测：连错 5 次密码也不锁，
本地对照组第 6 次就锁了）。

这个文件盯三件事：

  1. 环境里已经预设 ``TZ=UTC`` 时，应用也会强制把它拨回 +08；
  2. 拨回之后，SQLite 的 ``localtime`` 与应用层的 ``now()`` 说的是同一个时间；
  3. 迁移 005 能把宿主机时区写歪的历史时间戳拨回 +08，
     而在本来就是 +08 的机器上（本地开发库）什么也不动。
"""

from __future__ import annotations

import os
import sqlite3
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app.models.base import now_str
from app.utils.timezone import ensure_shanghai_tz
from database.migrations_runner import apply_pending

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCHEMA_SQL = PROJECT_ROOT / "database" / "schema.sql"
SEED_SQL = PROJECT_ROOT / "database" / "seed.sql"
MIGRATIONS_DIR = PROJECT_ROOT / "database" / "migrations"


# ------------------------------------------------------------
# 夹具
# ------------------------------------------------------------
@pytest.fixture()
def restore_tz():
    """改了进程时区要还原，别影响后面的测试。"""
    old = os.environ.get("TZ")
    yield
    if old is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = old
    time.tzset()


def _build_db(db_path: Path, version: int = 4) -> None:
    """按 schema.sql + seed.sql 建库，并把 user_version 设成指定的旧版本。

    version=4 是为了模拟"还没跑过 005 的旧库"。
    """
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(SCHEMA_SQL.read_text(encoding="utf-8"))
        conn.executescript(SEED_SQL.read_text(encoding="utf-8"))
        conn.execute(f"PRAGMA user_version = {version}")
        conn.commit()
    finally:
        conn.close()


def _rows(db_path: Path, sql: str) -> list[tuple]:
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


# ------------------------------------------------------------
# 一、进程时区
# ------------------------------------------------------------
def test_forced_to_plus8_even_when_env_presets_utc(restore_tz):
    """环境里预设了 TZ=UTC 也要强制拨回 +08（setdefault 不会覆盖，坑就在这）。"""
    os.environ["TZ"] = "UTC"
    time.tzset()
    assert datetime.now().astimezone().utcoffset() == timedelta(0)

    ensure_shanghai_tz()

    assert datetime.now().astimezone().utcoffset() == timedelta(hours=8)


def test_ensure_shanghai_tz_is_idempotent(restore_tz):
    """已经在 +08 时不该乱动。"""
    ensure_shanghai_tz()
    first = os.environ.get("TZ")

    ensure_shanghai_tz()

    assert datetime.now().astimezone().utcoffset() == timedelta(hours=8)
    assert os.environ.get("TZ") == first


def test_sqlite_localtime_agrees_with_app_now(restore_tz):
    """拨回之后，两套时钟必须说同一个时间——这是整个问题的验收点。"""
    ensure_shanghai_tz()

    conn = sqlite3.connect(":memory:")
    db_local = conn.execute("SELECT datetime('now','localtime')").fetchone()[0]
    conn.close()

    drift = abs(
        (datetime.fromisoformat(db_local) - datetime.fromisoformat(now_str())).total_seconds()
    )
    assert drift < 5, f"数据库本地时与应用层差了 {drift} 秒"


# ------------------------------------------------------------
# 二、历史数据迁移
# ------------------------------------------------------------
def test_migration_shifts_timestamps_written_by_utc_host(restore_tz, tmp_path):
    """宿主机是 UTC 时，迁移把写歪的时间戳拨回 +08。"""
    os.environ["TZ"] = "UTC"
    time.tzset()

    db_path = tmp_path / "utc.db"
    _build_db(db_path, version=4)

    conn = sqlite3.connect(db_path)
    try:
        # 一行"从没被动过"的用户：created_at / updated_at 都是数据库默认值写的（UTC）
        conn.execute(
            "INSERT INTO users (student_no, nickname, password_hash) "
            "VALUES ('20240001', '阿林', 'x')"
        )
        # 一行"被 ORM 改过"的用户：updated_at 是应用层写的（+08），比 created_at 晚
        conn.execute(
            "INSERT INTO users (student_no, nickname, password_hash, created_at, updated_at) "
            "VALUES ('20240002', '小周', 'x', '2026-12-29 10:00:00', '2026-12-29 18:00:00')"
        )
        conn.commit()
        before = conn.execute(
            "SELECT student_no, created_at, updated_at FROM users ORDER BY student_no"
        ).fetchall()
    finally:
        conn.close()

    applied = apply_pending(db_path, MIGRATIONS_DIR)
    assert "005_fix_timezone.sql" in applied

    after = dict(
        (row[0], (row[1], row[2]))
        for row in _rows(
            db_path, "SELECT student_no, created_at, updated_at FROM users ORDER BY student_no"
        )
    )
    before_map = {row[0]: (row[1], row[2]) for row in before}

    def plus8(stamp: str) -> str:
        return (
            datetime.fromisoformat(stamp) + timedelta(hours=8)
        ).strftime("%Y-%m-%d %H:%M:%S")

    # 数据库默认值写的（UTC）→ 拨 +8 小时
    assert after["20240001"][0] == plus8(before_map["20240001"][0])
    assert after["20240001"][1] == plus8(before_map["20240001"][1])
    # 这一行的 updated_at 是应用层写的（本来就是 +08）→ 不动；
    # created_at 是数据库默认值写的（UTC）→ 要拨
    assert after["20240002"][0] == plus8(before_map["20240002"][0])
    assert after["20240002"][1] == before_map["20240002"][1]

    # 拨完之后，同一行里 updated_at 不可能早于 created_at
    for student_no, (created, updated) in after.items():
        assert updated >= created, f"{student_no} 的 updated_at 早于 created_at"


def test_migration_leaves_local_plus8_database_untouched(restore_tz, tmp_path):
    """本地开发机本来就是 +08，迁移一个字都不能改。"""
    os.environ["TZ"] = "Asia/Shanghai"
    time.tzset()

    db_path = tmp_path / "local.db"
    _build_db(db_path, version=4)

    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "INSERT INTO users (student_no, nickname, password_hash) "
            "VALUES ('20240001', '阿林', 'x')"
        )
        conn.commit()
        before = conn.execute(
            "SELECT created_at, updated_at FROM users WHERE student_no = '20240001'"
        ).fetchone()
    finally:
        conn.close()

    applied = apply_pending(db_path, MIGRATIONS_DIR)
    assert "005_fix_timezone.sql" in applied

    after = _rows(
        db_path, "SELECT created_at, updated_at FROM users WHERE student_no = '20240001'"
    )[0]
    assert after == before


def test_migration_restores_updated_at_triggers(restore_tz, tmp_path):
    """迁移期间摘掉的 10 个触发器要原样装回去（别手抖抄错）。"""
    os.environ["TZ"] = "UTC"
    time.tzset()

    db_path = tmp_path / "utc3.db"
    _build_db(db_path, version=4)

    reference = tmp_path / "reference.db"
    _build_db(reference, version=5)

    apply_pending(db_path, MIGRATIONS_DIR)

    def triggers_of(path: Path) -> dict[str, str]:
        conn = sqlite3.connect(path)
        try:
            rows = conn.execute(
                "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' ORDER BY name"
            ).fetchall()
        finally:
            conn.close()
        return {name: " ".join(sql.split()) for name, sql in rows}

    assert triggers_of(db_path) == triggers_of(reference)


def test_updated_at_trigger_still_works_after_migration(restore_tz, tmp_path):
    """迁移完，裸 SQL 更新仍然会自动补 updated_at（触发器没被弄丢）。"""
    os.environ["TZ"] = "UTC"
    time.tzset()

    db_path = tmp_path / "utc4.db"
    _build_db(db_path, version=4)
    apply_pending(db_path, MIGRATIONS_DIR)

    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "INSERT INTO users (student_no, nickname, password_hash) "
            "VALUES ('20240001', '阿林', 'x')"
        )
        conn.commit()
        before = conn.execute(
            "SELECT updated_at FROM users WHERE student_no = '20240001'"
        ).fetchone()[0]
        # 裸 SQL 更新（不带 updated_at）→ 触发器该补上
        # 时间戳只精确到秒，等一下再改，否则前后两秒是同一个值、看不出触发器动手了
        time.sleep(1.1)
        conn.execute("UPDATE users SET nickname = '改了' WHERE student_no = '20240001'")
        conn.commit()
        after = conn.execute(
            "SELECT updated_at FROM users WHERE student_no = '20240001'"
        ).fetchone()[0]
    finally:
        conn.close()

    assert after != before
    assert after >= before


def test_migration_shifts_seed_announcement_published_at(restore_tz, tmp_path):
    """种子公告的 published_at 是裸 SQL 写的（宿主机时区），要跟着拨。"""
    os.environ["TZ"] = "UTC"
    time.tzset()

    db_path = tmp_path / "utc2.db"
    _build_db(db_path, version=4)

    before = _rows(
        db_path,
        "SELECT title, created_at, published_at FROM announcements ORDER BY id",
    )
    assert before, "种子里应该有公告"

    apply_pending(db_path, MIGRATIONS_DIR)

    after = _rows(
        db_path,
        "SELECT title, created_at, published_at FROM announcements ORDER BY id",
    )
    for (title, created_before, published_before), (_, created_after, published_after) in zip(
        before, after
    ):
        # 种子那几条 published_at 与 created_at 是同一秒求值的，
        # 拨正之后两者仍然相等，而且都晚了 8 小时
        assert published_before == created_before
        assert published_after == created_after
        assert created_after > created_before
