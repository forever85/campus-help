"""二手集市：发布、编辑、下架、删除（FR-D01、FR-D02、FR-D10）。

下单与交易流转在 tests/test_orders.py 覆盖（订单中心），这里只测商品自身的生命周期。
"""

from __future__ import annotations

from app.extensions import db
from app.models import Goods, Order, User
from app.services import auth_service

GOOD_DATA = {
    "trade_type": "sell",
    "title": "27 寸 2K 显示器",
    "category_id": 8,          # 数码电子
    "description": "九成新，校内自提，可现场验货，配件齐全。",
    "price": "480",
    "original_price": "899",
    "condition": "like_new",
    "trade_method": "pickup",
    "campus_id": 1,
    "location": "东区宿舍楼下",
    "publish_notice": "y",
}


def _register(client, student_no="20240001", nickname="阿林"):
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
    return client.post("/goods/new", data=data, follow_redirects=True)


def _goods(author_id: int, **kwargs) -> Goods:
    row = Goods(
        user_id=author_id,
        category_id=kwargs.pop("category_id", 8),
        trade_type=kwargs.pop("trade_type", "sell"),
        title=kwargs.pop("title", "27 寸 2K 显示器"),
        description=kwargs.pop("description", "九成新，校内自提，可现场验货。"),
        price_cents=kwargs.pop("price_cents", 48000),
        condition=kwargs.pop("condition", "like_new"),
        trade_method=kwargs.pop("trade_method", "pickup"),
        campus_id=kwargs.pop("campus_id", 1),
        location=kwargs.pop("location", "东区"),
        status=kwargs.pop("status", "on_sale"),
        **kwargs,
    )
    db.session.add(row)
    db.session.commit()
    return row


def _current_user_id() -> int:
    return db.session.query(User).filter_by(student_no="20240001").one().id


# ------------------------------------------------------------
# FR-D01 发布
# ------------------------------------------------------------
def test_publish_goods(app, client):
    _register(client)
    response = _publish(client)
    assert "已提交，等待管理员审核" in response.get_data(as_text=True)

    goods = db.session.query(Goods).filter_by(title=GOOD_DATA["title"]).one()
    assert goods.status == "pending"
    assert goods.price_cents == 48000
    assert goods.original_price_cents == 89900
    assert goods.trade_type == "sell"


def test_publish_goods_requires_login(app, client):
    response = client.post("/goods/new", data=GOOD_DATA, follow_redirects=False)
    assert response.status_code == 302
    assert "/auth/login" in response.headers["Location"]


def test_publish_buy_request(app, client):
    """求购与出售共用同一套字段（FR-D01）。"""
    _register(client)
    _publish(client, trade_type="buy", title="求购二手键盘")
    goods = db.session.query(Goods).filter_by(title="求购二手键盘").one()
    assert goods.trade_type == "buy"


def test_publish_original_price_must_not_be_lower(app, client):
    _register(client)
    response = _publish(client, price="500", original_price="100")
    assert "原价不能低于售价" in response.get_data(as_text=True)


def test_publish_price_upper_bound(app, client):
    _register(client)
    response = _publish(client, title="超贵的二手相机", price="100000")
    assert "价格最高" in response.get_data(as_text=True)


def test_publish_title_too_short(app, client):
    _register(client)
    response = _publish(client, title="显示器")
    assert "标题长度为 5—40 字" in response.get_data(as_text=True)


def test_publish_description_too_short(app, client):
    _register(client)
    response = _publish(client, description="太短")
    assert "描述长度为 10—2000 字" in response.get_data(as_text=True)


def test_publish_requires_campus(app, client):
    _register(client)
    response = _publish(client, campus_id=0)
    assert "请选择校区" in response.get_data(as_text=True)


def test_publish_requires_notice(app, client):
    _register(client)
    response = _publish(client, publish_notice="")
    assert "请先确认发布须知" in response.get_data(as_text=True)


# ------------------------------------------------------------
# FR-D10 违禁品校验
# ------------------------------------------------------------
def test_publish_blocked_by_sensitive_word(app, client):
    _register(client)
    response = _publish(client, title="出售代考服务资料包")
    assert "不允许发布" in response.get_data(as_text=True)
    assert db.session.query(Goods).count() == 0


def test_publish_review_word_goes_to_pending(app, client):
    """命中 review 级词，即使关掉审核也要转人工。"""
    from app.models import SystemSetting

    _register(client)
    setting = db.session.get(SystemSetting, "audit_enabled")
    setting.value = "0"
    db.session.commit()

    from app.utils.settings import invalidate_settings_cache

    invalidate_settings_cache()

    response = _publish(client, title="先转账再发货可以吗")
    assert "已提交，等待管理员审核" in response.get_data(as_text=True)
    goods = db.session.query(Goods).filter_by(title="先转账再发货可以吗").one()
    assert goods.status == "pending"


# ------------------------------------------------------------
# BR-02 发布门槛
# ------------------------------------------------------------
def test_muted_user_cannot_publish(app, client):
    _register(client)
    user = db.session.query(User).filter_by(student_no="20240001").one()
    user.status = "muted"
    db.session.commit()

    response = _publish(client)
    assert response.status_code == 403


def test_low_credit_cannot_publish(app, client):
    _register(client)
    user = db.session.query(User).filter_by(student_no="20240001").one()
    user.credit_score = 40
    db.session.commit()

    response = _publish(client)
    assert "信用分低于" in response.get_data(as_text=True)


# ------------------------------------------------------------
# FR-D02 编辑、下架、删除
# ------------------------------------------------------------
def test_owner_can_edit_own_goods(app, client):
    _register(client)
    goods = _goods(_current_user_id())

    response = client.post(
        f"/goods/{goods.id}/edit",
        data={**GOOD_DATA, "title": "改过的显示器标题"},
        follow_redirects=True,
    )
    assert "已保存" in response.get_data(as_text=True)
    assert db.session.get(Goods, goods.id).title == "改过的显示器标题"


def test_edit_on_sale_goes_back_to_pending(app, client):
    _register(client)
    goods = _goods(_current_user_id(), status="on_sale")

    client.post(
        f"/goods/{goods.id}/edit",
        data={**GOOD_DATA, "title": "改过的显示器标题"},
        follow_redirects=True,
    )
    assert db.session.get(Goods, goods.id).status == "pending"


def test_cannot_edit_reserved_or_sold(app, client):
    """FR-D02：已预订或交易中的商品不可编辑。"""
    _register(client)
    goods = _goods(_current_user_id(), status="reserved")

    response = client.post(
        f"/goods/{goods.id}/edit",
        data={**GOOD_DATA, "title": "改过的显示器标题"},
        follow_redirects=True,
    )
    assert "不能编辑" in response.get_data(as_text=True)
    assert db.session.get(Goods, goods.id).title == GOOD_DATA["title"]


def test_cannot_edit_others_goods(app, client, make_client):
    _register(client)
    owner_id = _current_user_id()
    auth_service.register_user("20240002", "小周", "campus123")
    goods = _goods(owner_id)

    with make_client(("20240002", "campus123")) as other:
        response = other.post(
            f"/goods/{goods.id}/edit",
            data={**GOOD_DATA, "title": "恶意修改别人的商品标题"},
            follow_redirects=True,
        )
        assert "只能操作自己发布的内容" in response.get_data(as_text=True)

    assert db.session.get(Goods, goods.id).title == GOOD_DATA["title"]


def test_owner_can_offline_goods(app, client, make_client):
    _register(client)
    goods = _goods(_current_user_id(), status="on_sale")

    response = client.post(f"/goods/{goods.id}/offline", follow_redirects=True)
    assert "已下架" in response.get_data(as_text=True)
    assert db.session.get(Goods, goods.id).status == "offline"

    # 下架后前台不可见：发布者自己还能看，别人看不到
    assert client.get(f"/goods/{goods.id}").status_code == 200
    with make_client() as guest:
        assert guest.get(f"/goods/{goods.id}").status_code == 404


def test_resubmit_rejected_goods(app, client):
    _register(client)
    goods = _goods(_current_user_id(), status="rejected")

    response = client.post(f"/goods/{goods.id}/resubmit", follow_redirects=True)
    assert "已重新提交" in response.get_data(as_text=True)
    assert db.session.get(Goods, goods.id).status == "pending"


def test_delete_goods_is_soft_delete(app, client):
    _register(client)
    goods = _goods(_current_user_id())

    response = client.post(f"/goods/{goods.id}/delete", follow_redirects=True)
    assert "已删除" in response.get_data(as_text=True)

    row = db.session.get(Goods, goods.id)
    assert row.status == "deleted"
    assert row.deleted_at is not None
    assert client.get(f"/goods/{goods.id}").status_code == 404


def test_cannot_delete_goods_with_active_order(app, client):
    """BR-04：已产生进行中订单的内容不可删除。"""
    _register(client)
    goods = _goods(_current_user_id())
    buyer = auth_service.register_user("20240002", "小周", "campus123")

    db.session.add(
        Order(
            order_no="20260101-000009",
            biz_type="goods",
            biz_id=goods.id,
            initiator_id=buyer.id,
            owner_id=goods.user_id,
            title_snapshot=goods.title,
            amount_cents=goods.price_cents,
            status="pending",
        )
    )
    db.session.commit()

    response = client.post(f"/goods/{goods.id}/delete", follow_redirects=True)
    assert "还有进行中的订单" in response.get_data(as_text=True)
    assert db.session.get(Goods, goods.id).status == "on_sale"


# ------------------------------------------------------------
# 我的发布页（FR-B04 的基础版）
# ------------------------------------------------------------
def test_my_posts_shows_goods(app, client):
    _register(client)
    _goods(_current_user_id(), title="我发布的一台显示器")

    body = client.get("/me/posts").get_data(as_text=True)
    assert "我发布的一台显示器" in body


def test_my_posts_requires_login(app, client):
    response = client.get("/me/posts", follow_redirects=False)
    assert response.status_code == 302
    assert "/auth/login" in response.headers["Location"]
