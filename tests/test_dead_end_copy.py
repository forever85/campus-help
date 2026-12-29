"""页面上不该出现"点了没反应"的入口，也不该承诺没实现的功能。

第 4 批把「举报」按钮藏掉之后，发现同一类问题还有一批：私信、收藏、评价
也都没实现，但页面上要么摆着灰按钮，要么在文案里教用户去用。

这里盯住的是：
  * 内容详情页、订单详情页不摆私信/收藏/举报的死按钮；
  * 帮助中心、隐私政策、用户协议、后台提示里不出现"去点一个不存在的东西"；
  * 不摆永远是 0 的收藏数。
"""

from __future__ import annotations

from datetime import timedelta

from app.extensions import db
from app.models import Service
from app.models.base import now
from app.services import auth_service, order_service


def _user(student_no: str = "20240001", nickname: str = "阿林"):
    return auth_service.register_user(student_no, nickname, "campus123")


def _service(owner_id: int, title: str = "Windows 重装服务") -> Service:
    row = Service(
        user_id=owner_id,
        category_id=1,
        title=title,
        description="提供系统重装与软件安装服务，可现场验货。",
        price_type="fixed",
        price_cents=3000,
        service_mode="offline",
        campus_id=1,
        location="东区宿舍",
        available_time="周末",
        status="online",
    )
    db.session.add(row)
    db.session.commit()
    return row


# ------------------------------------------------------------
# 死按钮
# ------------------------------------------------------------
def test_content_detail_has_no_dead_buttons(app, client):
    """内容详情页不摆点了没反应的按钮。"""
    owner = _user()
    service = _service(owner.id)

    body = client.get(f"/services/{service.id}").get_data(as_text=True)
    for label in (">私信<", ">收藏<", ">举报<"):
        assert label not in body, f"内容详情页还留着 {label} 死按钮"


def test_order_detail_has_no_dead_message_button(app, make_client):
    """订单详情页同理。"""
    owner = _user("20240001", "阿林")
    buyer = _user("20240002", "小周")
    service = _service(owner.id)
    order = order_service.create_service_order(
        service,
        buyer.id,
        appointment_at=now() + timedelta(days=1),
        requirement="需要重装系统",
    )

    with make_client(("20240002", "campus123")) as buyer_client:
        body = buyer_client.get(f"/orders/{order.id}").get_data(as_text=True)

    assert ">私信<" not in body
    # 但订单真正能做的动作还在
    assert "取消订单" in body


def test_my_posts_does_not_show_a_forever_zero_favorite_count(app, make_client):
    """收藏功能没做，这一列永远是 0——摆出来等于骗人。"""
    owner = _user()
    _service(owner.id)

    with make_client(("20240001", "campus123")) as user_client:
        body = user_client.get("/me/posts").get_data(as_text=True)

    assert "收藏 0" not in body
    assert "浏览 0" in body   # 浏览数是真的（有地方在加）


# ------------------------------------------------------------
# 文案里的死路
# ------------------------------------------------------------
def test_help_page_has_no_dead_end_instructions(app, client):
    """帮助中心不能教用户去用没实现的功能。"""
    body = client.get("/help").get_data(as_text=True)

    assert "私信沟通" not in body
    assert "站内私信联系管理员" not in body
    assert "在个人中心可以逐条查看" not in body
    # 换成真实存在的路径
    assert "发起申诉" in body


def test_privacy_policy_marks_unreleased_features(app, client):
    """隐私政策要说明哪些功能还没上线、现在没有反馈渠道。"""
    body = client.get("/privacy").get_data(as_text=True)

    assert "尚未上线" in body
    assert "可在站内提交举报" not in body
    # 联系方式的默认口径跟实现一致（默认订单建立后可见）
    assert "默认仅自己可见" not in body


def test_terms_marks_unreleased_features(app, client):
    """用户协议同样。"""
    body = client.get("/terms").get_data(as_text=True)

    assert "尚未上线" in body


def test_admin_reset_password_hint_has_no_dead_channel(app, make_client):
    """后台提示也不能让人去用不存在的站内私信。"""
    admin = auth_service.register_user("ADMIN00002", "审核管理员", "campus123")
    admin.role = "admin"
    admin.password_hash = auth_service.hash_password("admin12345")
    db.session.commit()

    target = _user()
    with make_client() as client:
        client.post(
            "/admin/login",
            data={"identifier": "ADMIN00002", "password": "admin12345"},
        )
        body = client.get(f"/admin/users/{target.id}").get_data(as_text=True)

    assert "站内私信" not in body
    assert "当面告知用户" in body


def test_prohibited_page_still_explains_report_is_pending(app, client):
    """撤掉按钮不等于什么都不说——要说清功能在开发中。"""
    body = client.get("/prohibited").get_data(as_text=True)

    assert "正在开发中" in body
    assert "点击“举报”" not in body
    assert "点击「举报」" not in body
