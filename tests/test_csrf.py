"""CSRF 防护。

TestingConfig 默认关掉 CSRF，所以这里单独起一个**开着 CSRF** 的应用来测——
这类配置错误（比如把 CSRF_TIME_LIMIT 写成 timedelta）只有开着 CSRF 才会暴露。
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import pytest

from app import create_app

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TOKEN_RE = re.compile(r'name="csrf_token"[^>]*value="([^"]+)"')


def _build_db(db_path: Path) -> None:
    conn = sqlite3.connect(db_path)
    try:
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
def csrf_client(tmp_path):
    db_path = tmp_path / "csrf_test.db"
    _build_db(db_path)

    application = create_app(
        "testing",
        config_overrides={
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path}",
            "WTF_CSRF_ENABLED": True,
            "SERVER_NAME": "localhost",
        },
    )
    with application.app_context():
        yield application.test_client()


def _csrf_token(client, path: str) -> str:
    body = client.get(path).get_data(as_text=True)
    match = TOKEN_RE.search(body)
    assert match, "页面里没有 csrf_token"
    return match.group(1)


def test_register_page_contains_csrf_token(csrf_client):
    body = csrf_client.get("/auth/register").get_data(as_text=True)
    assert "csrf_token" in body


def test_post_without_csrf_token_is_rejected(csrf_client):
    """没有 CSRF Token 的写操作必须被挡掉。"""
    response = csrf_client.post(
        "/auth/register",
        data={
            "student_no": "20240001",
            "nickname": "阿林",
            "password": "campus123",
            "password2": "campus123",
            "agree": "y",
        },
    )
    assert response.status_code == 400


def test_post_with_valid_csrf_token_succeeds(csrf_client):
    token = _csrf_token(csrf_client, "/auth/register")
    response = csrf_client.post(
        "/auth/register",
        data={
            "csrf_token": token,
            "student_no": "20240001",
            "nickname": "阿林",
            "password": "campus123",
            "password2": "campus123",
            "agree": "y",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "注册成功" in response.get_data(as_text=True)


def test_csrf_time_limit_is_seconds_not_timedelta(app):
    """Flask-WTF 要秒数。写成 timedelta 会在校验时抛 TypeError。"""
    limit = app.config["WTF_CSRF_TIME_LIMIT"]
    assert isinstance(limit, int)
    assert not isinstance(limit, bool)
