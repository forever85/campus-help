"""订单中心（FR-F01—F06、6.9 状态对照表）。

三类业务的流转角色不一样，这里把三条完整链路都走一遍：
  服务：需求方下单 → 服务者确认 → 服务者发起完成 → 需求方确认
  商品：买家下单   → 卖家确认   → 买家发起完成   → 卖家确认
  任务：接单者接单（直接进行中） → 接单者提交完成 → 发布者确认
"""

from __future__ import annotations

from datetime import timedelta

from app.extensions import db
from app.models import Goods, Notification, Order, OrderLog, Service, Task, User
from app.models.base import now
from app.services import auth_service, order_service


# ------------------------------------------------------------
# 造数据
# ------------------------------------------------------------
def _service_order(app, owner_client, requester_client):
    """服务订单：owner_client 是服务者，requester_client 是需求方。"""
    owner = db.session.query(User).filter_by(student_no="20240001").one()
    service = Service(
        user_id=owner.id,
        category_id=1,
        title="Windows 重装服务",
        description="提供系统重装与软件安装服务，可现场验货。",
        price_type="fixed",
        price_cents=3000,
        service_mode="offline",
        campus_id=1,
        location="东区宿舍",
        available_time="周末",
        status="online",
    )
    db.session.add(service)
    db.session.commit()

    from app.services import auth_service as _auth

    requester = _auth.register_user("20240002", "小周", "campus123")
    order = order_service.create_service_order(
        service, requester.id, appointment_at=now() + timedelta(days=1),
        requirement="需要重装系统",
    )
    return order


def _goods_order(app, owner_client):
    owner = db.session.query(User).filter_by(student_no="20240001").one()
    goods = Goods(
        user_id=owner.id,
        category_id=8,
        trade_type="sell",
        title="27 寸显示器",
        description="九成新，校内自提，可现场验货。",
        price_cents=48000,
        condition="like_new",
        trade_method="pickup",
        campus_id=1,
        location="东区",
        status="on_sale",
    )
    db.session.add(goods)
    db.session.commit()

    buyer = auth_service.register_user("20240002", "小周", "campus123")
    order = order_service.create_goods_order(goods, buyer.id, message="我要了")
    return order, goods


def _task_order(app, owner_client):
    publisher = db.session.query(User).filter_by(student_no="20240001").one()
    task = Task(
        publisher_id=publisher.id,
        category_id=11,
        title="代取快递",
        description="帮忙到菜鸟驿站取两个快递，送到宿舍楼下。",
        reward_type="cash",
        reward_cents=500,
        deadline=now() + timedelta(days=2),
        campus_id=1,
        location="西区",
        status="open",
    )
    db.session.add(task)
    db.session.commit()

    taker = auth_service.register_user("20240002", "小周", "campus123")
    order = order_service.accept_task(task.id, taker.id)
    return order, task


def _login_owner(app, client):
    """注册服务者并登录。"""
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
    return client


def _user(student_no="20240001") -> User:
    return db.session.query(User).filter_by(student_no=student_no).one()


# ------------------------------------------------------------
# FR-F03 服务订单全链路
# ------------------------------------------------------------
def test_service_order_full_flow(app, client, make_client):
    _login_owner(app, client)
    order = _service_order(app, client, None)
    owner_id = _user().id
    requester_id = _user("20240002").id

    # 订单落在待确认
    assert order.status == "pending"

    with make_client(("20240002", "campus123")) as requester:
        # 需求方不能确认订单（只有发布者能确认）
        response = requester.post(f"/orders/{order.id}/confirm", follow_redirects=True)
        assert "只有内容发布者可以确认" in response.get_data(as_text=True)

        # 需求方在待确认阶段也不能发起完成
        response = requester.post(f"/orders/{order.id}/complete", follow_redirects=True)
        assert "当前状态不能执行完成操作" in response.get_data(as_text=True)

    # 服务者确认 -> 进行中
    response = client.post(f"/orders/{order.id}/confirm", follow_redirects=True)
    assert "已确认订单" in response.get_data(as_text=True)
    assert db.session.get(Order, order.id).status == "active"

    # 服务者发起完成 -> 待确认完成（服务这一步是发布者发起）
    response = client.post(f"/orders/{order.id}/complete", follow_redirects=True)
    assert "操作成功" in response.get_data(as_text=True)
    assert db.session.get(Order, order.id).status == "confirming"

    # 服务者不能再确认完成
    response = client.post(f"/orders/{order.id}/complete", follow_redirects=True)
    assert "需要由对方确认完成" in response.get_data(as_text=True)

    with make_client(("20240002", "campus123")) as requester:
        response = requester.post(f"/orders/{order.id}/complete", follow_redirects=True)
        assert "操作成功" in response.get_data(as_text=True)

    assert db.session.get(Order, order.id).status == "completed"

    # 时间线完整
    timeline = order_service.order_timeline(db.session.get(Order, order.id))
    actions = [row["action"] for row in timeline]
    assert actions == ["create", "confirm", "complete_request", "complete_confirm"]


def test_service_order_confirm_requires_reason_free(app, client):
    """取消必须填原因。"""
    _login_owner(app, client)
    order = _service_order(app, client, None)

    response = client.post(f"/orders/{order.id}/cancel", data={"reason": ""},
                           follow_redirects=True)
    assert "取消必须填写原因" in response.get_data(as_text=True)
    assert db.session.get(Order, order.id).status == "pending"


def test_pending_order_can_be_cancelled_by_either_side(app, client, make_client):
    _login_owner(app, client)
    order = _service_order(app, client, None)

    with make_client(("20240002", "campus123")) as requester:
        response = requester.post(f"/orders/{order.id}/cancel",
                                  data={"reason": "临时有事"},
                                  follow_redirects=True)
        assert "订单已取消" in response.get_data(as_text=True)

    row = db.session.get(Order, order.id)
    assert row.status == "cancelled"
    assert "临时有事" in row.cancel_reason


# ------------------------------------------------------------
# FR-F04 取消规则
# ------------------------------------------------------------
def test_active_order_cannot_be_cancelled_by_participant(app, client):
    """进行中取消需要管理员介入（FR-F04 的 P0 口径）。"""
    _login_owner(app, client)
    order = _service_order(app, client, None)
    order_service.confirm(order.id, _user().id)

    response = client.post(f"/orders/{order.id}/cancel",
                           data={"reason": "不想做了"}, follow_redirects=True)
    assert "需要管理员介入" in response.get_data(as_text=True)
    assert db.session.get(Order, order.id).status == "active"


def test_completed_order_cannot_be_cancelled(app, client, make_client):
    _login_owner(app, client)
    order = _service_order(app, client, None)
    owner_id = _user().id
    order_service.confirm(order.id, owner_id)
    order_service.complete(order.id, owner_id)

    with make_client(("20240002", "campus123")) as requester:
        order_service.complete(order.id, _user("20240002").id)

    response = client.post(f"/orders/{order.id}/cancel",
                           data={"reason": "反悔了"}, follow_redirects=True)
    assert "当前状态不能取消" in response.get_data(as_text=True)


def test_admin_cancel_active_order(app, client, make_client):
    """管理员介入取消进行中的订单，商品恢复在售。"""
    _login_owner(app, client)

    admin = auth_service.register_user("ADMIN00002", "审核员", "campus123")
    admin.role = "admin"
    admin.password_hash = auth_service.hash_password("admin12345")
    db.session.commit()

    order, goods = _goods_order(app, client)
    admin_id = admin.id
    order_service.confirm(order.id, goods.user_id)
    assert db.session.get(Goods, goods.id).status == "reserved"

    order_service.cancel_by_admin(order.id, admin_id, "双方协商一致，管理员介入取消")
    assert db.session.get(Order, order.id).status == "cancelled"
    assert db.session.get(Goods, goods.id).status == "on_sale"


def test_cancel_restores_goods_to_on_sale(app, client):
    """取消后关联业务状态同步恢复（BR-05）。"""
    _login_owner(app, client)
    order, goods = _goods_order(app, client)
    assert db.session.get(Goods, goods.id).status == "reserved"

    # 买家取消
    order_service.cancel(order.id, _user("20240002").id, "临时不要了")
    assert db.session.get(Order, order.id).status == "cancelled"
    assert db.session.get(Goods, goods.id).status == "on_sale"


# ------------------------------------------------------------
# FR-F02 权限与可见性
# ------------------------------------------------------------
def test_non_participant_gets_403(app, client, make_client):
    _login_owner(app, client)
    order = _service_order(app, client, None)
    auth_service.register_user("20240003", "小王", "campus123")

    with make_client(("20240003", "campus123")) as outsider:
        response = outsider.get(f"/orders/{order.id}")
        assert response.status_code == 403

        response = outsider.post(f"/orders/{order.id}/confirm")
        assert response.status_code == 403

        # JSON 接口同样返回 403 JSON
        response = outsider.post(f"/api/orders/{order.id}/confirm")
        assert response.status_code == 403
        assert response.get_json()["code"] == 40301


def test_contact_hidden_until_confirmed(app, client, make_client):
    """BR-07：订单确认后才显示完整联系方式。"""
    _login_owner(app, client)
    order = _service_order(app, client, None)
    owner = _user()
    owner.contact_phone = "13800138000"
    db.session.commit()

    with make_client(("20240002", "campus123")) as requester:
        body = requester.get(f"/orders/{order.id}").get_data(as_text=True)
        assert "13800138000" not in body
        assert "订单确认后" in body

    order_service.confirm(order.id, owner.id)

    with make_client(("20240002", "campus123")) as requester:
        body = requester.get(f"/orders/{order.id}").get_data(as_text=True)
        assert "13800138000" in body


def test_order_detail_shows_timeline(app, client):
    _login_owner(app, client)
    order = _service_order(app, client, None)
    order_service.confirm(order.id, _user().id)

    body = client.get(f"/orders/{order.id}").get_data(as_text=True)
    assert "状态时间线" in body
    assert "发起订单" in body
    assert "确认订单" in body


def test_logs_api(app, client):
    _login_owner(app, client)
    order = _service_order(app, client, None)

    response = client.get(f"/api/orders/{order.id}/logs")
    assert response.status_code == 200
    data = response.get_json()["data"]
    assert len(data) == 1
    assert data[0]["action"] == "create"
    assert data[0]["to_status"] == "pending"


def test_logs_api_requires_participant(app, client, make_client):
    _login_owner(app, client)
    order = _service_order(app, client, None)
    auth_service.register_user("20240003", "小王", "campus123")

    with make_client(("20240003", "campus123")) as outsider:
        response = outsider.get(f"/api/orders/{order.id}/logs")
        assert response.status_code == 403


# ------------------------------------------------------------
# FR-B05 我的订单
# ------------------------------------------------------------
def test_my_orders_list_and_filters(app, client):
    _login_owner(app, client)
    order = _service_order(app, client, None)

    body = client.get("/me/orders").get_data(as_text=True)
    assert "Windows 重装服务" in body
    assert order.order_no in body

    # 服务者是 owner 侧
    body = client.get("/me/orders?side=owner").get_data(as_text=True)
    assert order.order_no in body

    body = client.get("/me/orders?side=initiator").get_data(as_text=True)
    assert order.order_no not in body

    # 按状态筛选
    body = client.get("/me/orders?status=cancelled").get_data(as_text=True)
    assert "还没有订单" in body

    body = client.get("/me/orders?status=pending").get_data(as_text=True)
    assert order.order_no in body


def test_my_orders_shows_cancelled_and_expired_separately(app, client):
    """BR-16：取消与过期分开展示。"""
    _login_owner(app, client)
    order = _service_order(app, client, None)
    order_service.cancel(order.id, _user().id, "不做了")

    body = client.get("/me/orders?status=cancelled").get_data(as_text=True)
    assert order.order_no in body
    assert "已取消" in body

    body = client.get("/me/orders?status=expired").get_data(as_text=True)
    assert order.order_no not in body


# ------------------------------------------------------------
# FR-F05 超时关闭
# ------------------------------------------------------------
def test_expire_stale_order(app, client):
    _login_owner(app, client)
    order = _service_order(app, client, None)

    # 把创建时间挪到 25 小时前
    row = db.session.get(Order, order.id)
    row.created_at = now() - timedelta(hours=25)
    db.session.commit()

    count = order_service.expire_stale_orders()
    assert count == 1
    assert db.session.get(Order, order.id).status == "expired"


def test_expire_is_idempotent(app, client):
    """重复执行不产生副作用（6.10 的主方案要求）。"""
    _login_owner(app, client)
    order = _service_order(app, client, None)
    row = db.session.get(Order, order.id)
    row.created_at = now() - timedelta(hours=25)
    db.session.commit()

    assert order_service.expire_stale_orders() == 1
    assert order_service.expire_stale_orders() == 0

    logs = db.session.query(OrderLog).filter_by(order_id=order.id, action="timeout").count()
    assert logs == 1


def test_expire_restores_goods_on_sale(app, client):
    _login_owner(app, client)
    order, goods = _goods_order(app, client)

    row = db.session.get(Order, order.id)
    row.created_at = now() - timedelta(hours=25)
    db.session.commit()

    order_service.expire_stale_orders()
    assert db.session.get(Order, order.id).status == "expired"
    assert db.session.get(Goods, goods.id).status == "on_sale"


def test_expired_is_not_cancelled(app, client):
    """BR-16：超时记 expired，不是 cancelled。"""
    _login_owner(app, client)
    order = _service_order(app, client, None)
    row = db.session.get(Order, order.id)
    row.created_at = now() - timedelta(hours=25)
    db.session.commit()

    order_service.expire_stale_orders()
    timeline = order_service.order_timeline(db.session.get(Order, order.id))
    assert timeline[-1]["to_status"] == "expired"
    assert "取消" not in timeline[-1]["note"]


def test_lazy_expiry_runs_on_my_orders_page(app, client):
    """6.10 兜底：列表页会顺手推进超时订单。"""
    _login_owner(app, client)
    order = _service_order(app, client, None)
    row = db.session.get(Order, order.id)
    row.created_at = now() - timedelta(hours=25)
    db.session.commit()

    client.get("/me/orders")
    assert db.session.get(Order, order.id).status == "expired"


def test_order_timeout_respects_setting(app, client):
    """超时小时数来自 system_settings，不是硬编码。"""
    from app.models import SystemSetting

    _login_owner(app, client)
    order = _service_order(app, client, None)
    row = db.session.get(Order, order.id)
    row.created_at = now() - timedelta(hours=3)
    db.session.commit()

    # 默认 24 小时：3 小时前的订单不该过期
    assert order_service.expire_stale_orders() == 0

    db.session.get(SystemSetting, "order_timeout_hours").value = "2"
    db.session.commit()

    # 设置缓存是 app 上下文级的（一次请求只查一次库），
    # 测试里同一个 app 上下文跨了多次调用，所以要显式失效
    from app.utils.settings import invalidate_settings_cache

    invalidate_settings_cache()
    assert order_service.expire_stale_orders() == 1


# ------------------------------------------------------------
# FR-F06 申诉
# ------------------------------------------------------------
def test_appeal_notifies_admins(app, client):
    admin = auth_service.register_user("ADMIN00002", "审核员", "campus123")
    admin.role = "admin"
    db.session.commit()

    _login_owner(app, client)
    order = _service_order(app, client, None)
    owner_id = _user().id
    order_service.confirm(order.id, owner_id)

    response = client.post(f"/orders/{order.id}/appeal",
                           data={"reason": "对方一直不回复，希望管理员介入"},
                           follow_redirects=True)
    assert "申诉已提交" in response.get_data(as_text=True)

    note = (
        db.session.query(Notification)
        .filter(Notification.user_id == admin.id, Notification.type == "order")
        .first()
    )
    assert note is not None
    assert "申诉" in note.title

    timeline = order_service.order_timeline(db.session.get(Order, order.id))
    assert any(row["action"] == "appeal" for row in timeline)


def test_appeal_requires_reason(app, client):
    _login_owner(app, client)
    order = _service_order(app, client, None)

    response = client.post(f"/orders/{order.id}/appeal", data={"reason": ""},
                           follow_redirects=True)
    assert "申诉必须填写原因" in response.get_data(as_text=True)


# ------------------------------------------------------------
# 商品与任务链路
# ------------------------------------------------------------
def test_goods_order_flow(app, client, make_client):
    _login_owner(app, client)
    order, goods = _goods_order(app, client)
    owner_id = _user().id
    buyer_id = _user("20240002").id

    assert order.status == "pending"
    assert db.session.get(Goods, goods.id).status == "reserved"

    # 卖家确认 -> 进行中，商品保持已预订
    order_service.confirm(order.id, owner_id)
    assert db.session.get(Order, order.id).status == "active"
    assert db.session.get(Goods, goods.id).status == "reserved"

    # 买家发起完成（商品是发起方发起）
    order_service.complete(order.id, buyer_id)
    assert db.session.get(Order, order.id).status == "confirming"

    # 卖家确认完成 -> 商品已售出
    order_service.complete(order.id, owner_id)
    assert db.session.get(Order, order.id).status == "completed"
    assert db.session.get(Goods, goods.id).status == "sold"


def test_goods_with_two_active_orders_only_one_succeeds(app, client):
    """BR-05：同一商品同一时间只能有一个有效订单（TC-06）。"""
    _login_owner(app, client)
    order, goods = _goods_order(app, client)

    third = auth_service.register_user("20240003", "小王", "campus123")
    from app.utils.errors import StateConflict

    try:
        order_service.create_goods_order(goods, third.id)
        raise AssertionError("同一商品出现第二个有效订单")
    except StateConflict:
        pass


def test_task_order_flow(app, client, make_client):
    _login_owner(app, client)
    order, task = _task_order(app, client)
    publisher_id = _user().id
    taker_id = _user("20240002").id

    # 接单即建单，订单直接是进行中
    assert order.status == "active"
    assert db.session.get(Task, task.id).status == "taken"
    assert db.session.get(Task, task.id).assignee_id == taker_id

    # 接单者提交完成 -> 待确认
    order_service.complete(order.id, taker_id)
    assert db.session.get(Order, order.id).status == "confirming"
    assert db.session.get(Task, task.id).status == "submitted"

    # 发布者确认 -> 完成
    order_service.complete(order.id, publisher_id)
    assert db.session.get(Order, order.id).status == "completed"
    assert db.session.get(Task, task.id).status == "completed"


def test_task_concurrent_accept_only_one_wins(app, client):
    """BR-06：并发接单只有一个成功（TC-07）。"""
    _login_owner(app, client)
    publisher = _user()
    task = Task(
        publisher_id=publisher.id,
        category_id=11,
        title="并发测试任务",
        description="帮忙到菜鸟驿站取两个快递，送到宿舍楼下。",
        reward_type="cash",
        reward_cents=500,
        deadline=now() + timedelta(days=2),
        status="open",
    )
    db.session.add(task)
    db.session.commit()

    first = auth_service.register_user("20240002", "小周", "campus123")
    second = auth_service.register_user("20240003", "小王", "campus123")

    order_service.accept_task(task.id, first.id)

    from app.utils.errors import StateConflict

    try:
        order_service.accept_task(task.id, second.id)
        raise AssertionError("同一个任务被两个人接到")
    except StateConflict:
        pass

    assert db.session.get(Task, task.id).assignee_id == first.id
    assert db.session.query(Order).filter_by(biz_type="task", biz_id=task.id).count() == 1


def test_reject_completion_returns_to_active(app, client, make_client):
    _login_owner(app, client)
    order = _service_order(app, client, None)
    owner_id = _user().id

    order_service.confirm(order.id, owner_id)
    order_service.complete(order.id, owner_id)  # -> confirming

    with make_client(("20240002", "campus123")) as requester:
        response = requester.post(f"/orders/{order.id}/reject",
                                  data={"reason": "系统还是打不开，没弄好"},
                                  follow_redirects=True)
        assert "已驳回" in response.get_data(as_text=True)

    assert db.session.get(Order, order.id).status == "active"


# ------------------------------------------------------------
# 6.8 异常：对方被封禁时订单冻结
# ------------------------------------------------------------
def test_order_frozen_when_counterparty_banned(app, client, make_client):
    _login_owner(app, client)
    order = _service_order(app, client, None)
    owner_id = _user().id
    order_service.confirm(order.id, owner_id)

    peer = _user("20240002")
    peer.status = "banned"
    db.session.commit()

    response = client.post(f"/orders/{order.id}/complete", follow_redirects=True)
    assert "已冻结" in response.get_data(as_text=True)
    assert db.session.get(Order, order.id).status == "active"


# ------------------------------------------------------------
# FR-F01 订单号
# ------------------------------------------------------------
def test_order_no_is_unique_and_dated(app, client):
    _login_owner(app, client)
    order = _service_order(app, client, None)
    assert order.order_no.startswith(now().strftime("%Y%m%d") + "-")
    assert len(order.order_no) == 15

    other = order_service.generate_order_no()
    assert other != order.order_no


def test_order_amount_snapshot_does_not_change_with_content(app, client):
    """FR-F01：金额以发布时价格为准，内容改价不影响已有订单。"""
    _login_owner(app, client)
    order = _service_order(app, client, None)
    service = db.session.get(Service, order.biz_id)

    service.price_cents = 99900
    service.title = "改过的标题"
    db.session.commit()

    row = db.session.get(Order, order.id)
    assert row.amount_cents == 3000
    assert row.title_snapshot == "Windows 重装服务"
