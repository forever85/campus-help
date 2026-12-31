"""发布门槛与内容生命周期（BR-02 / BR-03 / BR-04 / BR-14）。

三类业务（服务、商品、任务）的发布规则一致，所以抽到这里共用：

  * 账号状态正常（BR-01）：禁言与封禁不能发布；
  * 信用分门槛（BR-02）：低于 min_credit 不能发布与接单；
  * 每日发布上限（BR-02）：三类合计不超过 max_daily_posts 条；
  * 先审后发（BR-03）：新内容默认待审核，管理员可在系统设置里关闭审核；
  * 敏感词（FR-D10 / FR-I07）：block 级拦截，review 级强制转人工审核；
  * 软删除（BR-14）：删除只打标记，前台不可见，后台可查。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy import func

from app.extensions import db
from app.models import Goods, Service, Task, User
from app.models.base import now
from app.services import sensitive_service
from app.utils.errors import PermissionDenied, RateLimited
from app.utils.settings import get_bool_setting, get_int_setting

# 三类内容的模型与其“发布者”字段
CONTENT_MODELS = {
    "service": (Service, "user_id"),
    "goods": (Goods, "user_id"),
    "task": (Task, "publisher_id"),
}


# ------------------------------------------------------------
# 发布门槛
# ------------------------------------------------------------
def assert_can_publish(user: User) -> None:
    """能不能发布内容。BR-01 + BR-02。"""
    if user.status == "muted":
        raise PermissionDenied("账号处于禁言状态，暂时不能发布内容")
    if user.status in ("banned", "inactive"):
        raise PermissionDenied("账号状态异常，暂时不能发布内容")

    min_credit = get_int_setting("min_credit", 60)
    if user.credit_score < min_credit:
        raise PermissionDenied(f"信用分低于 {min_credit}，暂时不能发布内容")

    limit = get_int_setting("max_daily_posts", 10)
    if daily_post_count(user.id) >= limit:
        raise RateLimited(f"今天已经发布 {limit} 条内容了，明天再来吧")


def daily_post_count(user_id: int) -> int:
    """今天（本地时区）三类内容合计发布了几条。"""
    since = now().replace(hour=0, minute=0, second=0, microsecond=0)
    total = 0
    for model, owner_field in CONTENT_MODELS.values():
        total += (
            db.session.query(func.count())
            .select_from(model)
            .filter(
                getattr(model, owner_field) == user_id,
                model.created_at >= since,
            )
            .scalar()
            or 0
        )
    return total


# ------------------------------------------------------------
# 审核（BR-03）
# ------------------------------------------------------------
# 各业务“审核通过”之后的状态
ONLINE_STATUS = {"service": "online", "goods": "on_sale", "task": "open"}


def initial_status(biz_type: str, has_review_hit: bool = False) -> str:
    """新内容的初始状态。

    正常情况按系统设置决定要不要先审后发；
    命中 review 级敏感词时，无论设置如何都要转人工审核。
    """
    if has_review_hit:
        return "pending"
    if get_bool_setting("audit_enabled", True):
        return "pending"
    return ONLINE_STATUS.get(biz_type, "pending")


def classify_content(title: str, description: str, tags: str = "") -> bool:
    """敏感词检测。返回是否需要转人工审核；命中 block 级直接抛异常。"""
    text = " ".join(part for part in (title, description, tags) if part)
    needs_review, _hits = sensitive_service.classify(text)
    return needs_review


# ------------------------------------------------------------
# 归属与删除（BR-04 / BR-14）
# ------------------------------------------------------------
def assert_owner(obj: Any, user_id: int) -> None:
    """只有发布者可操作自己的内容。"""
    owner_id = getattr(obj, "user_id", None)
    if owner_id is None:
        owner_id = getattr(obj, "publisher_id", None)
    if owner_id != user_id:
        raise PermissionDenied("只能操作自己发布的内容")


def has_active_orders(biz_type: str, biz_id: int) -> bool:
    """这条内容是否还有进行中的订单（有就不能删，BR-04）。"""
    from app.models import Order

    return (
        db.session.query(func.count())
        .select_from(Order)
        .filter(
            Order.biz_type == biz_type,
            Order.biz_id == biz_id,
            Order.status.in_(("pending", "active", "confirming")),
        )
        .scalar()
        or 0
    ) > 0


def assert_can_delete(biz_type: str, biz_id: int) -> None:
    """BR-04：已产生进行中订单的内容不可删除。"""
    if has_active_orders(biz_type, biz_id):
        raise PermissionDenied("这条内容还有进行中的订单，不能删除")


def soft_delete(obj: Any) -> Any:
    """BR-14：软删除。"""
    obj.deleted_at = now()
    obj.status = "deleted"
    return obj


# ------------------------------------------------------------
# 图片绑定
# ------------------------------------------------------------
def bind_images(biz_type: str, biz_id: int, user_id: int, image_ids: list[int]) -> None:
    """把待绑定图片挂到内容上。"""
    from app.services.upload_service import bind_images as _bind

    _bind(biz_type, biz_id, user_id, image_ids)


def sync_images(biz_type: str, biz_id: int, user_id: int, image_ids: list[int]) -> None:
    """编辑内容时，把图片同步成 image_ids 里的那些。

    之前编辑页把 image_ids 清空了，bind_images 收到空列表什么也不做——
    用户看到的是"图片区空空的"，之前传的那几张既看不见也管不着。
    """
    from app.services.upload_service import sync_images as _sync

    _sync(biz_type, biz_id, user_id, image_ids)
