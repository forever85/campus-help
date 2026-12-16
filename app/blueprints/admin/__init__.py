"""管理后台蓝图。

FR-K01：管理员从独立入口 /admin/login 登录（见 app/blueprints/auth 的 admin 登录）。
所有后台路由都挂 staff_required，普通用户返回 403。
"""

from flask import Blueprint

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")

from app.blueprints.admin import routes  # noqa: E402,F401  (注册路由)


@admin_bp.context_processor
def inject_admin_nav():
    """后台左侧导航的待办数字。只在管理员已登录时查，避免不必要的查询。"""
    from flask_login import current_user

    if not current_user.is_authenticated or not current_user.is_admin:
        return {}
    from app.services import admin_stats_service, report_service

    return {
        "nav_pending": admin_stats_service.pending_breakdown(),
        "nav_pending_reports": report_service.pending_count(),
    }
