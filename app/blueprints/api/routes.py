"""跨模块的只读接口与统一下单接口。SRS 8.3。"""

from __future__ import annotations

from datetime import datetime

from flask import request
from flask_login import current_user

from app.blueprints.api import api_bp
from app.services import catalog_service, order_service
from app.utils.errors import ValidationError
from app.utils.permissions import admin_required, login_required
from app.utils.response import ok


@api_bp.route("/api/admin/campuses")
def campuses():
    """校区列表（发布页下拉用）。"""
    return ok(catalog_service.campus_options())


@api_bp.route("/api/categories")
def categories():
    """分类列表。biz_type 为空时返回三类全部。"""
    biz_type = (request.args.get("biz_type") or "").strip()
    if biz_type and biz_type not in ("service", "goods", "task"):
        from app.utils.errors import ValidationError

        raise ValidationError("业务类型不合法")
    data = {
        kind: catalog_service.category_options(kind)
        for kind in (["service", "goods", "task"] if not biz_type else [biz_type])
    }
    return ok(data)


@api_bp.route("/api/session")
def session_info():
    """当前会话信息，前端用来决定显示登录态还是登录按钮。"""
    if not current_user.is_authenticated:
        return ok({"authenticated": False})
    return ok(
        {
            "authenticated": True,
            "id": current_user.id,
            "nickname": current_user.nickname,
            "avatar_url": current_user.avatar_url,
            "role": current_user.role,
            "status": current_user.status,
            "credit_score": current_user.credit_score,
        }
    )


# ------------------------------------------------------------
# 创建订单（FR-C06 / FR-D05 / FR-E04）
# ------------------------------------------------------------
@api_bp.route("/api/orders", methods=["POST"])
@login_required
def create_order():
    """创建订单。

    biz_type=service -> 服务预约
    biz_type=goods  -> 商品下单 / 求购响应
    """
    payload = request.get_json(silent=True) or request.form.to_dict()
    biz_type = (payload.get("biz_type") or "").strip()

    try:
        biz_id = int(payload.get("biz_id"))
    except (TypeError, ValueError) as exc:
        raise ValidationError("参数不合法") from exc

    if biz_type == "service":
        from app.models import Service
        from app.extensions import db

        service = db.session.get(Service, biz_id)
        if service is None:
            raise ValidationError("服务不存在")

        appointment_at = _parse_datetime(payload.get("appointment_at"))
        order = order_service.create_service_order(
            service,
            initiator_id=current_user.id,
            appointment_at=appointment_at,
            requirement=(payload.get("requirement") or "").strip(),
            note=(payload.get("note") or "").strip(),
        )
    elif biz_type == "goods":
        from app.models import Goods
        from app.extensions import db

        goods = db.session.get(Goods, biz_id)
        if goods is None:
            raise ValidationError("商品不存在")

        order = order_service.create_goods_order(
            goods,
            initiator_id=current_user.id,
            message=(payload.get("message") or "").strip(),
        )
    else:
        raise ValidationError("业务类型不合法")

    return ok(
        {
            "id": order.id,
            "order_no": order.order_no,
            "status": order.status,
            "biz_type": order.biz_type,
            "biz_id": order.biz_id,
            "amount_cents": order.amount_cents,
        }
    )


def _parse_datetime(raw) -> datetime | None:
    """解析预约时间。接受 YYYY-MM-DD HH:MM:SS 与 YYYY-MM-DD。"""
    if not raw:
        return None
    text = str(raw).strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise ValidationError("时间格式不正确")


# ------------------------------------------------------------
# 后台接口（SRS 8.3）
# ------------------------------------------------------------
@api_bp.route("/api/admin/audits/<biz_type>/<int:content_id>", methods=["POST"])
@admin_required
def admin_audit(biz_type: str, content_id: int):
    """审核通过／驳回／下架。目标状态由服务端决定（BR-15）。"""
    from app.services import moderation_service

    payload = request.get_json(silent=True) or request.form.to_dict()
    action = (payload.get("action") or "").strip()
    reason = (payload.get("reason") or "").strip()

    if action == "approve":
        moderation_service.approve(biz_type, content_id, current_user.id, reason or None)
    elif action == "reject":
        moderation_service.reject(biz_type, content_id, current_user.id, reason)
    elif action == "offline":
        moderation_service.force_offline(biz_type, content_id, current_user.id, reason)
    elif action == "restore":
        moderation_service.restore(biz_type, content_id, current_user.id, reason or None)
    elif action == "delete":
        moderation_service.delete_content(biz_type, content_id, current_user.id, reason)
    else:
        raise ValidationError("未知的审核动作")

    return ok({"biz_type": biz_type, "id": content_id, "action": action})


@api_bp.route("/api/admin/users/<int:user_id>/status", methods=["POST"])
@admin_required
def admin_user_status(user_id: int):
    """禁言／封禁／解封。"""
    from app.extensions import db
    from app.models import User
    from app.services import admin_user_service

    user = db.session.get(User, user_id)
    if user is None:
        raise ValidationError("用户不存在")

    payload = request.get_json(silent=True) or request.form.to_dict()
    admin_user_service.set_user_status(
        user,
        (payload.get("status") or "").strip(),
        current_user.id,
        (payload.get("reason") or "").strip(),
    )
    return ok({"id": user.id, "status": user.status})


@api_bp.route("/api/admin/users/<int:user_id>/credit", methods=["POST"])
@admin_required
def admin_user_credit(user_id: int):
    """调整信用分。"""
    from app.extensions import db
    from app.models import User
    from app.services import admin_user_service

    user = db.session.get(User, user_id)
    if user is None:
        raise ValidationError("用户不存在")

    payload = request.get_json(silent=True) or request.form.to_dict()
    try:
        change = int(payload.get("change"))
    except (TypeError, ValueError) as exc:
        raise ValidationError("变动值不合法") from exc

    admin_user_service.adjust_credit(
        user, change, current_user.id, (payload.get("reason") or "").strip()
    )
    return ok({"id": user.id, "credit_score": user.credit_score})


@api_bp.route("/api/admin/reports/<int:report_id>/handle", methods=["POST"])
@admin_required
def admin_report_handle(report_id: int):
    """处理举报。"""
    from app.extensions import db
    from app.models import Report
    from app.services import report_service

    report = db.session.get(Report, report_id)
    if report is None:
        raise ValidationError("举报不存在")

    payload = request.get_json(silent=True) or request.form.to_dict()
    report_service.handle(
        report,
        (payload.get("action") or "").strip(),
        current_user.id,
        (payload.get("note") or "").strip(),
    )
    return ok({"id": report.id, "status": report.status})


@api_bp.route("/api/admin/stats")
@admin_required
def admin_stats():
    """看板数据（FR-K02）。"""
    from app.services import admin_stats_service

    return ok(
        {
            "overview": admin_stats_service.overview(),
            "pending": admin_stats_service.pending_breakdown(),
            "user_trend": admin_stats_service.user_trend(),
            "order_trend": admin_stats_service.order_trend(),
        }
    )


# ------------------------------------------------------------
# 订单操作（SRS 8.3）
# ------------------------------------------------------------
def _order_payload(order_id: int):
    from app.models import Order
    from app.extensions import db

    order = db.session.get(Order, order_id)
    if order is None:
        raise ValidationError("订单不存在")
    return order


@api_bp.route("/api/orders/<int:order_id>/confirm", methods=["POST"])
@login_required
def order_confirm(order_id: int):
    """确认订单。"""
    order = order_service.confirm(order_id, current_user.id)
    return ok({"id": order.id, "status": order.status})


@api_bp.route("/api/orders/<int:order_id>/complete", methods=["POST"])
@login_required
def order_complete(order_id: int):
    """发起或确认完成。"""
    order = order_service.complete(order_id, current_user.id)
    return ok({"id": order.id, "status": order.status})


@api_bp.route("/api/orders/<int:order_id>/cancel", methods=["POST"])
@login_required
def order_cancel(order_id: int):
    """取消订单，必须填原因。"""
    payload = request.get_json(silent=True) or request.form.to_dict()
    order = order_service.cancel(
        order_id, current_user.id, (payload.get("reason") or "").strip()
    )
    return ok({"id": order.id, "status": order.status})


@api_bp.route("/api/orders/<int:order_id>/appeal", methods=["POST"])
@login_required
def order_appeal(order_id: int):
    """发起申诉。"""
    payload = request.get_json(silent=True) or request.form.to_dict()
    order = order_service.appeal(
        order_id, current_user.id, (payload.get("reason") or "").strip()
    )
    return ok({"id": order.id, "status": order.status})


@api_bp.route("/api/orders/<int:order_id>/logs")
@login_required
def order_logs(order_id: int):
    """订单状态时间线。参与方才能看。"""
    order = _order_payload(order_id)
    order_service.require_participant(order, current_user.id)

    timeline = order_service.order_timeline(order)
    for row in timeline:
        if row["created_at"] is not None:
            row["created_at"] = row["created_at"].strftime("%Y-%m-%d %H:%M:%S")
    return ok(timeline)


# ------------------------------------------------------------
# 悬赏任务（SRS 8.3）
# ------------------------------------------------------------
@api_bp.route("/api/tasks/<int:task_id>/accept", methods=["POST"])
@login_required
def task_accept(task_id: int):
    """接单（FR-E04）。条件更新保证并发下只有一人成功。"""
    order = order_service.accept_task(task_id, current_user.id)
    return ok(_task_order_payload(order))


@api_bp.route("/api/tasks/<int:task_id>/submit", methods=["POST"])
@login_required
def task_submit(task_id: int):
    """提交完成（FR-E05）。接单者把订单推进到待确认完成。"""
    order = _task_order(task_id, ("active",))
    order_service.complete(order.id, current_user.id)
    return ok(_task_order_payload(order))


@api_bp.route("/api/tasks/<int:task_id>/confirm", methods=["POST"])
@login_required
def task_confirm(task_id: int):
    """确认完成（FR-E06）。发布者确认后任务完成。"""
    order = _task_order(task_id, ("confirming",))
    order_service.complete(order.id, current_user.id)
    return ok(_task_order_payload(order))


def _task_order_payload(order) -> dict:
    """任务相关接口的订单返回体。

    键名与 /api/orders、/api/orders/<id>/confirm 保持一致：
    前端拿 data.id 拼订单详情页地址，早先这里返回的是 order_id，
    前端拼出来就成了 /orders/undefined（404）。
    """
    return {"id": order.id, "order_no": order.order_no, "status": order.status}


def _task_order(task_id: int, statuses: tuple[str, ...]):
    """取这个任务当前那笔订单。"""
    from app.extensions import db
    from app.models import Order

    order = (
        db.session.query(Order)
        .filter(Order.biz_type == "task", Order.biz_id == task_id, Order.status.in_(statuses))
        .first()
    )
    if order is None:
        raise ValidationError("没有可操作的进行中任务订单")
    return order
