"""第 2 批（文案与校验）回归测试：P7 / P15 / P16 / P17 / P18 / P19。

P7  申诉理由不少于 10 字
P15 价格升序时"面议"排在最后
P16 删除确认文案里去掉"软删除"这个词
P17 改密失败时把表单自己的提示带出来
P18 登录后跳回的 next 不带多余的 "?"
P19 同一个页面只用一种计数单位
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from app.extensions import db
from app.models import Service
from app.models.base import now
from app.services import auth_service, content_service, order_service
from app.services.content_service import ContentFilters
from app.utils.errors import ValidationError
from app.utils.urls import current_target

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _service(owner_id: int, title: str, price_type: str = "fixed", price_cents: int = 3000) -> Service:
    row = Service(
        user_id=owner_id,
        category_id=1,
        title=title,
        description="提供系统重装与软件安装服务，可现场验货。",
        price_type=price_type,
        price_cents=price_cents,
        service_mode="offline",
        campus_id=1,
        location="东区宿舍",
        available_time="周末",
        status="online",
    )
    db.session.add(row)
    db.session.commit()
    return row


def _order(owner_id: int, buyer_id: int) -> "object":
    service = _service(owner_id, "Windows 重装服务")
    return order_service.create_service_order(
        service,
        buyer_id,
        appointment_at=now() + timedelta(days=1),
        requirement="需要重装系统",
    )


# ------------------------------------------------------------
# P7：申诉理由不少于 10 字
# ------------------------------------------------------------
def test_appeal_reason_shorter_than_ten_chars_is_rejected(app):
    owner = auth_service.register_user("20240001", "阿林", "campus123")
    buyer = auth_service.register_user("20240002", "小周", "campus123")
    order = _order(owner.id, buyer.id)

    with pytest.raises(ValidationError) as exc:
        order_service.appeal(order.id, buyer.id, "太短了")
    assert "申诉理由不少于 10 个字" in exc.value.message


def test_appeal_rejects_short_reason_over_http(app, make_client):
    owner = auth_service.register_user("20240001", "阿林", "campus123")
    buyer = auth_service.register_user("20240002", "小周", "campus123")
    order = _order(owner.id, buyer.id)

    with make_client(("20240002", "campus123")) as buyer_client:
        response = buyer_client.post(
            f"/orders/{order.id}/appeal",
            data={"reason": "太短了"},
            follow_redirects=True,
        )
    assert "申诉理由不少于 10 个字" in response.get_data(as_text=True)


def test_appeal_accepts_reason_of_ten_chars(app, make_client):
    owner = auth_service.register_user("20240001", "阿林", "campus123")
    buyer = auth_service.register_user("20240002", "小周", "campus123")
    order = _order(owner.id, buyer.id)

    with make_client(("20240002", "campus123")) as buyer_client:
        response = buyer_client.post(
            f"/orders/{order.id}/appeal",
            data={"reason": "对方一直不回复消息，请管理员介入"},
            follow_redirects=True,
        )
    assert "申诉已提交" in response.get_data(as_text=True)


# ------------------------------------------------------------
# P15：价格升序时"面议"排最后
# ------------------------------------------------------------
def test_negotiable_service_sorts_after_priced_ones(app):
    owner = auth_service.register_user("20240001", "阿林", "campus123")
    _service(owner.id, "面议的服务", price_type="negotiable", price_cents=0)
    _service(owner.id, "免费的服务", price_type="free", price_cents=0)
    _service(owner.id, "十块的服务", price_type="fixed", price_cents=1000)
    _service(owner.id, "三十块的服务", price_type="fixed", price_cents=3000)

    filters = ContentFilters.from_query({"sort": "price_asc"})
    page = content_service.list_services(filters)
    titles = [row.title for row in page.items]

    # 免费是真的 0 元，排最前；面议没有价格，排最后
    assert titles == ["免费的服务", "十块的服务", "三十块的服务", "面议的服务"]


def test_price_desc_still_puts_negotiable_last(app):
    owner = auth_service.register_user("20240001", "阿林", "campus123")
    _service(owner.id, "面议的服务", price_type="negotiable", price_cents=0)
    _service(owner.id, "十块的服务", price_type="fixed", price_cents=1000)
    _service(owner.id, "三十块的服务", price_type="fixed", price_cents=3000)

    filters = ContentFilters.from_query({"sort": "price_desc"})
    page = content_service.list_services(filters)
    titles = [row.title for row in page.items]

    assert titles == ["三十块的服务", "十块的服务", "面议的服务"]


# ------------------------------------------------------------
# P16：删除确认文案
# ------------------------------------------------------------
@pytest.mark.parametrize(
    "relative_path",
    ["app/templates/users/posts.html", "app/templates/admin/contents.html"],
)
def test_delete_confirm_text_drops_soft_delete_jargon(relative_path):
    text = (PROJECT_ROOT / relative_path).read_text(encoding="utf-8")
    assert "软删除" not in text
    assert "删除后前台不可见，确认？" in text


# ------------------------------------------------------------
# P17：改密失败时给出具体原因
# ------------------------------------------------------------
def test_change_password_shows_specific_field_error(app, client):
    auth_service.register_user("20240001", "阿林", "campus123")
    client.post("/auth/login", data={"identifier": "20240001", "password": "campus123"})

    response = client.post(
        "/me/password",
        data={
            "old_password": "campus123",
            "password": "abc12345",
            "password2": "abc123456",  # 两次不一致
        },
        follow_redirects=True,
    )
    body = response.get_data(as_text=True)
    assert "两次输入的密码不一致" in body
    assert "请检查填写内容" not in body


def test_change_password_shows_password_policy_error(app, client):
    auth_service.register_user("20240001", "阿林", "campus123")
    client.post("/auth/login", data={"identifier": "20240001", "password": "campus123"})

    response = client.post(
        "/me/password",
        data={
            "old_password": "campus123",
            "password": "abcdefgh",  # 没有数字
            "password2": "abcdefgh",
        },
        follow_redirects=True,
    )
    body = response.get_data(as_text=True)
    assert "密码必须同时包含字母和数字" in body


# ------------------------------------------------------------
# P18：next 不带多余的 "?"
# ------------------------------------------------------------
def test_current_target_keeps_query_but_drops_trailing_question_mark(app):
    with app.test_request_context("/services?category_id=3"):
        assert current_target() == "/services?category_id=3"
    with app.test_request_context("/services"):
        assert current_target() == "/services"


def test_login_redirect_next_has_no_trailing_question_mark(app, client):
    response = client.get("/me")
    assert response.status_code == 302

    query = parse_qs(urlparse(response.headers["Location"]).query)
    assert query["next"] == ["/me"]


def test_login_redirect_keeps_query_string(app, client):
    response = client.get("/me/orders?side=initiator")
    assert response.status_code == 302

    query = parse_qs(urlparse(response.headers["Location"]).query)
    assert query["next"] == ["/me/orders?side=initiator"]


# ------------------------------------------------------------
# P19：同一个页面只用一种计数单位
# ------------------------------------------------------------
def test_orders_list_uses_one_counter_word(app, make_client):
    owner = auth_service.register_user("20240001", "阿林", "campus123")
    buyer = auth_service.register_user("20240002", "小周", "campus123")
    _order(owner.id, buyer.id)

    with make_client(("20240002", "campus123")) as buyer_client:
        response = buyer_client.get("/me/orders")
    body = response.get_data(as_text=True)

    assert "共 1 笔" in body
    assert "共 1 条" not in body
