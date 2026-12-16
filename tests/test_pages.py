"""公共页面、错误页与接口约定（FR-L01 / L03 / L05 / L06）。

同时守住一条容易踩的坑：两个测试客户端之间不能串登录态。
"""

from __future__ import annotations


# ------------------------------------------------------------
# 公共页面
# ------------------------------------------------------------
def test_terms_page(client):
    response = client.get("/terms")
    assert response.status_code == 200
    assert "用户协议" in response.get_data(as_text=True)


def test_privacy_page(client):
    response = client.get("/privacy")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "隐私政策" in body
    # FR-L01：要说明收集的信息、用途、保存期限与用户权利
    assert "收集" in body and "用途" in body and "保存期限" in body and "权利" in body


def test_prohibited_page(client):
    """FR-L03 违禁品规则页。"""
    response = client.get("/prohibited")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "禁止" in body
    assert "代考" in body or "违禁" in body


def test_help_page(client):
    """FR-L06 帮助中心。"""
    response = client.get("/help")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    for keyword in ("发布", "预约", "取消", "信用分", "举报"):
        assert keyword in body


# ------------------------------------------------------------
# FR-L05 错误页
# ------------------------------------------------------------
def test_404_page_has_no_stack_trace(client):
    response = client.get("/definitely-not-here")
    assert response.status_code == 404
    body = response.get_data(as_text=True)
    assert "Traceback" not in body
    assert "sqlite" not in body.lower()
    assert "校园帮" in body


def test_500_page_has_no_stack_trace(app, client):
    """触发一个真实异常，错误页不能泄露堆栈。"""
    # 测试模式下 Flask 默认会把异常抛出来，这里关掉，让 500 错误页生效
    app.config["PROPAGATE_EXCEPTIONS"] = False

    @app.route("/boom-for-test")
    def boom():
        raise RuntimeError("内部细节：数据库连接串是 secret")

    response = client.get("/boom-for-test")
    assert response.status_code == 500
    body = response.get_data(as_text=True)
    assert "Traceback" not in body
    assert "secret" not in body
    assert "RuntimeError" not in body


def test_403_page_for_forbidden(client):
    """未登录访问受保护页面会跳登录；登录后由业务层判断权限。"""
    response = client.get("/me", follow_redirects=False)
    assert response.status_code == 302


# ------------------------------------------------------------
# 接口约定（SRS 8.1 / 8.4）
# ------------------------------------------------------------
def test_api_session_shape(client):
    response = client.get("/api/session")
    assert response.status_code == 200
    payload = response.get_json()
    assert set(payload.keys()) == {"code", "message", "data"}
    assert payload["code"] == 0
    assert payload["data"]["authenticated"] is False


def test_api_campuses(client):
    response = client.get("/api/admin/campuses")
    assert response.status_code == 200
    data = response.get_json()["data"]
    assert len(data) == 4
    assert {row["name"] for row in data} == {"东区", "西区", "南区", "北区"}


def test_api_categories_by_biz_type(client):
    response = client.get("/api/categories?biz_type=service")
    assert response.status_code == 200
    data = response.get_json()["data"]
    assert list(data.keys()) == ["service"]
    assert len(data["service"]) == 7


def test_api_categories_rejects_bad_biz_type(client):
    response = client.get("/api/categories?biz_type=whatever")
    assert response.status_code == 400
    assert response.get_json()["code"] == 40001


# ------------------------------------------------------------
# 测试客户端隔离（踩过的坑）
# ------------------------------------------------------------
def test_two_clients_do_not_share_login_state(app, client, make_client):
    """A 登录后，B 的请求不能变成 A。

    app 夹具常驻一个 app 上下文，而 Flask 的 g 是 app 上下文作用域的，
    不隔离的话 Flask-Login 的 current_user 会串。
    """
    client.post(
        "/auth/register",
        data={
            "student_no": "20240001",
            "nickname": "阿林",
            "password": "campus123",
            "password2": "campus123",
            "agree": "y",
        },
    )
    assert client.get("/api/session").get_json()["data"]["authenticated"] is True

    with make_client() as other:
        assert other.get("/api/session").get_json()["data"]["authenticated"] is False
