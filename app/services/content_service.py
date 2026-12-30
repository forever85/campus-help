"""内容列表、筛选、排序与搜索。

覆盖 FR-I01（全局搜索）、FR-I02（筛选与排序）、FR-I03（分页），
以及三类业务各自的列表需求（FR-C04 / FR-D03 / FR-E02）。

几条硬规矩：
  * 筛选条件全部来自 URL 查询参数，前端只负责拼 URL，条件天然保留；
  * 校区按 campus_id 精确匹配，不做文本模糊匹配（FR-I02）；
  * 搜索关键词里的 % 和 _ 要转义，否则用户搜 "100%" 会变成通配符；
  * 一律用数据库分页，不允许全量加载后切片（FR-I03）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from sqlalchemy import Select, case, or_

from app.extensions import db
from app.models import Goods, Service, Task, User
from app.utils.pagination import Page, paginate

# 排序选项：值 -> 展示文案。列表页的下拉框直接用它。
SORT_OPTIONS: dict[str, str] = {
    "latest": "最新发布",
    "price_asc": "价格从低到高",
    "price_desc": "价格从高到低",
    "credit": "发布者信用分",
    "views": "浏览量",
    "deadline": "截止时间",
}

SORT_OPTIONS_BY_BIZ: dict[str, list[str]] = {
    "service": ["latest", "price_asc", "price_desc", "credit", "views"],
    "goods": ["latest", "price_asc", "price_desc", "views"],
    "task": ["latest", "reward_asc", "reward_desc", "deadline"],
    "search": ["latest", "price_asc", "price_desc", "views"],
}

# 任务用“报酬”而不是“价格”，单列一套文案
TASK_SORT_LABELS: dict[str, str] = {
    "latest": "最新发布",
    "reward_asc": "报酬从低到高",
    "reward_desc": "报酬从高到低",
    "deadline": "最快截止",
}


def sort_choices(biz_type: str) -> list[tuple[str, str]]:
    """给列表页排序下拉框用：(值, 文案)。"""
    if biz_type == "task":
        keys = ["latest", "reward_asc", "reward_desc", "deadline"]
        return [(key, TASK_SORT_LABELS[key]) for key in keys]
    keys = SORT_OPTIONS_BY_BIZ.get(biz_type, ["latest"])
    return [(key, SORT_OPTIONS[key]) for key in keys]


@dataclass
class ContentFilters:
    """列表与搜索共用的筛选条件。

    所有字段都来自 URL 查询参数，None 表示“不限”。
    """

    keyword: Optional[str] = None
    category_id: Optional[int] = None
    campus_id: Optional[int] = None
    min_price: Optional[int] = None      # 单位：分
    max_price: Optional[int] = None      # 单位：分
    sort: str = "latest"
    price_type: Optional[str] = None
    service_mode: Optional[str] = None
    trade_type: Optional[str] = None
    condition: Optional[str] = None
    reward_type: Optional[str] = None
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_query(cls, args, biz_type: str = "") -> "ContentFilters":
        """从请求查询参数构造。非法值一律忽略，不报错。"""
        from app.utils.money import yuan_to_cents
        from app.utils.errors import ValidationError

        def to_int(name: str) -> Optional[int]:
            raw = args.get(name)
            if raw in (None, "", "all"):
                return None
            try:
                return int(raw)
            except (TypeError, ValueError):
                return None

        def to_price(name: str) -> Optional[int]:
            raw = args.get(name)
            if raw in (None, "", "all"):
                return None
            try:
                return yuan_to_cents(raw)
            except ValidationError:
                return None

        keyword = (args.get("q") or "").strip() or None

        return cls(
            keyword=keyword,
            category_id=to_int("category_id"),
            campus_id=to_int("campus_id"),
            min_price=to_price("min_price"),
            max_price=to_price("max_price"),
            sort=(args.get("sort") or "latest").strip(),
            price_type=(args.get("price_type") or "").strip() or None,
            service_mode=(args.get("service_mode") or "").strip() or None,
            trade_type=(args.get("trade_type") or "").strip() or None,
            condition=(args.get("condition") or "").strip() or None,
            reward_type=(args.get("reward_type") or "").strip() or None,
        )

    def to_query_args(self, **overrides) -> dict:
        """转回 URL 查询参数，用于分页组件保留筛选条件。"""
        data = {
            "q": self.keyword,
            "category_id": self.category_id,
            "campus_id": self.campus_id,
            "min_price": self.min_price,
            "max_price": self.max_price,
            "sort": self.sort,
            "price_type": self.price_type,
            "service_mode": self.service_mode,
            "trade_type": self.trade_type,
            "condition": self.condition,
            "reward_type": self.reward_type,
        }
        data.update(overrides)
        return {key: value for key, value in data.items() if value not in (None, "")}

    def active_count(self) -> int:
        """当前生效了几个筛选条件。

        窄屏上筛选条是折进「筛选」按钮里的，折叠起来之后看不见选了哪几项，
        按钮上得标个数字（"筛选（2）"），不然用户不知道筛选还在生效。
        排序不算筛选条件——它一直有默认值。
        """
        fields = (
            self.keyword,
            self.category_id,
            self.campus_id,
            self.min_price,
            self.max_price,
            self.price_type,
            self.service_mode,
            self.trade_type,
            self.condition,
            self.reward_type,
        )
        return sum(1 for value in fields if value not in (None, ""))


# ------------------------------------------------------------
# 关键词
# ------------------------------------------------------------
def escape_like(keyword: str) -> str:
    """转义 LIKE 里的通配符。

    不转义的话，用户搜 "100%" 会变成匹配任意字符，"a_b" 会匹配任意字符，
    结果就是搜出来的内容跟关键词完全无关（FR-I01）。
    """
    return keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _keyword_condition(model, keyword: str, fields: tuple[str, ...]):
    """标题 + 描述的关键词匹配。"""
    pattern = f"%{escape_like(keyword)}%"
    conditions = [
        getattr(model, field).like(pattern, escape="\\") for field in fields
    ]
    return or_(*conditions)


# ------------------------------------------------------------
# 各业务的可见条件
# ------------------------------------------------------------
def _visible_service(stmt: Select) -> Select:
    return stmt.where(Service.status == "online", Service.deleted_at.is_(None))


def _visible_goods(stmt: Select) -> Select:
    return stmt.where(Goods.status == "on_sale", Goods.deleted_at.is_(None))


def _visible_task(stmt: Select) -> Select:
    return stmt.where(Task.status == "open", Task.deleted_at.is_(None))


# ------------------------------------------------------------
# 排序
# ------------------------------------------------------------
def _sorted_service(stmt: Select, sort: str) -> Select:
    if sort == "price_asc":
        # 面议没有价格（price_cents 记 0），跟"免费"一样会顶在最前面。
        # 面议排在最后，"免费"（真的是 0 元）留在最前。
        return stmt.order_by(
            case((Service.price_type == "negotiable", 1), else_=0),
            Service.price_cents.asc(),
            Service.id.desc(),
        )
    if sort == "price_desc":
        return stmt.order_by(Service.price_cents.desc(), Service.id.desc())
    if sort == "credit":
        return stmt.join(User, Service.user_id == User.id).order_by(
            User.credit_score.desc(), Service.id.desc()
        )
    if sort == "views":
        return stmt.order_by(Service.view_count.desc(), Service.id.desc())
    return stmt.order_by(Service.created_at.desc(), Service.id.desc())


def _sorted_goods(stmt: Select, sort: str) -> Select:
    if sort == "price_asc":
        return stmt.order_by(Goods.price_cents.asc(), Goods.id.desc())
    if sort == "price_desc":
        return stmt.order_by(Goods.price_cents.desc(), Goods.id.desc())
    if sort == "views":
        return stmt.order_by(Goods.view_count.desc(), Goods.id.desc())
    return stmt.order_by(Goods.created_at.desc(), Goods.id.desc())


def _sorted_task(stmt: Select, sort: str) -> Select:
    if sort in ("reward_asc", "price_asc"):
        return stmt.order_by(Task.reward_cents.asc(), Task.id.desc())
    if sort in ("reward_desc", "price_desc"):
        return stmt.order_by(Task.reward_cents.desc(), Task.id.desc())
    if sort == "deadline":
        return stmt.order_by(Task.deadline.asc(), Task.id.desc())
    return stmt.order_by(Task.created_at.desc(), Task.id.desc())


# ------------------------------------------------------------
# 筛选
# ------------------------------------------------------------
def _apply_common(
    stmt: Select, model, filters: ContentFilters, price_column: str
) -> Select:
    if filters.category_id:
        stmt = stmt.where(model.category_id == filters.category_id)
    if filters.campus_id:
        stmt = stmt.where(model.campus_id == filters.campus_id)
    if filters.min_price is not None:
        stmt = stmt.where(getattr(model, price_column) >= filters.min_price)
    if filters.max_price is not None:
        stmt = stmt.where(getattr(model, price_column) <= filters.max_price)
    return stmt


def _apply_service_filters(stmt: Select, filters: ContentFilters) -> Select:
    stmt = _apply_common(stmt, Service, filters, "price_cents")
    if filters.price_type:
        stmt = stmt.where(Service.price_type == filters.price_type)
    if filters.service_mode:
        stmt = stmt.where(Service.service_mode == filters.service_mode)
    return stmt


def _apply_goods_filters(stmt: Select, filters: ContentFilters) -> Select:
    stmt = _apply_common(stmt, Goods, filters, "price_cents")
    if filters.trade_type:
        stmt = stmt.where(Goods.trade_type == filters.trade_type)
    if filters.condition:
        stmt = stmt.where(Goods.condition == filters.condition)
    return stmt


def _apply_task_filters(stmt: Select, filters: ContentFilters) -> Select:
    stmt = _apply_common(stmt, Task, filters, "reward_cents")
    if filters.reward_type:
        stmt = stmt.where(Task.reward_type == filters.reward_type)
    return stmt


# ------------------------------------------------------------
# 列表
# ------------------------------------------------------------
def list_services(filters: ContentFilters, page: int = 1, page_size: int = 12) -> Page:
    stmt = _visible_service(db.select(Service))
    stmt = _apply_service_filters(stmt, filters)
    if filters.keyword:
        stmt = stmt.where(
            _keyword_condition(Service, filters.keyword, ("title", "description"))
        )
    stmt = _sorted_service(stmt, filters.sort)
    return paginate(stmt, page=page, page_size=page_size)


def list_goods(filters: ContentFilters, page: int = 1, page_size: int = 12) -> Page:
    stmt = _visible_goods(db.select(Goods))
    stmt = _apply_goods_filters(stmt, filters)
    if filters.keyword:
        stmt = stmt.where(
            _keyword_condition(Goods, filters.keyword, ("title", "description"))
        )
    stmt = _sorted_goods(stmt, filters.sort)
    return paginate(stmt, page=page, page_size=page_size)


def list_tasks(filters: ContentFilters, page: int = 1, page_size: int = 12) -> Page:
    stmt = _visible_task(db.select(Task))
    stmt = _apply_task_filters(stmt, filters)
    if filters.keyword:
        stmt = stmt.where(
            _keyword_condition(Task, filters.keyword, ("title", "description"))
        )
    stmt = _sorted_task(stmt, filters.sort)
    return paginate(stmt, page=page, page_size=page_size)


def latest_services(limit: int = 6) -> list[Service]:
    stmt = _visible_service(db.select(Service)).order_by(Service.created_at.desc())
    return list(db.session.execute(stmt.limit(limit)).scalars().all())


def latest_goods(limit: int = 6) -> list[Goods]:
    stmt = _visible_goods(db.select(Goods)).order_by(Goods.created_at.desc())
    return list(db.session.execute(stmt.limit(limit)).scalars().all())


def latest_tasks(limit: int = 6) -> list[Task]:
    stmt = _visible_task(db.select(Task)).order_by(Task.created_at.desc())
    return list(db.session.execute(stmt.limit(limit)).scalars().all())


# ------------------------------------------------------------
# 搜索（FR-I01）
# ------------------------------------------------------------
def search_all(
    keyword: str,
    filters: ContentFilters,
    biz_type: str = "",
    page: int = 1,
    page_size: int = 12,
) -> dict:
    """按类型分组搜索。

    返回 {"services": Page, "goods": Page, "tasks": Page}，
    biz_type 不为空时只返回对应的一类。
    """
    filters.keyword = keyword
    result: dict[str, Any] = {}
    if biz_type in ("", "service"):
        result["services"] = list_services(filters, page, page_size)
    if biz_type in ("", "goods"):
        result["goods"] = list_goods(filters, page, page_size)
    if biz_type in ("", "task"):
        result["tasks"] = list_tasks(filters, page, page_size)
    return result
