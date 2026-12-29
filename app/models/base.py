"""模型公共基元。

约定（全项目统一，不要在单个模型里另起炉灶）：

1. 时间列统一用 ``LocalDateTime``，存储格式 ``YYYY-MM-DD HH:MM:SS``（SRS 8.1），
   与 schema.sql 里的 ``datetime('now','localtime')`` 默认值完全一致，
   读取后拿到 naive datetime，按 Asia/Shanghai 理解。
2. ``created_at`` 用 server_default 交给 SQLite 生成，避免应用层与数据库两套时钟；
   ``updated_at`` 由 ORM 的 onupdate 写入，schema.sql 的触发器作为裸 SQL 更新的兜底。
3. 枚举字段用 ``EnumText``，取值范围与 schema.sql 的 CHECK 约束逐项对齐，
   并且**不**在模型里重复声明 CHECK——schema.sql 才是结构的唯一来源。
4. 金额一律用整数“分”，字段名以 ``_cents`` 结尾。
5. 本项目使用 SQLAlchemy 2.0 风格（``Mapped`` / ``mapped_column``），
   但不启用 2.0 的 ``DeclarativeBase`` 严格类型映射，以便大量使用 ``Optional[str]`` 这类
   宽松注解，迁移成本更低。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import Text, text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

# SRS 8.1：服务器时区 Asia/Shanghai
CST = timezone(timedelta(hours=8), name="Asia/Shanghai")

TIME_FORMAT = "%Y-%m-%d %H:%M:%S"


def now() -> datetime:
    """当前 Asia/Shanghai 时间（naive）。"""
    return datetime.now(CST).replace(tzinfo=None)


def now_str() -> str:
    """当前 Asia/Shanghai 时间，格式 YYYY-MM-DD HH:MM:SS。"""
    return now().strftime(TIME_FORMAT)


def to_str(value: datetime | None) -> str | None:
    """datetime -> 数据库字符串格式。"""
    if value is None:
        return None
    return value.strftime(TIME_FORMAT)


def from_str(value: str | datetime | None) -> datetime | None:
    """数据库字符串 -> naive datetime。"""
    if value is None or isinstance(value, datetime):
        return value
    text_value = str(value).strip()
    if not text_value:
        return None
    try:
        return datetime.strptime(text_value, TIME_FORMAT)
    except ValueError:
        return datetime.strptime(text_value[:19], TIME_FORMAT)


class LocalDateTime(TypeDecorator):
    """以 TEXT 存储本地时间字符串，读取时返回 naive datetime。"""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if isinstance(value, str):
            return value
        if value.tzinfo is not None:
            value = value.astimezone(CST)
        return value.strftime(TIME_FORMAT)

    def process_result_value(self, value, dialect):
        return from_str(value)


class EnumText(TypeDecorator):
    """受控枚举文本列。

    只在应用层校验取值（BR-18：业务校验在前，数据库约束兜底），
    数据库侧的 CHECK 约束已在 schema.sql 中声明。
    """

    impl = Text
    cache_ok = True

    def __init__(self, values, *args, **kwargs):
        self.values = tuple(values)
        super().__init__(*args, **kwargs)

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        value = str(value)
        if value not in self.values:
            raise ValueError(f"非法枚举值 {value!r}，允许：{self.values}")
        return value

    def process_result_value(self, value, dialect):
        return value


class TimestampMixin:
    """带 created_at / updated_at 的表。"""

    created_at: Mapped[datetime] = mapped_column(
        LocalDateTime,
        nullable=False,
        server_default=text("datetime('now','localtime')"),
    )
    updated_at: Mapped[datetime] = mapped_column(
        LocalDateTime,
        nullable=False,
        server_default=text("datetime('now','localtime')"),
        onupdate=now_str,
    )


class CreatedAtMixin:
    """只有 created_at 的表（流水、日志、消息这类只增不改的表）。"""

    created_at: Mapped[datetime] = mapped_column(
        LocalDateTime,
        nullable=False,
        server_default=text("datetime('now','localtime')"),
    )


class UpdatedAtMixin:
    """只有 updated_at 的表（system_settings 就是这种）。"""

    updated_at: Mapped[datetime] = mapped_column(
        LocalDateTime,
        nullable=False,
        server_default=text("datetime('now','localtime')"),
        onupdate=now_str,
    )


# 各表的状态枚举，集中放在一处，便于 6.9 状态对照表与后台文案共用
USER_ROLE = ("user", "admin", "auditor", "support")
USER_STATUS = ("active", "muted", "banned", "inactive")
BIZ_TYPE = ("service", "goods", "task")
CONTENT_STATUS = {
    "service": ("pending", "online", "offline", "rejected", "deleted"),
    "goods": ("pending", "on_sale", "reserved", "sold", "offline", "rejected", "deleted"),
    "task": ("pending", "open", "taken", "submitted", "completed", "cancelled", "expired", "rejected"),
}
PRICE_TYPE = ("free", "fixed", "negotiable")
SERVICE_MODE = ("online", "offline", "both")
REWARD_TYPE = ("cash", "points", "free")
ORDER_AMOUNT_TYPE = ("cash", "points", "free", "negotiable")
ORDER_STATUS = ("pending", "active", "confirming", "completed", "cancelled", "expired")
TRADE_METHOD = ("meetup", "pickup", "express")
GOODS_CONDITION = ("new", "like_new", "good", "fair")
NOTIFICATION_TYPE = ("audit", "order", "report", "system", "task", "review")
CREDIT_REASON = ("order", "review", "report", "task_abandon", "admin", "other")
REPORT_TARGET_TYPE = ("service", "goods", "task", "user", "message", "order")
REPORT_REASON = ("fake", "fraud", "prohibited", "copyright", "harassment", "privacy", "other")
REPORT_STATUS = ("pending", "processing", "resolved", "rejected")
ANNOUNCEMENT_STATUS = ("draft", "published", "offline")
SENSITIVE_LEVEL = ("block", "review")
SENSITIVE_CATEGORY = ("fraud", "prohibited", "copyright", "harassment", "privacy", "porn", "other")
IMAGE_TARGET_TYPE = ("service", "goods", "task", "report", "message", "user")
FAVORITE_TARGET_TYPE = ("service", "goods", "task")
# 联系方式可见性（FR-B09）：private 仅自己可见；after_order 订单建立后对交易对手可见
CONTACT_VISIBILITY = ("private", "after_order")
