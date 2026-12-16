"""互动模型：评价、信用分、私信、通知、收藏、举报。"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import ForeignKey, Index, Integer, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.extensions import db
from app.models.base import (
    CreatedAtMixin,
    EnumText,
    LocalDateTime,
    CREDIT_REASON,
    FAVORITE_TARGET_TYPE,
    NOTIFICATION_TYPE,
    REPORT_REASON,
    REPORT_STATUS,
    REPORT_TARGET_TYPE,
)


class Review(CreatedAtMixin, db.Model):
    """评价。BR-08：订单完成后 7 天内双方各评价一次，提交后不可修改。"""

    __tablename__ = "reviews"
    __table_args__ = (
        Index("uq_reviews_order_reviewer", "order_id", "reviewer_id", unique=True),
        Index("idx_reviews_reviewee", "reviewee_id", "status", "created_at"),
        Index("idx_reviews_order", "order_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", onupdate="CASCADE", ondelete="CASCADE"), nullable=False
    )
    reviewer_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", onupdate="CASCADE", ondelete="RESTRICT"), nullable=False
    )
    reviewee_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", onupdate="CASCADE", ondelete="RESTRICT"), nullable=False
    )
    rating: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    tags: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    dimension_scores: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_anonymous: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    status: Mapped[str] = mapped_column(
        EnumText(("visible", "hidden")),
        nullable=False,
        default="visible",
        server_default=text("'visible'"),
    )


class CreditLog(CreatedAtMixin, db.Model):
    """信用分变动明细。BR-09：每次变动都要写明细。"""

    __tablename__ = "credit_logs"
    __table_args__ = (Index("idx_credit_logs_user", "user_id", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", onupdate="CASCADE", ondelete="RESTRICT"), nullable=False
    )
    change: Mapped[int] = mapped_column(Integer, nullable=False)
    balance_after: Mapped[int] = mapped_column(Integer, nullable=False)
    reason_type: Mapped[str] = mapped_column(EnumText(CREDIT_REASON), nullable=False)
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    order_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("orders.id", onupdate="CASCADE", ondelete="SET NULL"), nullable=True
    )
    operator_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", onupdate="CASCADE", ondelete="SET NULL"), nullable=True
    )


class Message(CreatedAtMixin, db.Model):
    """站内私信。"""

    __tablename__ = "messages"
    __table_args__ = (
        Index("idx_messages_receiver_read", "receiver_id", "is_read"),
        Index("idx_messages_sender_peer", "sender_id", "receiver_id", "created_at"),
        Index("idx_messages_receiver_peer", "receiver_id", "sender_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sender_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", onupdate="CASCADE", ondelete="CASCADE"), nullable=False
    )
    receiver_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", onupdate="CASCADE", ondelete="CASCADE"), nullable=False
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    is_read: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    read_at: Mapped[Optional[datetime]] = mapped_column(
        LocalDateTime, nullable=True
    )


class Notification(CreatedAtMixin, db.Model):
    """系统通知。"""

    __tablename__ = "notifications"
    __table_args__ = (
        Index("idx_notifications_user", "user_id", "is_read", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", onupdate="CASCADE", ondelete="CASCADE"), nullable=False
    )
    type: Mapped[str] = mapped_column(EnumText(NOTIFICATION_TYPE), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    link: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_read: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    read_at: Mapped[Optional[datetime]] = mapped_column(
        LocalDateTime, nullable=True
    )


class Favorite(CreatedAtMixin, db.Model):
    """收藏（多态）。"""

    __tablename__ = "favorites"
    __table_args__ = (
        Index("uq_favorites_user_target", "user_id", "target_type", "target_id", unique=True),
        Index("idx_favorites_target", "target_type", "target_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", onupdate="CASCADE", ondelete="CASCADE"), nullable=False
    )
    target_type: Mapped[str] = mapped_column(
        EnumText(FAVORITE_TARGET_TYPE), nullable=False
    )
    target_id: Mapped[int] = mapped_column(Integer, nullable=False)


class Report(CreatedAtMixin, db.Model):
    """举报。FR-J。"""

    __tablename__ = "reports"
    __table_args__ = (
        Index("idx_reports_status", "status", "created_at"),
        Index("idx_reports_target", "target_type", "target_id"),
        Index("idx_reports_reporter", "reporter_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    reporter_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", onupdate="CASCADE", ondelete="RESTRICT"), nullable=False
    )
    target_type: Mapped[str] = mapped_column(
        EnumText(REPORT_TARGET_TYPE), nullable=False
    )
    target_id: Mapped[int] = mapped_column(Integer, nullable=False)
    reason_type: Mapped[str] = mapped_column(EnumText(REPORT_REASON), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        EnumText(REPORT_STATUS),
        nullable=False,
        default="pending",
        server_default=text("'pending'"),
    )
    handler_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", onupdate="CASCADE", ondelete="SET NULL"), nullable=True
    )
    handle_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    handled_at: Mapped[Optional[datetime]] = mapped_column(
        LocalDateTime, nullable=True
    )
