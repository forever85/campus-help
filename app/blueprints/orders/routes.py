"""订单详情、我的订单与订单操作（FR-F02 / FR-F03 / FR-F04 / FR-F06）。

写操作走页面表单 POST（8.1：页面用服务端渲染 + 表单 POST），
同时按 8.3 提供 /api/orders/<id>/... 的 JSON 版本给前端异步调用复用。
"""

from __future__ import annotations

from flask import flash, redirect, render_template, request, url_for
from flask_login import current_user

from app.blueprints.orders import orders_bp
from app.extensions import db
from app.services import catalog_service, content_service, order_service
from app.utils.errors import BusinessError, NotParticipant, PermissionDenied, ValidationError
from app.utils.pagination import read_page_args
from app.utils.permissions import login_required
from app.utils.response import CODE_HTTP_STATUS

# ------------------------------------------------------------
# 订单详情（FR-F02）
# ------------------------------------------------------------
@orders_bp.route("/orders/<int:order_id>")
@login_required
def detail(order_id: int):
    """订单详情。非参与者返回 403。"""
    order = order_service.get_order(order_id)
    role = order_service.require_participant(order, current_user.id)

    summary = order_service.business_summary(order)

    # BR-07：订单确认后才双方可见完整联系方式
    peer_id = order_service.counterparty_id(order, current_user.id)
    from app.models import User

    peer = db.session.get(User, peer_id)
    contact = None
    if order_service.contact_visible(order) and peer is not None:
        contact = {
            "wechat": peer.contact_wechat,
            "qq": peer.contact_qq,
            "phone": peer.contact_phone,
        }

    return render_template(
        "orders/detail.html",
        order=order,
        role=role,
        peer=peer,
        contact=contact,
        summary=summary,
        actions=order_service.available_actions(order, role),
        timeline=order_service.order_timeline(order),
        role_label=order_service.role_label(order, role),
        action_labels=ACTION_LABELS,
    )


ACTION_LABELS = {
    "confirm": "确认订单",
    "complete": "标记完成",
    "reject": "驳回完成",
    "cancel": "取消订单",
    "appeal": "发起申诉",
    "review": "评价对方",
}


# ------------------------------------------------------------
# 我的订单（FR-B05）
# ------------------------------------------------------------
@orders_bp.route("/me/orders")
@login_required
def my_orders():
    """我的订单：按发起/接收、业务类型、状态筛选。"""
    side = (request.args.get("side") or "").strip()
    biz_type = (request.args.get("type") or "").strip()
    status = (request.args.get("status") or "").strip()

    page, page_size = read_page_args()
    page_obj = order_service.list_user_orders(
        current_user.id,
        side=side if side in ("initiator", "owner") else "",
        biz_type=biz_type if biz_type in ("service", "goods", "task") else "",
        status=status,
        page=page,
        page_size=page_size,
    )

    # 每笔订单里“对方”是谁
    from app.models import User

    peer_ids = {
        order_service.counterparty_id(order, current_user.id) for order in page_obj.items
    }
    peers = {}
    if peer_ids:
        rows = db.session.query(User).filter(User.id.in_(peer_ids)).all()
        peers = {row.id: row for row in rows}

    # FR-B05：每笔订单显示"我是哪一方"，按业务类型分（我买入/我卖出、
    # 我预约/被预约、我接单/我发布），不能写死"我发起/我接收"
    order_roles = order_service.role_labels_short(page_obj.items, current_user.id)

    return render_template(
        "orders/list.html",
        page=page_obj,
        peers=peers,
        order_roles=order_roles,
        side=side,
        biz_type=biz_type,
        status=status,
        status_labels=ORDER_STATUS_LABELS,
        biz_labels=BIZ_LABELS,
    )


ORDER_STATUS_LABELS = {
    "pending": "待确认",
    "active": "进行中",
    "confirming": "待确认完成",
    "completed": "已完成",
    "cancelled": "已取消",
    "expired": "已过期",
}

BIZ_LABELS = {"service": "技能服务", "goods": "二手集市", "task": "悬赏任务"}


# ------------------------------------------------------------
# 订单操作（页面表单 POST）
# ------------------------------------------------------------
def _back_to(order_id: int):
    target = request.form.get("next") or request.referrer
    if target and target.startswith("/") and not target.startswith("//"):
        return redirect(target)
    return redirect(url_for("orders.detail", order_id=order_id))


def _run(action_callable, order_id: int, success: str):
    """执行订单动作并把 BusinessError 转成 flash 提示。

    非参与方（NotParticipant）例外：直接往上抛，由全局处理器返回 403，
    与 FR-F02“非参与者访问返回 403”保持一致。
    """
    try:
        action_callable()
    except NotParticipant:
        db.session.rollback()
        raise
    except BusinessError as exc:
        db.session.rollback()
        flash(exc.message, "error")
        return _back_to(order_id)

    flash(success, "success")
    return _back_to(order_id)


@orders_bp.route("/orders/<int:order_id>/confirm", methods=["POST"])
@login_required
def confirm(order_id: int):
    """确认订单：待确认 -> 进行中。"""
    return _run(
        lambda: order_service.confirm(order_id, current_user.id),
        order_id,
        "已确认订单",
    )


@orders_bp.route("/orders/<int:order_id>/complete", methods=["POST"])
@login_required
def complete(order_id: int):
    """发起完成 / 确认完成。"""
    return _run(
        lambda: order_service.complete(order_id, current_user.id),
        order_id,
        "操作成功",
    )


@orders_bp.route("/orders/<int:order_id>/reject", methods=["POST"])
@login_required
def reject(order_id: int):
    """驳回完成，必须填理由。"""
    reason = (request.form.get("reason") or "").strip()
    return _run(
        lambda: order_service.reject_completion(order_id, current_user.id, reason),
        order_id,
        "已驳回，订单回到进行中",
    )


@orders_bp.route("/orders/<int:order_id>/cancel", methods=["POST"])
@login_required
def cancel(order_id: int):
    """取消订单，必须填原因。"""
    reason = (request.form.get("reason") or "").strip()
    return _run(
        lambda: order_service.cancel(order_id, current_user.id, reason),
        order_id,
        "订单已取消",
    )


@orders_bp.route("/orders/<int:order_id>/appeal", methods=["POST"])
@login_required
def appeal(order_id: int):
    """发起申诉。"""
    reason = (request.form.get("reason") or "").strip()
    return _run(
        lambda: order_service.appeal(order_id, current_user.id, reason),
        order_id,
        "申诉已提交，管理员会尽快处理",
    )
