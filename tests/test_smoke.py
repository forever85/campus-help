"""基座自检：应用能起来、页面能开、数据库连得上。"""

from __future__ import annotations


def test_health_ok(client):
    response = client.get("/health")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["code"] == 0
    assert payload["data"]["database"] == "up"
    assert payload["data"]["tables"] == 21


def test_homepage_renders(client):
    response = client.get("/")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "校园帮" in body
    # 标题格式统一为「页面名 · 校园帮」（SRS 9.3-10）
    assert "首页 · 校园帮" in body


def test_health_link_not_exposed_on_homepage(client):
    """健康检查是给部署用的，不该在页面上给用户一个入口。

    路由本身要留着——平台的健康检查探测会直接打这个 URL。
    """
    body = client.get("/").get_data(as_text=True)
    assert "健康检查" not in body
    assert client.get("/health").status_code == 200


def test_404_page_renders(client):
    response = client.get("/no-such-page")
    assert response.status_code == 404
    assert "页面不存在" in response.get_data(as_text=True)


def test_api_404_returns_json(client):
    response = client.get("/api/no-such-endpoint")
    assert response.status_code == 404
    payload = response.get_json()
    assert payload["code"] == 40401


def test_foreign_keys_enabled(app):
    """schema.sql 第 8 行：外键默认不生效，应用必须每次连接后打开。"""
    from sqlalchemy import text

    from app.extensions import db

    enabled = db.session.execute(text("PRAGMA foreign_keys")).scalar()
    assert enabled == 1


def test_seed_data_loaded(app):
    """种子数据齐全：管理员、校区、分类、系统设置。"""
    from app.models import Campus, Category, SystemSetting, User

    from app.extensions import db

    admin = db.session.query(User).filter_by(student_no="ADMIN00001").one()
    assert admin.is_admin is True
    assert db.session.query(Campus).count() == 4
    assert db.session.query(Category).count() == 18
    assert db.session.query(SystemSetting).count() == 15
