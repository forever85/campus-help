"""pytest 公共夹具。

测试库用 schema.sql + seed.sql 现建，**不**用 db.create_all()——
结构永远来自 schema.sql，与生产一致（与 database/migrations/README.md 的口径一致）。
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app import create_app  # noqa: E402
from app.extensions import db  # noqa: E402


def _build_test_db(db_path: Path) -> None:
    """按 schema.sql + seed.sql 建测试库。"""
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.executescript(
            (PROJECT_ROOT / "database" / "schema.sql").read_text(encoding="utf-8")
        )
        conn.executescript(
            (PROJECT_ROOT / "database" / "seed.sql").read_text(encoding="utf-8")
        )
        conn.commit()
    finally:
        conn.close()


@pytest.fixture()
def app(tmp_path):
    db_path = tmp_path / "campus_test.db"
    _build_test_db(db_path)

    application = create_app(
        "testing",
        config_overrides={
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path}",
            "WTF_CSRF_ENABLED": False,
            "SERVER_NAME": "localhost",
        },
    )

    with application.app_context():
        yield application
        db.session.remove()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def runner(app):
    return app.test_cli_runner()
