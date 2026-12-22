"""状态变更的唯一入口（BR-15）。

BR-15：内容与订单的所有状态变更只能通过服务端服务层的状态机函数完成，
客户端不得传入目标状态；非法流转返回 409。

SRS 6.9：业务表状态与订单状态必须在同一事务内一起更新，不允许只改一边。

用法：

    from app.services.state_service import transition_order, transition_content

    transition_order(order, "active", operator_id=current_user.id, action="confirm")
"""

from __future__ import annotations

from typing import Any

from app.extensions import db
from app.models.base import now
from app.models.order import Order, OrderLog
from app.utils.errors import NotFound, StateConflict
from app.utils.state_machine import (
    ANNOUNCEMENT_MACHINE,
    CONTENT_MACHINE,
    GOODS_MACHINE,
    ORDER_MACHINE,
    REPORT_MACHINE,
    TASK_MACHINE,
    StateMachine,
)

# SRS 6.9：订单状态 -> 业务内容状态。服务是“可重复预约”的内容，状态不随订单变化。
ORDER_TO_CONTENT_STATUS: dict[str, dict[str, str]] = {
    "service": {},
    "goods": {
        "pending": "reserved",
        "active": "reserved",
        "confirming": "reserved",
        "completed": "sold",
        "cancelled": "on_sale",
        "expired": "on_sale",
    },
    "task": {
        "pending": "taken",
        "active": "taken",
        "confirming": "submitted",
        "completed": "completed",
        "cancelled": "cancelled",
        "expired": "expired",
    },
}

# 任务用独立状态机；商品/服务各用一台（“在架”状态名不同：on_sale / online）
_CONTENT_MACHINE_BY_BIZ = {"service": CONTENT_MACHINE, "goods": GOODS_MACHINE, "task": TASK_MACHINE}


def _write_order_log(
    order: Order,
    from_status: str | None,
    to_status: str,
    operator_id: int | None,
    action: str,
    note: str | None = None,
) -> None:
    db.session.add(
        OrderLog(
            order_id=order.id,
            from_status=from_status,
            to_status=to_status,
            operator_id=operator_id,
            action=action,
            note=note,
        )
    )


def record_order_creation(
    order: Order,
    operator_id: int | None = None,
    action: str = "create",
    note: str | None = None,
) -> Order:
    """订单创建时的初始化：同步业务表状态并写第一条 order_logs。

    创建不是“流转”，所以不经过状态机断言（pending -> pending 本来就非法）。
    但 SRS 6.9 要求业务表状态与订单状态同时落地，所以同步步骤不能省。
    """
    _sync_content_status(order, order.status)
    _write_order_log(order, None, order.status, operator_id, action, note)
    return order


def transition_order(
    order: Order,
    to_status: str,
    operator_id: int | None = None,
    action: str = "",
    note: str | None = None,
    machine: StateMachine = ORDER_MACHINE,
) -> Order:
    """订单状态流转。

    同一事务内：更新 orders.status -> 同步业务表状态 -> 写 order_logs。
    非法流转抛 StateConflict（409）。
    """
    from_status = order.status
    machine.assert_can(from_status, to_status)

    order.status = to_status
    if to_status == "completed":
        order.completed_at = now()
    elif to_status in ("cancelled", "expired"):
        order.cancel_reason = note or order.cancel_reason

    # 同步业务内容状态（SRS 6.9）
    _sync_content_status(order, to_status)

    _write_order_log(order, from_status, to_status, operator_id, action or to_status, note)
    return order


def _sync_content_status(order: Order, order_status: str) -> None:
    """把订单状态同步到对应的业务内容行。"""
    mapping = ORDER_TO_CONTENT_STATUS.get(order.biz_type, {})
    target = mapping.get(order_status)
    if not target:
        return

    if order.biz_type == "goods":
        from app.models.content import Goods

        goods = db.session.get(Goods, order.biz_id)
        if goods is None:
            raise NotFound("商品不存在")
        goods.status = target
    elif order.biz_type == "task":
        from app.models.content import Task

        task = db.session.get(Task, order.biz_id)
        if task is None:
            raise NotFound("任务不存在")
        task.status = target
        if order_status == "completed":
            task.completed_at = now()
    # service：状态不随订单变化


def transition_content(
    obj: Any,
    to_status: str,
    operator_id: int | None = None,
    action: str = "",
    note: str | None = None,
) -> Any:
    """内容状态流转（服务 / 商品 / 任务）。

    obj 需带 status 属性与可判断的 biz_type（三类内容模型都有 biz_type 属性：
    Service/Goods/Task）。非法流转抛 StateConflict（409）。
    """
    biz_type = getattr(obj, "biz_type", None)
    if biz_type is None:
        # 兜底：没有 biz_type 属性时按发布者字段区分（任务用 publisher_id）
        biz_type = "task" if hasattr(obj, "publisher_id") else "service"

    machine = _CONTENT_MACHINE_BY_BIZ.get(biz_type, CONTENT_MACHINE)
    from_status = obj.status
    machine.assert_can(from_status, to_status)

    obj.status = to_status
    if to_status == "rejected":
        obj.reject_reason = note
    if to_status == "deleted":
        obj.deleted_at = now()
    return obj


def transition_report(report: Any, to_status: str, handler_id: int | None = None,
                      note: str | None = None) -> Any:
    """举报状态流转（FR-J）。"""
    from_status = report.status
    REPORT_MACHINE.assert_can(from_status, to_status)
    report.status = to_status
    if handler_id is not None:
        report.handler_id = handler_id
    if note:
        report.handle_note = note
    if to_status in ("resolved", "rejected"):
        report.handled_at = now()
    return report


def transition_announcement(announcement: Any, to_status: str) -> Any:
    """公告状态流转。"""
    from_status = announcement.status
    ANNOUNCEMENT_MACHINE.assert_can(from_status, to_status)
    announcement.status = to_status
    if to_status == "published" and announcement.published_at is None:
        announcement.published_at = now()
    return announcement
