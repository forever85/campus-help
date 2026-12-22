"""内容模型：技能服务、二手商品、悬赏任务、图片附件。"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import ForeignKey, Index, Integer, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.extensions import db
from app.models.base import (
    CreatedAtMixin,
    EnumText,
    LocalDateTime,
    TimestampMixin,
    GOODS_CONDITION,
    IMAGE_TARGET_TYPE,
    PRICE_TYPE,
    REWARD_TYPE,
    SERVICE_MODE,
    TRADE_METHOD,
)


class Service(TimestampMixin, db.Model):
    """技能服务。FR-C。"""

    __tablename__ = "services"
    __table_args__ = (
        Index("idx_services_feed", "status", "created_at"),
        Index("idx_services_category", "category_id", "status"),
        Index("idx_services_user", "user_id", "created_at"),
        Index("idx_services_price", "status", "price_cents"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", onupdate="CASCADE", ondelete="RESTRICT"), nullable=False
    )
    category_id: Mapped[int] = mapped_column(
        ForeignKey("categories.id", onupdate="CASCADE", ondelete="RESTRICT"), nullable=False
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    cover_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    price_type: Mapped[str] = mapped_column(
        EnumText(PRICE_TYPE), nullable=False, default="fixed", server_default=text("'fixed'")
    )
    price_cents: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    service_mode: Mapped[str] = mapped_column(
        EnumText(SERVICE_MODE), nullable=False, default="offline", server_default=text("'offline'")
    )
    campus_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("campuses.id", onupdate="CASCADE", ondelete="RESTRICT"), nullable=True
    )
    location: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    available_time: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    tags: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        EnumText(("pending", "online", "offline", "rejected", "deleted")),
        nullable=False,
        default="pending",
        server_default=text("'pending'"),
    )
    reject_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    view_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    favorite_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    deleted_at: Mapped[Optional[datetime]] = mapped_column(
        LocalDateTime, nullable=True
    )

    # 发布者。selectin 预加载，列表页不会出现 N+1 查询，
    # 也不像 joined 那样跟“按信用分排序”的显式 join 打架。
    user: Mapped["User"] = relationship("User", foreign_keys=[user_id], lazy="selectin")

    @property
    def tag_list(self) -> list[str]:
        """逗号分隔标签 -> 列表。"""
        if not self.tags:
            return []
        return [t.strip() for t in self.tags.split(",") if t.strip()]

    @property
    def is_visible(self) -> bool:
        """前台可见（BR-14：软删除后不可见）。"""
        return self.status == "online" and self.deleted_at is None

    @property
    def biz_type(self) -> str:
        """业务类型。状态机按它选对应的状态机（服务的在架状态叫 online）。"""
        return "service"


class Goods(TimestampMixin, db.Model):
    """二手商品。trade_type=sell 出售，=buy 求购。FR-D。"""

    __tablename__ = "goods"
    __table_args__ = (
        Index("idx_goods_feed", "status", "created_at"),
        Index("idx_goods_category", "category_id", "status"),
        Index("idx_goods_user", "user_id", "created_at"),
        Index("idx_goods_trade_type", "trade_type", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", onupdate="CASCADE", ondelete="RESTRICT"), nullable=False
    )
    category_id: Mapped[int] = mapped_column(
        ForeignKey("categories.id", onupdate="CASCADE", ondelete="RESTRICT"), nullable=False
    )
    trade_type: Mapped[str] = mapped_column(
        EnumText(("sell", "buy")), nullable=False, default="sell", server_default=text("'sell'")
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    price_cents: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    original_price_cents: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    condition: Mapped[str] = mapped_column(
        EnumText(GOODS_CONDITION), nullable=False, default="good", server_default=text("'good'")
    )
    trade_method: Mapped[str] = mapped_column(
        EnumText(TRADE_METHOD), nullable=False, default="meetup", server_default=text("'meetup'")
    )
    campus_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("campuses.id", onupdate="CASCADE", ondelete="RESTRICT"), nullable=True
    )
    location: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        EnumText(
            (
                "pending",
                "on_sale",
                "reserved",
                "sold",
                "offline",
                "rejected",
                "deleted",
            )
        ),
        nullable=False,
        default="pending",
        server_default=text("'pending'"),
    )
    reject_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    view_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    favorite_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    deleted_at: Mapped[Optional[datetime]] = mapped_column(
        LocalDateTime, nullable=True
    )

    user: Mapped["User"] = relationship("User", foreign_keys=[user_id], lazy="selectin")

    @property
    def is_visible(self) -> bool:
        return self.status == "on_sale" and self.deleted_at is None

    @property
    def biz_type(self) -> str:
        """业务类型。状态机按它选对应的状态机（商品的在架状态叫 on_sale）。"""
        return "goods"


class Task(TimestampMixin, db.Model):
    """悬赏任务。BR-11：积分只是报酬标签，平台不设积分账户。"""

    __tablename__ = "tasks"
    __table_args__ = (
        Index("idx_tasks_feed", "status", "deadline"),
        Index("idx_tasks_category", "category_id", "status"),
        Index("idx_tasks_publisher", "publisher_id", "created_at"),
        Index("idx_tasks_assignee", "assignee_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    publisher_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", onupdate="CASCADE", ondelete="RESTRICT"), nullable=False
    )
    category_id: Mapped[int] = mapped_column(
        ForeignKey("categories.id", onupdate="CASCADE", ondelete="RESTRICT"), nullable=False
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    finish_standard: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    reward_type: Mapped[str] = mapped_column(
        EnumText(REWARD_TYPE), nullable=False, default="cash", server_default=text("'cash'")
    )
    reward_cents: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    deadline: Mapped[datetime] = mapped_column(LocalDateTime, nullable=False)
    campus_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("campuses.id", onupdate="CASCADE", ondelete="RESTRICT"), nullable=True
    )
    location: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        EnumText(
            (
                "pending",
                "open",
                "taken",
                "submitted",
                "completed",
                "cancelled",
                "expired",
                "rejected",
            )
        ),
        nullable=False,
        default="pending",
        server_default=text("'pending'"),
    )
    assignee_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", onupdate="CASCADE", ondelete="SET NULL"), nullable=True
    )
    reject_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    view_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        LocalDateTime, nullable=True
    )
    deleted_at: Mapped[Optional[datetime]] = mapped_column(
        LocalDateTime, nullable=True
    )

    publisher: Mapped["User"] = relationship(
        "User", foreign_keys=[publisher_id], lazy="selectin"
    )
    assignee: Mapped[Optional["User"]] = relationship(
        "User", foreign_keys=[assignee_id], lazy="selectin"
    )

    @property
    def is_visible(self) -> bool:
        return self.status == "open" and self.deleted_at is None

    @property
    def biz_type(self) -> str:
        """业务类型。状态机按它选对应的状态机（任务的待接单状态叫 open）。"""
        return "task"


class Image(CreatedAtMixin, db.Model):
    """图片附件（多态）。

    target_type + target_id 定位所属对象；target_id = 0 表示“已上传但尚未绑定到内容”。
    user_id 记录上传者，删除/排序接口据此校验归属（迁移 003）。
    """

    __tablename__ = "images"
    __table_args__ = (
        Index("idx_images_target", "target_type", "target_id", "sort_order"),
        Index("idx_images_user", "user_id", "target_type", "target_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    target_type: Mapped[str] = mapped_column(
        EnumText(IMAGE_TARGET_TYPE), nullable=False
    )
    target_id: Mapped[int] = mapped_column(Integer, nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    user_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", onupdate="CASCADE", ondelete="CASCADE"), nullable=True
    )
