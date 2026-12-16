"""后台看板数据（FR-K02）。

口径：
  * 今日新增：按本地时区当天 00:00 起算；
  * 待审核：services/goods/tasks 里 status='pending' 的数量；
  * 待处理举报：reports 里 status='pending' 的数量；
  * 进行中订单：orders 里 status in (pending, active, confirming)；
  * 7 日趋势：按 created_at 的日期部分分组，缺的日期补 0。
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func

from app.extensions import db
from app.models import (
    Category,
    Goods,
    Order,
    Report,
    Review,
    Service,
    Task,
    User,
)
from app.models.base import now

TREND_DAYS = 7


def _count(model, *conditions) -> int:
    query = db.session.query(func.count()).select_from(model)
    for condition in conditions:
        query = query.filter(condition)
    return query.scalar() or 0


def today_start():
    return now().replace(hour=0, minute=0, second=0, microsecond=0)


def overview() -> dict:
    """看板顶部的核心数字。"""
    since_today = today_start().strftime("%Y-%m-%d %H:%M:%S")

    pending_total = (
        _count(Service, Service.status == "pending")
        + _count(Goods, Goods.status == "pending")
        + _count(Task, Task.status == "pending")
    )

    avg_rating = db.session.query(func.avg(Review.rating)).filter(
        Review.status == "visible"
    ).scalar()

    return {
        "user_count": _count(User),
        "new_users_today": _count(User, User.created_at >= since_today),
        "pending_total": pending_total,
        "pending_reports": _count(Report, Report.status == "pending"),
        "active_orders": _count(
            Order, Order.status.in_(("pending", "active", "confirming"))
        ),
        "completed_orders": _count(Order, Order.status == "completed"),
        "report_total": _count(Report),
        "avg_rating": round(float(avg_rating), 2) if avg_rating else None,
    }


def pending_breakdown() -> dict:
    """待审核按业务类型分。"""
    return {
        "service": _count(Service, Service.status == "pending"),
        "goods": _count(Goods, Goods.status == "pending"),
        "task": _count(Task, Task.status == "pending"),
    }


def _trend(model, column, days: int = TREND_DAYS) -> list[dict]:
    """最近 N 天的每日新增。"""
    start = (now().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days - 1))
    day_expr = func.substr(column, 1, 10)
    rows = db.session.execute(
        db.select(day_expr.label("day"), func.count().label("count"))
        .select_from(model)
        .where(column >= start.strftime("%Y-%m-%d %H:%M:%S"))
        .group_by(day_expr)
    ).all()
    found = {row.day: row.count for row in rows}

    series = []
    for offset in range(days):
        day = (start + timedelta(days=offset)).strftime("%Y-%m-%d")
        series.append({"date": day, "label": day[5:], "count": int(found.get(day, 0))})
    return series


def user_trend(days: int = TREND_DAYS) -> list[dict]:
    return _trend(User, User.created_at, days)


def order_trend(days: int = TREND_DAYS) -> list[dict]:
    return _trend(Order, Order.created_at, days)


def category_distribution() -> list[dict]:
    """分类分布：三类业务各自按分类统计在架内容数。"""
    result = []
    for biz_type, model, status in (
        ("service", Service, "online"),
        ("goods", Goods, "on_sale"),
        ("task", Task, "open"),
    ):
        rows = db.session.execute(
            db.select(Category.name, func.count(model.id).label("count"))
            .select_from(model)
            .join(Category, model.category_id == Category.id)
            .where(model.status == status, model.deleted_at.is_(None))
            .group_by(Category.id)
            .order_by(func.count(model.id).desc())
        ).all()
        total = sum(int(row.count) for row in rows) or 1
        result.append(
            {
                "biz_type": biz_type,
                "rows": [
                    {
                        "name": row.name,
                        "count": int(row.count),
                        "percent": round(int(row.count) * 100 / total),
                    }
                    for row in rows
                ],
            }
        )
    return result
