"""订单模型：服务预约 / 商品交易 / 任务接单 三合一。"""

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
    TimestampMixin,
    ORDER_AMOUNT_TYPE,
    ORDER_STATUS,
)


class Order(TimestampMixin, db.Model):
    """订单。

    initiator_id = 发起订单的人（买家 / 需求方 / 接单者）
    owner_id     = 内容发布者（卖家 / 服务者 / 任务发布者）
    biz_id       = 多态关联，不建外键，指向 services / goods / tasks 的主键
    """

    __tablename__ = "orders"
    __table_args__ = (
        Index("uq_orders_order_no", "order_no", unique=True),
        Index("idx_orders_initiator", "initiator_id", "status", "created_at"),
        Index("idx_orders_owner", "owner_id", "status", "created_at"),
        Index("idx_orders_biz", "biz_type", "biz_id"),
        Index("idx_orders_status", "status", "created_at"),
        # 同一商品同一时间只能有一个有效订单（BR-05）
        Index(
            "uq_orders_active_goods",
            "biz_type",
            "biz_id",
            unique=True,
            sqlite_where=text(
                "biz_type = 'goods' AND status IN ('pending', 'active', 'confirming')"
            ),
        ),
        # 同一任务同一时间只能有一个有效订单（BR-06）
        Index(
            "uq_orders_active_task",
            "biz_type",
            "biz_id",
            unique=True,
            sqlite_where=text(
                "biz_type = 'task' AND status IN ('pending', 'active', 'confirming')"
            ),
        ),
        # 同一用户对同一服务只能有一个有效预约
        Index(
            "uq_orders_active_service",
            "biz_type",
            "biz_id",
            "initiator_id",
            unique=True,
            sqlite_where=text(
                "biz_type = 'service' AND status IN ('pending', 'active', 'confirming')"
            ),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_no: Mapped[str] = mapped_column(Text, nullable=False)
    biz_type: Mapped[str] = mapped_column(
        EnumText(("service", "goods", "task")), nullable=False
    )
    biz_id: Mapped[int] = mapped_column(Integer, nullable=False)
    initiator_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", onupdate="CASCADE", ondelete="RESTRICT"), nullable=False
    )
    owner_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", onupdate="CASCADE", ondelete="RESTRICT"), nullable=False
    )
    title_snapshot: Mapped[str] = mapped_column(Text, nullable=False)
    amount_cents: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    amount_type: Mapped[str] = mapped_column(
        EnumText(ORDER_AMOUNT_TYPE),
        nullable=False,
        default="cash",
        server_default=text("'cash'"),
    )
    status: Mapped[str] = mapped_column(
        EnumText(ORDER_STATUS),
        nullable=False,
        default="pending",
        server_default=text("'pending'"),
    )
    appointment_at: Mapped[Optional[datetime]] = mapped_column(
        LocalDateTime, nullable=True
    )
    cancel_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        LocalDateTime, nullable=True
    )

    # ---- 业务便捷属性 ----
    @property
    def is_terminal(self) -> bool:
        """终态：已完成 / 已取消 / 已过期（BR-16）。"""
        return self.status in ("completed", "cancelled", "expired")

    @property
    def is_active(self) -> bool:
        """有效订单（占用商品/任务的排他锁）。"""
        return self.status in ("pending", "active", "confirming")

    def involves(self, user_id: int) -> bool:
        return user_id in (self.initiator_id, self.owner_id)


class OrderLog(CreatedAtMixin, db.Model):
    """订单状态时间线。/api/orders/<id>/logs 用的就是这张表。"""

    __tablename__ = "order_logs"
    __table_args__ = (Index("idx_order_logs_order", "order_id", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", onupdate="CASCADE", ondelete="CASCADE"), nullable=False
    )
    from_status: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    to_status: Mapped[str] = mapped_column(Text, nullable=False)
    operator_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", onupdate="CASCADE", ondelete="SET NULL"), nullable=True
    )
    action: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
