"""跨模块的只读接口与统一下单接口。SRS 8.3。"""

from __future__ import annotations

from datetime import datetime

from flask import request
from flask_login import current_user

from app.blueprints.api import api_bp
from app.services import catalog_service, order_service
from app.utils.errors import ValidationError
from app.utils.permissions import login_required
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
