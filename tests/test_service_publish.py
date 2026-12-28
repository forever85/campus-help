"""技能服务的发布、编辑、下架、删除与预约。

FR-C02（发布）、FR-C03（编辑/下架/删除）、FR-C06（预约），
以及 BR-02（发布门槛）、BR-04（归属与删除）、BR-14（软删除）。
"""

from __future__ import annotations

from datetime import timedelta

from app.extensions import db
from app.models import Image as ImageRow
from app.models import Notification, Order, Service, User
from app.models.base import now
from app.services import auth_service

# 表单里的合法内容
GOOD_DATA = {
    "title": "Windows 11 重装与软件安装",
    "category_id": 1,          # 系统安装
    "description": "提供系统重装、驱动安装与常用软件配置服务，可现场验货。",
    "price_type": "fixed",
    "price": "30",
    "service_mode": "offline",
    "available_time": "工作日晚上与周末全天",
    "campus_id": 1,
    "location": "东区 3 号宿舍楼下",
    "tags": "Windows,重装",
    "publish_notice": "y",
}


def _register(app, client, student_no="20240001", nickname="阿林"):
    client.post(
        "/auth/register",
        data={
            "student_no": student_no,
            "nickname": nickname,
            "password": "campus123",
            "password2": "campus123",
            "agree": "y",
        },
    )
    return client


def _publish(client, **overrides):
    data = dict(GOOD_DATA)
    data.update(overrides)
    return client.post("/services/new", data=data, follow_redirects=True)


def _service(author_id: int, **kwargs) -> Service:
    row = Service(
        user_id=author_id,
        category_id=kwargs.pop("category_id", 1),
        title=kwargs.pop("title", "Windows 11 重装与软件安装"),
        description=kwargs.pop("description", "提供系统重装与软件安装服务。"),
        price_type=kwargs.pop("price_type", "fixed"),
        price_cents=kwargs.pop("price_cents", 3000),
        service_mode=kwargs.pop("service_mode", "offline"),
        campus_id=kwargs.pop("campus_id", 1),
        location=kwargs.pop("location", "东区宿舍"),
        available_time=kwargs.pop("available_time", "周末"),
        status=kwargs.pop("status", "online"),
        **kwargs,
    )
    db.session.add(row)
    db.session.commit()
    return row


# ------------------------------------------------------------
# FR-C02 发布
# ------------------------------------------------------------
def test_publish_service(app, client):
    _register(app, client)
    response = _publish(client)
    assert "已提交，等待管理员审核" in response.get_data(as_text=True)

    service = db.session.query(Service).filter_by(title=GOOD_DATA["title"]).one()
    assert service.status == "pending"
    assert service.price_cents == 3000
    assert service.price_type == "fixed"
    assert service.campus_id == 1


def test_publish_requires_login(app, client):
    response = client.post("/services/new", data=GOOD_DATA, follow_redirects=False)
    assert response.status_code == 302
    assert "/auth/login" in response.headers["Location"]


def test_publish_free_price_records_zero(app, client):
    _register(app, client)
    _publish(client, title="免费帮忙装软件", price_type="free", price="")
    service = db.session.query(Service).filter_by(title="免费帮忙装软件").one()
    assert service.price_cents == 0
    assert service.price_type == "free"


def test_publish_negotiable_price_records_zero(app, client):
    _register(app, client)
    _publish(client, title="价格面议的服务", price_type="negotiable", price="")
    service = db.session.query(Service).filter_by(title="价格面议的服务").one()
    assert service.price_cents == 0


def test_publish_fixed_price_must_be_positive(app, client):
    _register(app, client)
    response = _publish(client, title="一口价但是零元", price="0")
    assert "必须大于 0" in response.get_data(as_text=True)


def test_publish_offline_requires_campus(app, client):
    _register(app, client)
    response = _publish(client, title="线下但没选校区", campus_id="0")
    assert "必须选择校区" in response.get_data(as_text=True)


def test_publish_offline_requires_location(app, client):
    _register(app, client)
    response = _publish(client, title="线下但没填地点", location="")
    assert "必须填写具体地点" in response.get_data(as_text=True)


def test_publish_online_does_not_require_campus(app, client):
    _register(app, client)
    response = _publish(
        client, title="线上远程指导服务", service_mode="online", campus_id="0", location=""
    )
    assert "已提交，等待管理员审核" in response.get_data(as_text=True)


def test_publish_title_too_short(app, client):
    _register(app, client)
    response = _publish(client, title="短")
    assert "标题长度为 5—40 字" in response.get_data(as_text=True)


def test_publish_description_too_short(app, client):
    _register(app, client)
    response = _publish(client, description="太短了")
    assert "描述长度为 20—2000 字" in response.get_data(as_text=True)


def test_publish_requires_notice_confirmation(app, client):
    _register(app, client)
    response = _publish(client, publish_notice="")
    assert "请先确认发布须知" in response.get_data(as_text=True)


# ------------------------------------------------------------
# 敏感词（FR-D10 / FR-I07）
# ------------------------------------------------------------
def test_publish_blocked_by_sensitive_word(app, client):
    _register(app, client)
    response = _publish(client, title="提供代考代写服务保证通过")
    assert "不允许发布" in response.get_data(as_text=True)
    assert db.session.query(Service).count() == 0


def test_publish_review_word_goes_to_manual_audit(app, client):
    """命中 review 级敏感词时，即使关掉审核也要转人工审核。"""
    _register(app, client)
    from app.models import SystemSetting

    setting = db.session.get(SystemSetting, "audit_enabled")
    setting.value = "0"
    db.session.commit()

    response = _publish(client, title="先转账再发货可以吗")
    assert "已提交，等待管理员审核" in response.get_data(as_text=True)
    service = db.session.query(Service).filter_by(title="先转账再发货可以吗").one()
    assert service.status == "pending"


# ------------------------------------------------------------
# BR-02 发布门槛
# ------------------------------------------------------------
def test_muted_user_cannot_publish(app, client):
    _register(app, client)
    user = db.session.query(User).filter_by(student_no="20240001").one()
    user.status = "muted"
    db.session.commit()

    response = _publish(client)
    assert response.status_code == 403


def test_low_credit_cannot_publish(app, client):
    _register(app, client)
    user = db.session.query(User).filter_by(student_no="20240001").one()
    user.credit_score = 40
    db.session.commit()

    response = _publish(client)
    assert response.status_code == 403
    assert "信用分低于 60" in response.get_data(as_text=True)


def test_daily_post_limit(app, client):
    _register(app, client)
    for index in range(10):
        _publish(client, title=f"第 {index} 条服务内容发布测试")

    response = _publish(client, title="第 11 条服务内容发布测试")
    assert response.status_code == 429
    assert "今天已经发布 10 条内容了" in response.get_data(as_text=True)


# ------------------------------------------------------------
# FR-C03 编辑、下架、删除
# ------------------------------------------------------------
def test_owner_can_edit_own_service(app, client):
    _register(app, client)
    service = _service(_current_user_id())

    response = client.post(
        f"/services/{service.id}/edit",
        data={**GOOD_DATA, "title": "改过的服务标题"},
        follow_redirects=True,
    )
    assert "已保存" in response.get_data(as_text=True)
    assert db.session.get(Service, service.id).title == "改过的服务标题"


def test_edit_online_service_goes_back_to_pending(app, client):
    _register(app, client)
    service = _service(_current_user_id(), status="online")

    client.post(
        f"/services/{service.id}/edit",
        data={**GOOD_DATA, "title": "改过的服务标题"},
        follow_redirects=True,
    )
    assert db.session.get(Service, service.id).status == "pending"


def test_cannot_edit_others_service(app, client, make_client):
    _register(app, client)
    owner_id = _current_user_id()
    auth_service.register_user("20240002", "小周", "campus123")
    service = _service(owner_id)

    with make_client(("20240002", "campus123")) as other:
        response = other.post(
            f"/services/{service.id}/edit",
            data={**GOOD_DATA, "title": "恶意修改别人的服务标题内容"},
            follow_redirects=True,
        )
        assert "只能操作自己发布的内容" in response.get_data(as_text=True)

    assert db.session.get(Service, service.id).title == GOOD_DATA["title"]


def test_owner_can_offline_service(app, client, make_client):
    _register(app, client)
    service = _service(_current_user_id(), status="online")

    response = client.post(f"/services/{service.id}/offline", follow_redirects=True)
    assert "已下架" in response.get_data(as_text=True)
    assert db.session.get(Service, service.id).status == "offline"

    # 下架后前台不可见：发布者自己还能看，别人看不到
    assert client.get(f"/services/{service.id}").status_code == 200
    with make_client() as guest:
        assert guest.get(f"/services/{service.id}").status_code == 404


def test_cannot_offline_others_service(app, client, make_client):
    _register(app, client)
    service = _service(_current_user_id(), status="online")
    auth_service.register_user("20240002", "小周", "campus123")

    with make_client(("20240002", "campus123")) as other:
        other.post(f"/services/{service.id}/offline", follow_redirects=True)

    assert db.session.get(Service, service.id).status == "online"


def test_resubmit_rejected_service(app, client):
    _register(app, client)
    service = _service(_current_user_id(), status="rejected")

    response = client.post(f"/services/{service.id}/resubmit", follow_redirects=True)
    assert "已重新提交，等待审核" in response.get_data(as_text=True)
    assert db.session.get(Service, service.id).status == "pending"


def test_delete_service_is_soft_delete(app, client):
    """BR-14：软删除，前台不可见但后台可查。"""
    _register(app, client)
    service = _service(_current_user_id())

    response = client.post(f"/services/{service.id}/delete", follow_redirects=True)
    assert "已删除" in response.get_data(as_text=True)

    row = db.session.get(Service, service.id)
    assert row.status == "deleted"
    assert row.deleted_at is not None
    assert client.get(f"/services/{service.id}").status_code == 404


def test_cannot_delete_service_with_active_order(app, client):
    """BR-04：已产生进行中订单的内容不可删除。"""
    _register(app, client)
    service = _service(_current_user_id())

    buyer = auth_service.register_user("20240002", "小周", "campus123")
    db.session.add(
        Order(
            order_no="20260101-000001",
            biz_type="service",
            biz_id=service.id,
            initiator_id=buyer.id,
            owner_id=service.user_id,
            title_snapshot="x",
            amount_cents=3000,
            status="pending",
        )
    )
    db.session.commit()

    response = client.post(f"/services/{service.id}/delete", follow_redirects=True)
    assert "还有进行中的订单" in response.get_data(as_text=True)
    assert db.session.get(Service, service.id).status == "online"


# ------------------------------------------------------------
# FR-C06 预约
# ------------------------------------------------------------
def _book(client, service_id, at=None):
    """默认约明天。

    服务端要求期望时间必须是未来时间，所以这里不能写死日期，
    否则过了那一天这些用例会莫名其妙地全挂。
    """
    if at is None:
        at = (now() + timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
    return client.post(
        "/api/orders",
        json={
            "biz_type": "service",
            "biz_id": service_id,
            "appointment_at": at,
            "requirement": "需要重装系统并安装常用软件",
            "note": "工作日下午方便",
        },
    )


def test_booking_creates_pending_order(app, client, make_client):
    author = auth_service.register_user("20240002", "小周", "campus123")
    service = _service(author.id)
    auth_service.register_user("20240003", "小王", "campus123")

    with make_client(("20240003", "campus123")) as buyer:
        response = _book(buyer, service.id)
        assert response.status_code == 200
        data = response.get_json()["data"]
        assert data["status"] == "pending"

        order = db.session.get(Order, data["id"])
        assert order.biz_type == "service"
        assert order.biz_id == service.id
        assert order.owner_id == author.id
        assert order.title_snapshot == service.title
        assert order.amount_cents == service.price_cents


def test_booking_notifies_owner(app, client, make_client):
    author = auth_service.register_user("20240002", "小周", "campus123")
    service = _service(author.id)
    auth_service.register_user("20240003", "小王", "campus123")

    with make_client(("20240003", "campus123")) as buyer:
        _book(buyer, service.id)

    note = (
        db.session.query(Notification)
        .filter(Notification.user_id == author.id, Notification.type == "order")
        .first()
    )
    assert note is not None
    assert "预约" in note.title


def test_cannot_book_own_service(app, client):
    _register(app, client)
    service = _service(_current_user_id())

    response = _book(client, service.id)
    assert response.status_code == 400
    assert "不能预约自己发布的服务" in response.get_json()["message"]


def test_cannot_book_twice(app, client, make_client):
    author = auth_service.register_user("20240002", "小周", "campus123")
    service = _service(author.id)
    auth_service.register_user("20240003", "小王", "campus123")

    with make_client(("20240003", "campus123")) as buyer:
        _book(buyer, service.id)
        response = _book(buyer, service.id)

    assert response.status_code == 409


def test_cannot_book_offline_service(app, client, make_client):
    author = auth_service.register_user("20240002", "小周", "campus123")
    service = _service(author.id, status="offline")
    auth_service.register_user("20240003", "小王", "campus123")

    with make_client(("20240003", "campus123")) as buyer:
        response = _book(buyer, service.id)

    assert response.status_code == 409


def test_booking_requires_login(app, client):
    author = auth_service.register_user("20240002", "小周", "campus123")
    service = _service(author.id)

    response = _book(client, service.id)
    assert response.status_code == 401


def test_muted_user_cannot_book(app, client, make_client):
    author = auth_service.register_user("20240002", "小周", "campus123")
    service = _service(author.id)
    buyer = auth_service.register_user("20240003", "小王", "campus123")
    buyer.status = "muted"
    db.session.commit()

    with make_client(("20240003", "campus123")) as buyer_client:
        response = _book(buyer_client, service.id)

    assert response.status_code == 403


def test_blocked_user_cannot_book(app, client, make_client):
    """拉黑关系是双向互斥的。"""
    from app.models import UserBlock

    author = auth_service.register_user("20240002", "小周", "campus123")
    service = _service(author.id)
    buyer = auth_service.register_user("20240003", "小王", "campus123")

    db.session.add(UserBlock(user_id=buyer.id, blocked_user_id=author.id))
    db.session.commit()

    with make_client(("20240003", "campus123")) as buyer_client:
        response = _book(buyer_client, service.id)

    assert response.status_code == 403
    assert "拉黑" in response.get_json()["message"]


def test_booking_missing_service(app, client):
    _register(app, client)
    response = _book(client, 999999)
    assert response.status_code == 400


def test_booking_bad_datetime(app, client):
    _register(app, client)
    response = _book(client, 1, at="不是时间")
    assert response.status_code == 400


# ------------------------------------------------------------
# 图片绑定
# ------------------------------------------------------------
def test_publish_binds_uploaded_images(app, client):
    import io

    from PIL import Image

    from app.services import upload_service

    _register(app, client)
    buffer = io.BytesIO()
    Image.new("RGB", (20, 20)).save(buffer, format="PNG")
    buffer.seek(0)

    from werkzeug.datastructures import FileStorage

    storage = FileStorage(stream=buffer, filename="p.png")
    saved = upload_service.save_image(storage, user_id=_current_user_id(), target_type="service")

    response = _publish(client, image_ids=str(saved.id))
    assert "已提交，等待管理员审核" in response.get_data(as_text=True)

    row = db.session.get(ImageRow, saved.id)
    assert row.target_id != 0
    assert row.target_type == "service"


# ------------------------------------------------------------
# 工具
# ------------------------------------------------------------
def _current_user_id() -> int:
    user = db.session.query(User).filter_by(student_no="20240001").first()
    assert user is not None
    return user.id
