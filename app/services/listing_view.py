"""三类业务共用的列表页与详情页渲染。

技能服务、二手商品、悬赏任务的列表页结构完全一样（筛选条 + 卡片 + 分页），
详情页也一样（图片、标题、价格、描述、发布者、安全提示），
只有字段名与主操作按钮不同，所以抽到这里共用一套模板。
"""

from __future__ import annotations

from flask import render_template, request

from app.extensions import db
from app.models import Goods, Service, Task
from app.services import catalog_service, content_service, upload_service
from app.services.content_service import ContentFilters
from app.utils.pagination import Page, read_page_args

LISTERS = {
    "service": content_service.list_services,
    "goods": content_service.list_goods,
    "task": content_service.list_tasks,
}

# 每类业务的分类筛选项
BIZ_CATEGORY = {"service": "service", "goods": "goods", "task": "task"}


def covers_for(items: list[tuple[str, int]]) -> dict[tuple[str, int], object]:
    """一批 (业务类型, 内容 id) 的封面图，一次查完，避免 N+1。

    返回 {(业务类型, 内容 id): 图片行}。
    """
    covers: dict[tuple[str, int], object] = {}
    by_type: dict[str, list[int]] = {}
    for kind, item_id in items:
        by_type.setdefault(kind, []).append(item_id)
    for kind, ids in by_type.items():
        for item_id, row in upload_service.covers_for(kind, ids).items():
            covers[(kind, item_id)] = row
    return covers


def render_list(kind: str):
    """列表页。"""
    filters = ContentFilters.from_query(request.args, kind)
    page, page_size = read_page_args()

    # 价格（或报酬）下限大于上限：这不是"没有结果"，是筛选条件写反了。
    # 不拦一下的话用户只会看到一个空列表，得自己猜是条件的问题。
    price_range_invalid = (
        filters.min_price is not None
        and filters.max_price is not None
        and filters.min_price > filters.max_price
    )
    if price_range_invalid:
        page_obj = Page(items=[], page=1, page_size=page_size, total=0)
    else:
        page_obj = LISTERS[kind](filters, page, page_size)

    return render_template(
        "content/list.html",
        kind=kind,
        filters=filters,
        page=page_obj,
        price_range_invalid=price_range_invalid,
        categories=catalog_service.category_options(BIZ_CATEGORY[kind]),
        campuses=catalog_service.campus_options(),
        sort_choices=content_service.sort_choices(kind),
        active_filter_count=filters.active_count(),
        covers=covers_for([(kind, item.id) for item in page_obj.items]),
    )


def render_detail(kind: str, content_id: int):
    """详情页。

    404 的判定口径：
      * 不存在、或已软删除 -> 404；
      * 待审核/已驳回 -> 只有发布者和管理员能看，其他人 404（BR-03 先审后发）；
      * 已下架 -> 发布者和管理员能看，其他人 404（BR-14 前台不可见）；
      * 其余状态（在架、已接单、已完成、已过期、已取消等）一律放行，
        页面自己按状态提示。任务尤其需要——订单页要能点回关联任务。
    """
    from flask import abort
    from flask_login import current_user

    from app.models import Goods, Service, Task
    from app.utils.errors import NotFound

    model = {"service": Service, "goods": Goods, "task": Task}[kind]

    item = db.session.get(model, content_id)
    if item is None or item.deleted_at is not None:
        raise NotFound("内容不存在或已被删除")

    owner_id = getattr(item, "user_id", None) or getattr(item, "publisher_id", None)
    viewer = current_user if current_user.is_authenticated else None
    is_owner = viewer is not None and owner_id == viewer.id
    is_staff = viewer is not None and getattr(viewer, "is_admin", False)

    # 只有发布者与管理员可见的状态
    private_statuses = {"pending", "rejected", "offline"}
    if item.status in private_statuses and not (is_owner or is_staff):
        raise NotFound("内容不存在或已被删除")

    # 浏览量 +1（只对前台可见的计数，避免发布者反复刷新自己的草稿刷数）
    if item.status not in private_statuses:
        item.view_count = (item.view_count or 0) + 1
        db.session.commit()

    owner = item.user if kind != "task" else item.publisher
    owner_profile = _owner_profile(owner)

    # FR-C05 / FR-D04：详情页要展示图片（之前只有后台审核队列看得到）
    images = upload_service.images_for(kind, item.id)

    return render_template(
        "content/detail.html",
        kind=kind,
        item=item,
        owner=owner,
        owner_profile=owner_profile,
        categories=catalog_service.category_options(BIZ_CATEGORY[kind]),
        is_owner=is_owner,
        images=images,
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
