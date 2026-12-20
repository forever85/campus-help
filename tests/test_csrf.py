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
# 退出表单：导航栏里那个 POST /auth/logout
LOGOUT_FORM_RE = re.compile(
    r"<form[^>]*action=\"[^\"]*/auth/logout[^\"]*\"[^>]*>(.*?)</form>", re.S
)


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


def _register_and_login(client) -> None:
    """注册一个普通用户——注册成功会自动登录（FR-A01）。"""
    token = _csrf_token(client, "/auth/register")
    client.post(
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


def test_logout_form_carries_csrf_token(csrf_client):
    """导航栏的退出是 POST 表单，漏了 csrf_token 就退不出去（400）。"""
    _register_and_login(csrf_client)
    body = csrf_client.get("/").get_data(as_text=True)
    match = LOGOUT_FORM_RE.search(body)
    assert match, "首页导航栏里没有退出表单"
    assert "csrf_token" in match.group(1), "退出表单没带 csrf_token"


def test_logout_with_token_from_page_succeeds(csrf_client):
    _register_and_login(csrf_client)
    body = csrf_client.get("/").get_data(as_text=True)
    token = TOKEN_RE.search(LOGOUT_FORM_RE.search(body).group(1)).group(1)
    response = csrf_client.post(
        "/auth/logout", data={"csrf_token": token}, follow_redirects=True
    )
    assert response.status_code == 200
    assert "已退出登录" in response.get_data(as_text=True)


def test_logout_without_csrf_token_is_rejected(csrf_client):
    _register_and_login(csrf_client)
    response = csrf_client.post("/auth/logout")
    assert response.status_code == 400


def test_every_post_form_carries_csrf_token():
    """所有 POST 表单都必须带 csrf_token——漏一个，对应功能就是 400。

    退出按钮漏过一次（页面上直接报 "The CSRF token is missing"），
    所以这里做全量扫描，把这类漏网之鱼挡在测试里。
    """
    post_form = re.compile(
        r"<form\b[^>]*method=[\"']post[\"'][^>]*>(.*?)</form>", re.S | re.I
    )
    missing = []
    for path in sorted((PROJECT_ROOT / "app" / "templates").rglob("*.html")):
        html = path.read_text(encoding="utf-8")
        for match in post_form.finditer(html):
            if not re.search(r"csrf_token|hidden_tag", match.group(1), re.I):
                line = html[: match.start()].count("\n") + 1
                missing.append(f"{path.relative_to(PROJECT_ROOT)}:{line}")
    assert not missing, f"这些 POST 表单缺 CSRF 令牌：{missing}"
