"""pytest 公共夹具。

测试库用 schema.sql + seed.sql 现建，**不**用 db.create_all()——
结构永远来自 schema.sql，与生产一致（与 database/migrations/README.md 的口径一致）。

关于多个客户端的隔离（踩过的坑）：
    app 夹具会一直持有一个 app 上下文，而 Flask 的 ``g`` 是 **app 上下文作用域**的，
    请求上下文发现已经有同 app 的 app 上下文时会直接复用，于是 Flask-Login 缓存的
    ``g._login_user`` 会在两个客户端之间互相串——“A 登录后，B 的请求也变成 A”。
    生产环境每个请求独立 push app 上下文，不会出现这个问题。

    所以除默认的 ``client`` 外，其它客户端请用 ``make_client`` 夹具创建，
    它会套一层独立的 app 上下文，并可顺带登录另一个账号。
"""

from __future__ import annotations

import sqlite3
import sys
from contextlib import contextmanager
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
def make_client(app):
    """创建与其它客户端互相隔离的测试客户端。

    用法::

        with make_client(("20240002", "campus123")) as other:
            other.get("/me")

    login_as 传 None 就不登录。
    """

    @contextmanager
    def _make(login_as: tuple[str, str] | None = None):
        with app.app_context():
            isolated = app.test_client()
            if login_as:
                isolated.post(
                    "/auth/login",
                    data={"identifier": login_as[0], "password": login_as[1]},
                )
            yield isolated

    return _make


@pytest.fixture()
def runner(app):
    return app.test_cli_runner()
