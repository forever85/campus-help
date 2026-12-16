"""首页路由。真正的首页聚合在第 3 步（FR-I04）实现，这里先保留可运行的骨架。"""

from __future__ import annotations

from flask import render_template
from sqlalchemy import text

from app.blueprints.main import main_bp
from app.extensions import db


@main_bp.route("/")
def index():
    """首页。第 3 步替换为三栏聚合（SRS 8.2）。"""
    return render_template("main/index.html", stats=_home_stats())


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
