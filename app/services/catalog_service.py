"""分类与校区（FR-C04 / FR-D03 / FR-E02 的筛选依据）。

分类表三类业务共用一张表，用 biz_type 区分；校区是固定枚举（需求 Q11）。
"""

from __future__ import annotations

from app.extensions import db
from app.models import Campus, Category


def get_categories(biz_type: str | None = None, enabled_only: bool = True) -> list[Category]:
    """取分类列表，按 sort_order 排。"""
    query = db.session.query(Category)
    if biz_type:
        query = query.filter(Category.biz_type == biz_type)
    if enabled_only:
        query = query.filter(Category.is_enabled == 1)
    return query.order_by(Category.sort_order.asc(), Category.id.asc()).all()


def get_campuses(enabled_only: bool = True) -> list[Campus]:
    """取校区列表。停用的校区不再作为筛选项。"""
    query = db.session.query(Campus)
    if enabled_only:
        query = query.filter(Campus.is_enabled == 1)
    return query.order_by(Campus.sort_order.asc(), Campus.id.asc()).all()


def category_options(biz_type: str) -> list[dict]:
    """给下拉框用的分类数据。"""
    return [
        {"id": row.id, "name": row.name, "icon": row.icon}
        for row in get_categories(biz_type)
    ]


def campus_options() -> list[dict]:
    """给下拉框用的校区数据。"""
    return [{"id": row.id, "name": row.name} for row in get_campuses()]
