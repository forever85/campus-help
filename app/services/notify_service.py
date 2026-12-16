"""站内通知（FR-G 的写侧；FR-G 本身在第 10 步）。

所有需要通知对方的地方（审核结果、订单状态、举报处理、任务提醒）都走这里，
不要各自 insert notifications。
"""

from __future__ import annotations

from app.extensions import db
from app.models import Notification


def notify(
    user_id: int,
    notify_type: str,
    title: str,
    content: str | None = None,
    link: str | None = None,
) -> Notification:
    """给某个用户发一条站内通知。"""
    row = Notification(
        user_id=user_id,
        type=notify_type,
        title=title,
        content=content,
        link=link,
    )
    db.session.add(row)
    return row


def notify_and_flush(
    user_id: int,
    notify_type: str,
    title: str,
    content: str | None = None,
    link: str | None = None,
) -> Notification:
    """发通知并立即提交（用于不想和别的改动一起提交的场景）。"""
    row = notify(user_id, notify_type, title, content, link)
    db.session.commit()
    return row
