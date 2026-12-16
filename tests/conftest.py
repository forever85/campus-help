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
from flask import g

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
    """默认客户端。**必须**也走 _IsolatedClient，否则它会缓存住第一个用户的身份。"""
    return _IsolatedClient(app.test_client())


class _IsolatedClient:
    """包装 flask 测试客户端：每次请求前清掉 app 上下文级别的缓存。

    为什么必须清：
      * Flask-Login 0.6.3 的 ``_load_user`` 是**惰性**的——只有 ``g`` 里没有
        ``_login_user`` 时才重新从 session 加载（见 flask_login.utils._get_user）。
        夹具一直持有一个 app 上下文，于是第二个请求会直接复用第一个请求缓存的
        用户身份，表现为“A 登录后 B 也变成 A”。
      * SQLAlchemy 的 session 同理，会读到旧快照。

    生产环境每个请求独立 push 一个 app 上下文，两者都不存在这个问题。
    """

    _METHODS = ("get", "post", "put", "patch", "delete", "head", "options", "open")

    def __init__(self, client):
        self._client = client

    def _fresh(self):
        """清掉 app 上下文级别的缓存，让下一次请求看到最新状态。

        只做 expire_all()，不做 session.remove()——remove() 会把测试里已经持有的
        对象实例变成 detached，之后再访问属性就报 DetachedInstanceError。
        expire_all() 只是把对象标记为过期，下次访问会重新查库，既有最新值又不会 detach。
        """
        db.session.expire_all()
        g.pop("_login_user", None)

    def __getattr__(self, name):
        return getattr(self._client, name)


def _make_isolated_method(name):
    def method(self, *args, **kwargs):
        self._fresh()
        return getattr(self._client, name)(*args, **kwargs)

    method.__name__ = name
    return method


for _name in _IsolatedClient._METHODS:
    setattr(_IsolatedClient, _name, _make_isolated_method(_name))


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
        isolated = _IsolatedClient(app.test_client())
        if login_as:
            isolated.post(
                "/auth/login",
                data={"identifier": login_as[0], "password": login_as[1]},
            )
        try:
            yield isolated
        finally:
            # 客户端操作会写库；结束时让外层会话过期，
            # 测试体里再 db.session.get 时能拿到最新状态
            db.session.expire_all()

    return _make


@pytest.fixture()
def runner(app):
    return app.test_cli_runner()
