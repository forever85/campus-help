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
from datetime import timedelta

from app.models import Goods, Order, Service, Task, User
from app.models.base import now
from app.services import notify_service
from app.services.state_service import record_order_creation, transition_order
from app.utils.errors import (
    NotFound,
    NotParticipant,
    PermissionDenied,
    StateConflict,
    ValidationError,
)
from app.utils.pagination import Page, paginate
from app.utils.settings import get_setting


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
      * 期望时间必填，且必须晚于当前时间；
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

    # 期望时间：必填 + 必须是未来时间。
    # 前端的 datetime-local 只有 min 属性，绕开页面直接打接口就能提交过去时间，
    # 所以这条校验必须落在服务端（与任务截止时间同一套口径）。
    # 位置跟接单（accept_task）一致：先判归属与状态，再判时间，最后判账号状态，
    # 这样“预约自己的服务”“服务已下架”这类更根本的错误不会被时间问题盖住。
    if appointment_at is None:
        raise ValidationError("请选择期望时间")
    if appointment_at <= now():
        raise ValidationError("期望时间必须晚于当前时间")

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


# ------------------------------------------------------------
# 状态流转（FR-F03 / FR-F04 / 6.9）
# ------------------------------------------------------------
# 谁负责“发起完成”。服务是服务者点完成、需求方确认；
# 商品与任务都是发起方（买家/接单者）发起、发布者确认。
COMPLETE_STARTER_ROLE = {
    "service": "owner",
    "goods": "initiator",
    "task": "initiator",
}

# 订单双方的角色文案。商品求购时含义会反过来，模板里按 trade_type 再提示一次。
ROLE_LABELS = {
    "service": {"initiator": "我是需求方", "owner": "我是服务者"},
    "goods": {"initiator": "我是下单方", "owner": "我是发布者"},
    "task": {"initiator": "我是接单者", "owner": "我是发布者"},
}


def get_order(order_id: int) -> Order:
    order = db.session.get(Order, order_id)
    if order is None:
        raise NotFound("订单不存在")
    return order


def require_participant(order: Order, user_id: int) -> str:
    """校验是订单参与方，返回角色（initiator / owner）。

    FR-F02：非参与者访问返回 403。
    """
    if order.initiator_id == user_id:
        return "initiator"
    if order.owner_id == user_id:
        return "owner"
    raise NotParticipant()


def counterparty_id(order: Order, user_id: int) -> int:
    return order.owner_id if order.initiator_id == user_id else order.initiator_id


def _assert_counterparty_active(order: Order, operator_id: int) -> None:
    """6.8：订单对方账号被封禁时，进行中订单冻结。"""
    peer = db.session.get(User, counterparty_id(order, operator_id))
    if peer is not None and peer.status in ("banned", "inactive"):
        raise PermissionDenied("对方账号状态异常，订单已冻结，请联系管理员处理")


def confirm(order_id: int, operator_id: int) -> Order:
    """确认订单：待确认 -> 进行中。由内容发布者执行（6.9 三类一致）。"""
    order = get_order(order_id)
    require_participant(order, operator_id)
    if operator_id != order.owner_id:
        raise PermissionDenied("只有内容发布者可以确认这笔订单")
    _assert_counterparty_active(order, operator_id)

    transition_order(order, "active", operator_id=operator_id, action="confirm")
    notify_service.notify(
        order.initiator_id,
        "order",
        "订单已确认",
        f"「{order.title_snapshot}」已确认，可以进行下一步了。",
        link=f"/orders/{order.id}",
    )
    db.session.commit()
    return order


def complete(order_id: int, operator_id: int) -> Order:
    """完成相关动作，一个入口两种语义：

      active     -> confirming：由 COMPLETE_STARTER_ROLE 指定的那一方发起完成
      confirming -> completed ：由另一方确认完成
    """
    order = get_order(order_id)
    role = require_participant(order, operator_id)
    _assert_counterparty_active(order, operator_id)

    if order.status == "active":
        starter = COMPLETE_STARTER_ROLE[order.biz_type]
        if role != starter:
            raise PermissionDenied("这一步由对方发起完成")
        transition_order(order, "confirming", operator_id=operator_id, action="complete_request")
        notify_service.notify(
            counterparty_id(order, operator_id),
            "order",
            "对方已发起完成",
            f"「{order.title_snapshot}」对方已标记完成，请确认。",
            link=f"/orders/{order.id}",
        )
    elif order.status == "confirming":
        starter = COMPLETE_STARTER_ROLE[order.biz_type]
        if role == starter:
            raise PermissionDenied("需要由对方确认完成")
        transition_order(order, "completed", operator_id=operator_id, action="complete_confirm")
        notify_service.notify(
            counterparty_id(order, operator_id),
            "order",
            "订单已完成",
            f"「{order.title_snapshot}」已完成，可以在 7 天内评价对方。",
            link=f"/orders/{order.id}",
        )
    else:
        raise StateConflict("当前状态不能执行完成操作")

    db.session.commit()
    return order


def reject_completion(order_id: int, operator_id: int, reason: str) -> Order:
    """驳回完成：待确认完成 -> 进行中。由确认方执行，必须填理由。"""
    order = get_order(order_id)
    role = require_participant(order, operator_id)
    starter = COMPLETE_STARTER_ROLE[order.biz_type]
    if role == starter:
        raise PermissionDenied("需要由对方驳回")

    transition_order(order, "active", operator_id=operator_id, action="complete_reject", note=reason)
    notify_service.notify(
        counterparty_id(order, operator_id),
        "order",
        "完成被驳回",
        f"「{order.title_snapshot}」的完成申请被驳回，原因：{reason}",
        link=f"/orders/{order.id}",
    )
    db.session.commit()
    return order


def cancel(order_id: int, operator_id: int, reason: str) -> Order:
    """取消订单（FR-F04）。

      待确认：双方可直接取消，必须填原因；
      进行中：P0 只允许管理员介入取消（见 FR-F04 的优先级标注），
              参与方要取消请走申诉，由管理员处理；
      已完成：不可取消。
    完成后业务表状态同步恢复（商品回到在售、任务回到待接单）。
    """
    if not (reason or "").strip():
        raise ValidationError("取消必须填写原因")

    order = get_order(order_id)
    require_participant(order, operator_id)

    if order.status == "pending":
        transition_order(order, "cancelled", operator_id=operator_id, action="cancel", note=reason)
    elif order.status == "active":
        raise PermissionDenied("进行中的订单需要管理员介入才能取消，请先发起申诉")
    else:
        raise StateConflict("当前状态不能取消")

    notify_service.notify(
        counterparty_id(order, operator_id),
        "order",
        "订单已取消",
        f"「{order.title_snapshot}」已被对方取消，原因：{reason}",
        link=f"/orders/{order.id}",
    )
    db.session.commit()
    return order


def cancel_by_admin(order_id: int, admin_id: int, reason: str) -> Order:
    """管理员介入取消（FR-F04 / FR-F06）。

    进行中的订单走这里，业务表状态会一并恢复到可交易状态。
    """
    from app.services.audit_service import log_admin_action

    if not (reason or "").strip():
        raise ValidationError("取消必须填写原因")

    order = get_order(order_id)
    if order.status not in ("pending", "active", "confirming"):
        raise StateConflict("只能取消未结束的订单")

    transition_order(order, "cancelled", operator_id=admin_id, action="admin_cancel", note=reason)
    log_admin_action(admin_id, "order_cancel", "order", order.id, {"reason": reason})

    for user_id in (order.initiator_id, order.owner_id):
        notify_service.notify(
            user_id,
            "order",
            "订单已被管理员取消",
            f"「{order.title_snapshot}」已由管理员取消，原因：{reason}",
            link=f"/orders/{order.id}",
        )
    db.session.commit()
    return order


def appeal(order_id: int, operator_id: int, reason: str) -> Order:
    """发起申诉（FR-F06，P1）。

    没有单独的申诉表，用 order_logs 记一条 appeal，并把理由通知给全体管理员。
    证据图片暂不支持——images 表的 target_type 里没有 order（见 schema.sql）。
    """
    from app.models import User

    reason = (reason or "").strip()
    if not reason:
        raise ValidationError("申诉必须填写原因")
    # 申诉要交给管理员处理，"有问题"三个字没人能处理。
    # /prohibited 页面也是这个口径（"不少于 10 字"）。
    if len(reason) < 10:
        raise ValidationError("申诉理由不少于 10 个字")

    order = get_order(order_id)
    require_participant(order, operator_id)
    if order.status in ("completed", "cancelled", "expired"):
        raise StateConflict("已结束的订单不能再申诉")

    from app.models.order import OrderLog

    db.session.add(
        OrderLog(
            order_id=order.id,
            from_status=order.status,
            to_status=order.status,
            operator_id=operator_id,
            action="appeal",
            note=reason,
        )
    )

    admins = db.session.query(User).filter(User.role == "admin", User.status == "active").all()
    for admin in admins:
        notify_service.notify(
            admin.id,
            "order",
            "有订单申诉待处理",
            f"订单 {order.order_no}「{order.title_snapshot}」收到申诉：{reason}",
            link=f"/admin/orders/{order.id}",
        )
    db.session.commit()
    return order


def order_timeline(order: Order) -> list[dict]:
    """订单状态时间线（/api/orders/<id>/logs）。"""
    from app.models.order import OrderLog

    rows = (
        db.session.query(OrderLog)
        .filter(OrderLog.order_id == order.id)
        .order_by(OrderLog.created_at.asc(), OrderLog.id.asc())
        .all()
    )
    names = _user_names([row.operator_id for row in rows if row.operator_id])
    return [
        {
            "id": row.id,
            "from_status": row.from_status,
            "to_status": row.to_status,
            "action": row.action,
            "note": row.note,
            "operator_id": row.operator_id,
            "operator_name": names.get(row.operator_id),
            # 返回 datetime，交给调用方决定怎么格式化：
            # 模板用 |dt 过滤器，JSON 接口自己转字符串
            "created_at": row.created_at,
        }
        for row in rows
    ]


def _user_names(ids: list[int]) -> dict[int, str]:
    if not ids:
        return {}
    from app.models import User

    rows = db.session.query(User.id, User.nickname).filter(User.id.in_(ids)).all()
    return {row.id: row.nickname for row in rows}


def list_user_orders(
    user_id: int,
    side: str = "",
    biz_type: str = "",
    status: str = "",
    page: int = 1,
    page_size: int = 12,
) -> Page:
    """我的订单（FR-F02 / FR-B05）。

    side: initiator=我发起的，owner=我接收的，空=全部
    """
    stmt = db.select(Order)
    if side == "initiator":
        stmt = stmt.where(Order.initiator_id == user_id)
    elif side == "owner":
        stmt = stmt.where(Order.owner_id == user_id)
    else:
        stmt = stmt.where((Order.initiator_id == user_id) | (Order.owner_id == user_id))
    if biz_type:
        stmt = stmt.where(Order.biz_type == biz_type)
    if status:
        stmt = stmt.where(Order.status == status)

    stmt = stmt.order_by(Order.created_at.desc(), Order.id.desc())
    return paginate(stmt, page=page, page_size=page_size)


# ------------------------------------------------------------
# 超时关闭（FR-F05 / 6.10）
# ------------------------------------------------------------
def expire_stale_orders(hours: int | None = None) -> int:
    """把超时未处理的待确认订单推进为“已过期”。

    幂等：条件更新只命中 status='pending' 且已超时的行，重复执行不会有副作用。
    过期不是取消（BR-16），不扣信用分；商品会恢复在售、任务恢复待接单。
    """
    from app.utils.settings import get_int_setting

    if hours is None:
        hours = get_int_setting("order_timeout_hours", 24)

    deadline = now() - timedelta(hours=hours)
    rows = (
        db.session.query(Order)
        .filter(Order.status == "pending", Order.created_at < deadline)
        .all()
    )

    for order in rows:
        transition_order(
            order,
            "expired",
            operator_id=None,
            action="timeout",
            note=f"待确认超过 {hours} 小时未处理，自动关闭",
        )
        for user_id in (order.initiator_id, order.owner_id):
            notify_service.notify(
                user_id,
                "order",
                "订单已超时关闭",
                f"「{order.title_snapshot}」因超过 {hours} 小时未确认已自动关闭。",
                link=f"/orders/{order.id}",
            )

    if rows:
        db.session.commit()
    return len(rows)


# ------------------------------------------------------------
# 当前用户能做什么（FR-F02 的“可执行操作”）
# ------------------------------------------------------------
def available_actions(order: Order, role: str) -> list[str]:
    """返回当前角色在这笔订单上可执行的动作。

    动作名与前端按钮、接口一一对应：confirm / complete / reject / cancel / appeal
    """
    actions: list[str] = []

    if order.status == "pending":
        # 待确认：发布者确认，双方都可以直接取消（FR-F04）
        if role == "owner":
            actions.append("confirm")
        actions.append("cancel")

    elif order.status == "active":
        # 进行中：约定的那一方发起完成；取消要走管理员介入，所以只给申诉
        if role == COMPLETE_STARTER_ROLE[order.biz_type]:
            actions.append("complete")
        actions.append("appeal")

    elif order.status == "confirming":
        # 待确认完成：另一方确认或驳回
        if role != COMPLETE_STARTER_ROLE[order.biz_type]:
            actions.append("complete")
            actions.append("reject")
        actions.append("appeal")

    return actions


def contact_visible(order: Order) -> bool:
    """BR-07 / 6.3：订单确认后（进行中及之后）双方可见完整联系方式。"""
    return order.status in ("active", "confirming", "completed")


def visible_contact(order: Order, peer) -> tuple[dict | None, str]:
    """对方联系方式（BR-07 / FR-B09 / 4.4 数据可见性规则）。

    返回 (联系方式, 隐藏原因)：
      * 联系方式为 None 时，隐藏原因说明为什么不给：
        "private" 对方设了仅自己可见；"not_yet" 订单还没到可见的时候；
      * 联系方式里的 masked 为 True 表示只给脱敏号码。

    三条规则依次判断：
      1. 用户自己选了"仅自己可见" → 谁都不给（用户的意愿优先）；
      2. 平台策略 always（FR-K08，始终可见脱敏）→ 给脱敏号码；
      3. 平台策略 after_order（默认）→ 订单进行中及之后给完整号码。
    """
    if peer is None:
        return None, "missing"

    if peer.contact_visibility == "private":
        return None, "private"

    policy = get_setting("contact_visibility") or "after_order"
    if policy == "always":
        masked = peer.masked_contact()
        masked["masked"] = True
        return masked, ""

    if contact_visible(order):
        return {
            "wechat": peer.contact_wechat,
            "qq": peer.contact_qq,
            "phone": peer.contact_phone,
            "masked": False,
        }, ""

    return None, "not_yet"


def role_label(order: Order, role: str) -> str:
    base = ROLE_LABELS.get(order.biz_type, {}).get(role, "")
    if order.biz_type == "goods" and role == "initiator":
        return "我是卖家（响应求购）" if _is_buying(order) else "我是买家"
    if order.biz_type == "goods" and role == "owner":
        return "我是求购者" if _is_buying(order) else "我是卖家"
    return base


def _is_buying(order: Order) -> bool:
    """这笔商品订单是不是“求购”方向。"""
    goods = db.session.get(Goods, order.biz_id)
    return bool(goods and goods.trade_type == "buy")


# 列表页用的角色标签（FR-B05）：
#   服务 -> 我预约 / 被预约
#   任务 -> 我接单 / 我发布
#   商品 -> 我买入 / 我卖出（求购方向另算，见 role_labels_short）
SHORT_ROLE_LABELS = {
    "service": {"initiator": "我预约", "owner": "被预约"},
    "task": {"initiator": "我接单", "owner": "我发布"},
}


def role_labels_short(orders, user_id: int) -> dict[int, str]:
    """批量算每笔订单"我是哪一方"的标签（FR-B05）。

    列表页原来写死"我发起/我接收"，跟需求对不上——三类业务的角色根本不是一回事。
    商品还分出售与求购两个方向，所以这里先把 goods 一次查出来，
    免得每单再查一次库。
    """
    goods_ids = {o.biz_id for o in orders if o.biz_type == "goods"}
    buying_ids: set[int] = set()
    if goods_ids:
        rows = (
            db.session.query(Goods.id, Goods.trade_type)
            .filter(Goods.id.in_(goods_ids))
            .all()
        )
        buying_ids = {row.id for row in rows if row.trade_type == "buy"}

    labels: dict[int, str] = {}
    for order in orders:
        role = "initiator" if order.initiator_id == user_id else "owner"
        labels[order.id] = _short_role_label(order, role, order.biz_id in buying_ids)
    return labels


def _short_role_label(order: Order, role: str, is_buying: bool) -> str:
    if order.biz_type == "goods":
        # 出售方向：发布者是卖家；求购方向：发布者是求购方，回应的人才是卖家
        if role == "initiator":
            return "我卖出" if is_buying else "我买入"
        return "我求购" if is_buying else "我卖出"
    return SHORT_ROLE_LABELS.get(order.biz_type, {}).get(role, "")


def business_summary(order: Order) -> dict:
    """订单关联的业务摘要，用于详情页展示。"""
    model = {"service": Service, "goods": Goods, "task": Task}[order.biz_type]
    obj = db.session.get(model, order.biz_id)
    return {
        "object": obj,
        "title": order.title_snapshot,
        "amount_cents": order.amount_cents,
        "amount_type": order.amount_type,
        "link": f"/{'services' if order.biz_type == 'service' else order.biz_type if order.biz_type == 'goods' else 'tasks'}/{order.biz_id}",
        "exists": obj is not None and obj.deleted_at is None,
    }
