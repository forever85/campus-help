"""全局搜索（FR-I01—FR-I03）。

    GET /search       搜索结果页，公开
    GET /api/search   同一套查询的 JSON 版本，公开
"""

from __future__ import annotations

from flask import render_template, request

from app.blueprints.search import search_bp
from app.services import catalog_service, content_service
from app.services.content_service import ContentFilters
from app.utils.pagination import read_page_args
from app.utils.response import ok

BIZ_TYPES = ("service", "goods", "task")


def _read_filters() -> tuple[str, ContentFilters]:
    keyword = (request.args.get("q") or "").strip()
    biz_type = (request.args.get("type") or "").strip()
    if biz_type not in BIZ_TYPES:
        biz_type = ""
    return biz_type, ContentFilters.from_query(request.args, biz_type)


@search_bp.route("/search")
def search():
    """搜索结果页。空关键词给提示，不报错。"""
    biz_type, filters = _read_filters()
    page, page_size = read_page_args()

    results = None
    if filters.keyword:
        results = content_service.search_all(filters.keyword, filters, biz_type, page, page_size)

    # 卡片封面图（9.2 卡片字段）：一次查完，别一条一条查
    from app.services.listing_view import covers_for

    cover_items = []
    for result_key, kind in (("services", "service"), ("goods", "goods"), ("tasks", "task")):
        group = (results or {}).get(result_key)
        if group is not None:
            cover_items += [(kind, item.id) for item in group.items]

    return render_template(
        "search/search.html",
        biz_type=biz_type,
        filters=filters,
        results=results,
        page=page,
        page_size=page_size,
        categories=catalog_service.category_options("service"),
        campuses=catalog_service.campus_options(),
        sort_labels=content_service.SORT_OPTIONS,
        covers=covers_for(cover_items),
    )


@search_bp.route("/api/search")
def api_search():
    """搜索接口。"""
    biz_type, filters = _read_filters()
    page, page_size = read_page_args()

    if not filters.keyword:
        return ok({"results": {}, "total": 0})

    results = content_service.search_all(filters.keyword, filters, biz_type, page, page_size)
    return ok(
        {
            "keyword": filters.keyword,
            "results": {
                kind: _serialize_page(page_obj) for kind, page_obj in results.items()
            },
            "total": sum(page_obj.total for page_obj in results.values()),
        }
    )


def _serialize_page(page_obj) -> dict:
    """把分页结果转成 JSON 友好的结构。"""
    items = []
    for item in page_obj.items:
        data = {
            "id": item.id,
            "title": item.title,
            "description": item.description,
        }
        if hasattr(item, "price_cents"):
            data["price_cents"] = item.price_cents
        if hasattr(item, "reward_cents"):
            data["reward_cents"] = item.reward_cents
        if hasattr(item, "location"):
            data["location"] = item.location
        items.append(data)
    return {
        "items": items,
        "page": page_obj.page,
        "page_size": page_obj.page_size,
        "total": page_obj.total,
        "pages": page_obj.pages,
    }
