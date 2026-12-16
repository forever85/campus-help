"""跨模块的只读接口。SRS 8.3。"""

from __future__ import annotations

from flask import request
from flask_login import current_user

from app.blueprints.api import api_bp
from app.services import catalog_service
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
