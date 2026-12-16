"""信用分调整（BR-09）。

0—150 分，初始 100；每次变动都要写 credit_logs 明细，
balance_after 记录变动后的值，方便个人中心逐条展示（FR-B08）。
"""

from __future__ import annotations

from typing import Optional

from app.extensions import db
from app.models import CreditLog, User
from app.utils.errors import ValidationError

MIN_CREDIT = 0
MAX_CREDIT = 150

VALID_REASONS = ("order", "review", "report", "task_abandon", "admin", "other")


def adjust_credit(
    user: User,
    change: int,
    reason_type: str = "admin",
    reason: Optional[str] = None,
    operator_id: Optional[int] = None,
    order_id: Optional[int] = None,
) -> CreditLog:
    """调整信用分并写明细。

    分值被夹在 0—150 之间（数据库 CHECK 也这么约束），
    所以 balance_after 一定落在合法区间。
    """
    if reason_type not in VALID_REASONS:
        raise ValidationError("信用分变动原因不合法")

    before = user.credit_score
    after = max(MIN_CREDIT, min(MAX_CREDIT, before + int(change)))
    actual_change = after - before

    user.credit_score = after
    log = CreditLog(
        user_id=user.id,
        change=actual_change,
        balance_after=after,
        reason_type=reason_type,
        reason=reason,
        order_id=order_id,
        operator_id=operator_id,
    )
    db.session.add(log)
    return log


def credit_level(score: int) -> str:
    """信用分等级文案（个人中心与后台共用）。"""
    if score >= 130:
        return "优秀"
    if score >= 110:
        return "良好"
    if score >= 90:
        return "正常"
    if score >= 60:
        return "注意"
    return "受限"
