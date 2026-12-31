"""首页路由。真正的首页聚合在第 3 步（FR-I04）实现，这里先保留可运行的骨架。"""

from __future__ import annotations

from flask import render_template
from sqlalchemy import text

from app.blueprints.main import main_bp
from app.extensions import db


@main_bp.route("/")
def index():
    """首页聚合（FR-I04）：公告、分类入口、最新内容、平台数据。"""
    return render_template("main/index.html", **_home_context())


def _home_context() -> dict:
    """首页需要的数据。"""
    from app.extensions import db
    from app.models import Announcement
    from app.services import catalog_service, content_service
    from app.services.listing_view import covers_for

    announcements = (
        db.session.query(Announcement)
        .filter(Announcement.status == "published")
        .order_by(Announcement.is_top.desc(), Announcement.published_at.desc())
        .limit(3)
        .all()
    )

    latest_services = content_service.latest_services(6)
    latest_goods = content_service.latest_goods(6)
    latest_tasks = content_service.latest_tasks(6)

    return {
        "stats": _home_stats(),
        "announcements": announcements,
        "categories": {
            kind: catalog_service.category_options(kind)
            for kind in ("service", "goods", "task")
        },
        "latest_services": latest_services,
        "latest_goods": latest_goods,
        "latest_tasks": latest_tasks,
        "covers": covers_for(
            [("service", item.id) for item in latest_services]
            + [("goods", item.id) for item in latest_goods]
            + [("task", item.id) for item in latest_tasks]
        ),
    }


@main_bp.route("/terms")
def terms():
    """用户协议（FR-L01）。"""
    return render_template("main/terms.html")


@main_bp.route("/privacy")
def privacy():
    """隐私政策（FR-L01）。"""
    return render_template("main/privacy.html")


@main_bp.route("/prohibited")
def prohibited():
    """违禁品规则页（FR-L03）。"""
    return render_template("main/prohibited.html")


@main_bp.route("/help")
def help_page():
    """帮助中心（FR-L06）。"""
    return render_template("main/help.html")


@main_bp.route("/health")
def health():
    """健康检查：数据库连通性 + 关键表数量。给部署和测试用。"""
    try:
        tables = _count_tables()
        return {"code": 0, "message": "ok", "data": {"database": "up", "tables": tables}}
    except Exception as exc:  # pragma: no cover - 依赖真实故障
        return {"code": 50001, "message": str(exc), "data": {}}, 500


def _home_stats() -> dict:
    """读 v_home_stats 视图（schema.sql 已建）。数据库没初始化时返回空统计。"""
    try:
        row = db.session.execute(text("SELECT * FROM v_home_stats")).mappings().first()
        return dict(row) if row else {}
    except Exception:
        db.session.rollback()
        return {}


def _count_tables() -> int:
    row = db.session.execute(
        text(
            "SELECT COUNT(*) FROM sqlite_master "
            "WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
    ).scalar()
    return int(row or 0)


@main_bp.route("/announcements")
def announcements():
    """公告列表。"""
    from app.models import Announcement
    from app.utils.pagination import paginate, read_page_args

    from sqlalchemy import select

    page, page_size = read_page_args()
    core_stmt = select(Announcement).where(Announcement.status == "published").order_by(
        Announcement.is_top.desc(), Announcement.published_at.desc()
    )
    page_obj = paginate(core_stmt, page=page, page_size=page_size)
    return render_template("main/announcements.html", page=page_obj)


@main_bp.route("/announcements/<int:announcement_id>")
def announcement_detail(announcement_id: int):
    """公告详情。只读已发布公告。"""
    from app.models import Announcement

    row = db.session.get(Announcement, announcement_id)
    if row is None or row.status != "published":
        from app.utils.errors import NotFound

        raise NotFound("公告不存在或已下线")
    return render_template("main/announcement_detail.html", item=row)
