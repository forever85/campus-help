"""分页。SRS 8.1：参数统一为 page / page_size，默认每页 12，最大 50。"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Sequence

from sqlalchemy import Select

from flask import request

from app.extensions import db


@dataclass
class Page:
    """分页结果。"""

    items: list[Any]
    page: int
    page_size: int
    total: int

    @property
    def pages(self) -> int:
        if self.page_size <= 0:
            return 0
        return math.ceil(self.total / self.page_size)

    @property
    def has_prev(self) -> bool:
        return self.page > 1

    @property
    def has_next(self) -> bool:
        return self.page < self.pages

    @property
    def prev_num(self) -> int:
        return max(self.page - 1, 1)

    @property
    def next_num(self) -> int:
        return min(self.page + 1, self.pages)

    def to_dict(self) -> dict:
        return {
            "items": self.items,
            "page": self.page,
            "page_size": self.page_size,
            "total": self.total,
            "pages": self.pages,
            "has_prev": self.has_prev,
            "has_next": self.has_next,
        }


def read_page_args(default_size: int = 12, max_size: int = 50) -> tuple[int, int]:
    """从请求参数里读 page / page_size，做边界收敛。"""
    try:
        page = int(request.args.get("page", 1))
    except (TypeError, ValueError):
        page = 1
    try:
        page_size = int(request.args.get("page_size", default_size))
    except (TypeError, ValueError):
        page_size = default_size

    page = max(page, 1)
    page_size = max(1, min(page_size, max_size))
    return page, page_size


def paginate(
    stmt: Select,
    default_size: int = 12,
    max_size: int = 50,
    page: int | None = None,
    page_size: int | None = None,
) -> Page:
    """对查询做分页。"""
    if page is None or page_size is None:
        page, page_size = read_page_args(default_size, max_size)

    total = db.session.scalar(
        Select(db.func.count()).select_from(stmt.order_by(None).subquery())
    ) or 0

    # 页码越界收敛：page=99 而总共只有 2 页时，落回最后一页。
    # 不收敛的话列表是空的，但页脚还写着"共 8 条"，看着像数据没了。
    page = clamp_page(page, total, page_size)

    result = db.session.execute(stmt.limit(page_size).offset((page - 1) * page_size))
    items = list(result.scalars().all())
    return Page(items=items, page=page, page_size=page_size, total=total)


def clamp_page(page: int, total: int, page_size: int) -> int:
    """把页码夹到有效范围内（1 .. 总页数）。"""
    if page_size <= 0:
        return 1
    pages = math.ceil(total / page_size)
    if pages <= 0:
        return 1
    return max(1, min(page, pages))


def slice_for(items: Sequence[Any], page: int, page_size: int) -> Page:
    """内存列表分页（配置项少、数据量小的场景用）。"""
    total = len(items)
    page = clamp_page(page, total, page_size)
    start = (page - 1) * page_size
    return Page(
        items=list(items[start : start + page_size]),
        page=page,
        page_size=page_size,
        total=total,
    )
