"""三类业务共用的列表页与详情页渲染。

技能服务、二手商品、悬赏任务的列表页结构完全一样（筛选条 + 卡片 + 分页），
详情页也一样（图片、标题、价格、描述、发布者、安全提示），
只有字段名与主操作按钮不同，所以抽到这里共用一套模板。
"""

from __future__ import annotations

from flask import render_template, request

from app.extensions import db
from app.models import Goods, Service, Task
from app.services import catalog_service, content_service
from app.services.content_service import ContentFilters
from app.utils.pagination import read_page_args

LISTERS = {
    "service": content_service.list_services,
    "goods": content_service.list_goods,
    "task": content_service.list_tasks,
}

# 每类业务的分类筛选项
BIZ_CATEGORY = {"service": "service", "goods": "goods", "task": "task"}


def render_list(kind: str):
    """列表页。"""
    filters = ContentFilters.from_query(request.args, kind)
    page, page_size = read_page_args()
    page_obj = LISTERS[kind](filters, page, page_size)

    return render_template(
        "content/list.html",
        kind=kind,
        filters=filters,
        page=page_obj,
        categories=catalog_service.category_options(BIZ_CATEGORY[kind]),
        campuses=catalog_service.campus_options(),
        sort_choices=content_service.sort_choices(kind),
    )


def render_detail(kind: str, content_id: int):
    """详情页。content_id 不存在或不可见时给 404。"""
    from app.utils.errors import NotFound

    model = {"service": Service, "goods": Goods, "task": Task}[kind]

    item = db.session.get(model, content_id)
    if item is None or not item.is_visible:
        raise NotFound("内容不存在或已被删除")

    # 浏览量 +1
    item.view_count = (item.view_count or 0) + 1
    db.session.commit()

    owner = item.user if kind != "task" else item.publisher
    owner_profile = _owner_profile(owner)

    return render_template(
        "content/detail.html",
        kind=kind,
        item=item,
        owner=owner,
        owner_profile=owner_profile,
        categories=catalog_service.category_options(BIZ_CATEGORY[kind]),
    )


def _owner_profile(owner) -> dict | None:
    """发布者的公开资料：完成订单数与平均评分。

    v_user_public 视图里已经有完成订单数；平均评分从 reviews 表算。
    """
    if owner is None:
        return None

    from sqlalchemy import text

    from app.models import Review

    row = db.session.execute(
        text("SELECT completed_order_count FROM v_user_public WHERE id = :uid"),
        {"uid": owner.id},
    ).mappings().first()
    completed = int(row["completed_order_count"]) if row else 0

    ratings = db.session.execute(
        db.select(Review.rating).filter(
            Review.reviewee_id == owner.id, Review.status == "visible"
        )
    ).scalars().all()

    return {
        "completed_order_count": completed,
        "avg_rating": round(sum(ratings) / len(ratings), 1) if ratings else None,
        "review_count": len(ratings),
    }
