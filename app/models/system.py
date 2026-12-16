"""系统模型：公告、后台操作日志、系统设置。"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import ForeignKey, Index, Integer, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.extensions import db
from app.models.base import (
    ANNOUNCEMENT_STATUS,
    CreatedAtMixin,
    EnumText,
    LocalDateTime,
    TimestampMixin,
    UpdatedAtMixin,
)


class Announcement(TimestampMixin, db.Model):
    """公告。"""

    __tablename__ = "announcements"
    __table_args__ = (
        Index("idx_announcements_public", "status", "is_top", "published_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    admin_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", onupdate="CASCADE", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    is_top: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    status: Mapped[str] = mapped_column(
        EnumText(ANNOUNCEMENT_STATUS),
        nullable=False,
        default="draft",
        server_default=text("'draft'"),
    )
    published_at: Mapped[Optional[datetime]] = mapped_column(
        LocalDateTime, nullable=True
    )


class AuditLog(CreatedAtMixin, db.Model):
    """后台操作日志。BR-13：审核、封禁、扣分、配置修改必须记录管理员、原因、时间、IP。"""

    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("idx_audit_logs_admin", "admin_id", "created_at"),
        Index("idx_audit_logs_target", "target_type", "target_id"),
        Index("idx_audit_logs_action", "action", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    admin_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", onupdate="CASCADE", ondelete="SET NULL"), nullable=True
    )
    action: Mapped[str] = mapped_column(Text, nullable=False)
    target_type: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    target_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    detail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ip: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class SystemSetting(UpdatedAtMixin, db.Model):
    """系统设置键值对。

    本表只有 updated_at，没有 created_at——schema.sql 即如此。
    常用键见 seed.sql（page_size / min_credit / max_daily_posts / order_timeout_hours 等）。
    """

    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
