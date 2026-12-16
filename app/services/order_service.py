"""订单创建与流转（FR-F）。

三类业务共用一张 orders 表（SRS 6.9）：
  服务预约 -> initiator=需求方，owner=服务者
  商品交易 -> initiator=买家，   owner=卖家（求购时角色互换）
  任务接单 -> initiator=接单者， owner=发布者

状态流转一律走 app/services/state_service.py 的 transition_order，
它会在同一事务里同步业务表状态并写 order_logs（BR-15、SRS 6.9）。
"""

from __future__ import annotations

import random
import string

from sqlalchemy import update

from app.extensions import db
from app.models import Goods, Order, Service, Task
from app.models.base import now
from app.services import notify_service
from app.services.state_service import record_order_creation
from app.utils.errors import StateConflict, ValidationError


def generate_order_no() -> str:
    """生成订单号：日期 + 6 位数字，冲突重试。"""
    for _ in range(20):
        suffix = "".join(random.choices(string.digits, k=6))
        order_no = f"{now().strftime('%Y%m%d')}-{suffix}"
        exists = (
            db.session.query(Order.id).filter(Order.order_no == order_no).first()
        )
        if not exists:
            return order_no
    raise ValidationError("订单号生成失败，请重试")


def _snapshot_title(obj) -> str:
    """订单标题快照（FR：订单保存业务快照，避免原内容修改后订单信息失真）。"""
    return obj.title


def create_service_order(
    service: Service,
    initiator_id: int,
    appointment_at=None,
    requirement: str = "",
    note: str = "",
) -> Order:
    """服务预约（FR-C06 / 6.3）。

    校验：
      * 不能预约自己的服务；
      * 同一用户对同一服务不能有多个进行中预约（数据库部分唯一索引兜底）；
      * 账号状态正常；
      * 双方未互相拉黑。
    """
    from app.services.auth_service import assert_not_muted
    from app.utils.permissions import ensure_not_blocked

    if service.user_id == initiator_id:
        raise ValidationError("不能预约自己发布的服务")
    if service.status != "online":
        raise StateConflict("该服务当前不可预约")
    if service.deleted_at is not None:
        raise ValidationError("该服务已被删除")

    assert_not_muted(_user(initiator_id), "预约服务")
    ensure_not_blocked(initiator_id, service.user_id)

    # 同一用户对同一服务只能有一个进行中的预约
    # 数据库的部分唯一索引 uq_orders_active_service 会兜底，这里先查一次给出友好提示
    existing = (
        db.session.query(Order)
        .filter(
            Order.biz_type == "service",
            Order.biz_id == service.id,
            Order.initiator_id == initiator_id,
            Order.status.in_(("pending", "active", "confirming")),
        )
        .first()
    )
    if existing:
        raise StateConflict("你已经预约过这个服务了")

    order = Order(
        order_no=generate_order_no(),
        biz_type="service",
        biz_id=service.id,
        initiator_id=initiator_id,
        owner_id=service.user_id,
        title_snapshot=_snapshot_title(service),
        amount_cents=service.price_cents,
        amount_type=(
            "cash"
            if service.price_type == "fixed"
            else ("free" if service.price_type == "free" else "negotiable")
        ),
        status="pending",
        appointment_at=appointment_at,
    )
    db.session.add(order)
    db.session.flush()  # 拿到 order.id

    # 订单落 pending，同一事务里写首条日志
    record_order_creation(
        order,
        operator_id=initiator_id,
        action="create",
        note=requirement or note or None,
    )

    notify_service.notify(
        service.user_id,
        "order",
        "你有新的服务预约",
        f"「{service.title}」收到一条预约申请，请及时确认。",
        link=f"/orders/{order.id}",
    )
    db.session.commit()
    return order


def create_goods_order(goods: Goods, initiator_id: int, message: str = "") -> Order:
    """商品下单（FR-D05 / 6.4）。

    同一商品同一时间只允许一个有效订单——数据库的部分唯一索引
    uq_orders_active_goods 会兜底，这里再查一次给出友好提示。
    """
    from app.services.auth_service import assert_not_muted
    from app.utils.permissions import ensure_not_blocked

    if goods.user_id == initiator_id:
        raise ValidationError("不能购买或响应自己发布的信息")
    if goods.status != "on_sale":
        raise StateConflict("该信息当前不可下单")
    if goods.deleted_at is not None:
        raise ValidationError("该信息已被删除")

    assert_not_muted(_user(initiator_id), "下单")
    ensure_not_blocked(initiator_id, goods.user_id)

    existing = (
        db.session.query(Order)
        .filter(
            Order.biz_type == "goods",
            Order.biz_id == goods.id,
            Order.status.in_(("pending", "active", "confirming")),
        )
        .first()
    )
    if existing:
        raise StateConflict("这条信息已被其他同学预订了")

    order = Order(
        order_no=generate_order_no(),
        biz_type="goods",
        biz_id=goods.id,
        initiator_id=initiator_id,
        owner_id=goods.user_id,
        title_snapshot=_snapshot_title(goods),
        amount_cents=goods.price_cents,
        amount_type="cash",
        status="pending",
    )
    db.session.add(order)
    db.session.flush()

    # 同一事务里把商品置为“已预订”（BR-05、SRS 6.9）
    record_order_creation(
        order,
        operator_id=initiator_id,
        action="create",
        note=message or None,
    )

    notify_service.notify(
        goods.user_id,
        "order",
        "你有新的下单请求",
        f"「{goods.title}」有同学想要，请及时确认。",
        link=f"/orders/{order.id}",
    )
    db.session.commit()
    return order


def accept_task(task_id: int, assignee_id: int) -> Order:
    """接单（FR-E04 / BR-06）。

    接单必须原子：条件更新 tasks 的受影响行数为 1 才算抢到，
    抢到后在同一事务里建订单（订单状态 active）。
    """
    from app.services.auth_service import assert_not_muted
    from app.utils.permissions import ensure_not_blocked

    task = db.session.get(Task, task_id)
    if task is None or task.deleted_at is not None:
        raise ValidationError("任务不存在")
    if task.publisher_id == assignee_id:
        raise ValidationError("不能接自己发布的任务")
    if task.status != "open":
        raise StateConflict("任务已被其他同学接单")
    if task.deadline and task.deadline <= now():
        raise StateConflict("任务已超过截止时间")

    assert_not_muted(_user(assignee_id), "接单")
    ensure_not_blocked(assignee_id, task.publisher_id)

    # 原子抢单：只有把 open 改成 taken 的那一次才算成功
    result = db.session.execute(
        update(Task)
        .where(Task.id == task_id, Task.status == "open")
        .values(status="taken", assignee_id=assignee_id, updated_at=now().strftime("%Y-%m-%d %H:%M:%S"))
    )
    if result.rowcount != 1:
        db.session.rollback()
        raise StateConflict("任务已被其他同学接单")

    order = Order(
        order_no=generate_order_no(),
        biz_type="task",
        biz_id=task.id,
        initiator_id=assignee_id,
        owner_id=task.publisher_id,
        title_snapshot=task.title,
        amount_cents=task.reward_cents,
        amount_type=task.reward_type,
        status="active",
    )
    db.session.add(order)
    db.session.flush()

    record_order_creation(
        order,
        operator_id=assignee_id,
        action="accept",
    )

    notify_service.notify(
        task.publisher_id,
        "task",
        "你的任务有人接了",
        f"「{task.title}」已被接单，请留意进度。",
        link=f"/orders/{order.id}",
    )
    db.session.commit()
    return order


def _user(user_id: int):
    from app.models import User

    user = db.session.get(User, user_id)
    if user is None:
        raise ValidationError("用户不存在")
    return user


def user_order_no(order: Order) -> str:
    """订单号对外展示。"""
    return order.order_no
