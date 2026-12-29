"""用户、校区、分类与治理相关模型。"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from flask_login import UserMixin
from sqlalchemy import ForeignKey, Index, Integer, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.extensions import db
from app.models.base import (
    CONTACT_VISIBILITY,
    CreatedAtMixin,
    EnumText,
    LocalDateTime,
    TimestampMixin,
    SENSITIVE_CATEGORY,
    SENSITIVE_LEVEL,
    USER_ROLE,
    USER_STATUS,
)


class User(UserMixin, TimestampMixin, db.Model):
    """用户。FR-A01 学号注册；FR-A09 四种账号状态。"""

    __tablename__ = "users"
    __table_args__ = (
        Index("uq_users_student_no", "student_no", unique=True),
        Index(
            "uq_users_email",
            "email",
            unique=True,
            sqlite_where=text("email IS NOT NULL"),
        ),
        Index("idx_users_status", "status"),
        Index("idx_users_credit", "credit_score"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    student_no: Mapped[str] = mapped_column(Text, nullable=False)
    nickname: Mapped[str] = mapped_column(Text, nullable=False)
    email: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    avatar_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    college: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    major: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    grade: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    bio: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    contact_wechat: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    contact_qq: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    contact_phone: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    contact_visibility: Mapped[str] = mapped_column(
        EnumText(CONTACT_VISIBILITY),
        nullable=False,
        default="after_order",
        server_default=text("'after_order'"),
    )
    role: Mapped[str] = mapped_column(
        EnumText(USER_ROLE), nullable=False, default="user", server_default=text("'user'")
    )
    status: Mapped[str] = mapped_column(
        EnumText(USER_STATUS),
        nullable=False,
        default="active",
        server_default=text("'active'"),
    )
    credit_score: Mapped[int] = mapped_column(
        Integer, nullable=False, default=100, server_default=text("100")
    )
    last_login_at: Mapped[Optional[datetime]] = mapped_column(
        LocalDateTime, nullable=True
    )
    deleted_at: Mapped[Optional[datetime]] = mapped_column(
        LocalDateTime, nullable=True
    )

    # ---- Flask-Login ----
    @property
    def is_active(self) -> bool:
        """禁言用户仍可登录（只是不能发布/接单/私信）；封禁与已注销不能登录。"""
        return self.status in ("active", "muted")

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    @property
    def is_staff(self) -> bool:
        """可进入后台的角色（13.2 / Q15）。"""
        return self.role in ("admin", "auditor", "support")

    @property
    def can_publish(self) -> bool:
        """BR-01 + BR-02：账号状态正常才可发布。"""
        return self.status == "active"

    @property
    def credit_level(self) -> str:
        """信用分等级，用于个人中心展示（FR-B08）。"""
        score = self.credit_score
        if score >= 130:
            return "优秀"
        if score >= 110:
            return "良好"
        if score >= 90:
            return "正常"
        if score >= 60:
            return "注意"
        return "受限"

    def masked_contact(self) -> dict:
        """联系方式脱敏（FR-B09：前台不展示完整号码）。"""
        def mask(value: Optional[str]) -> Optional[str]:
            if not value:
                return None
            if len(value) <= 4:
                return "*" * len(value)
            return f"{value[:2]}{'*' * (len(value) - 4)}{value[-2:]}"

        return {
            "wechat": mask(self.contact_wechat),
            "qq": mask(self.contact_qq),
            "phone": mask(self.contact_phone),
        }

    def __repr__(self) -> str:  # pragma: no cover - 调试用
        return f"<User {self.student_no} {self.nickname}>"


class Campus(TimestampMixin, db.Model):
    """校区固定枚举，服务/商品/任务筛选用（Q11）。"""

    __tablename__ = "campuses"
    __table_args__ = (
        Index("uq_campuses_name", "name", unique=True),
        Index("idx_campuses_list", "is_enabled", "sort_order"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    is_enabled: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )


class Category(TimestampMixin, db.Model):
    """分类，服务/商品/任务共用一张表，用 biz_type 区分。"""

    __tablename__ = "categories"
    __table_args__ = (
        Index("uq_categories_type_name", "biz_type", "name", unique=True),
        Index("idx_categories_list", "biz_type", "is_enabled", "sort_order"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    biz_type: Mapped[str] = mapped_column(
        EnumText(("service", "goods", "task")), nullable=False
    )
    icon: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    is_enabled: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )


class SensitiveWord(TimestampMixin, db.Model):
    """敏感词库。level=block 直接拦截，level=review 转人工审核。"""

    __tablename__ = "sensitive_words"
    __table_args__ = (
        Index("uq_sensitive_words_word", "word", unique=True),
        Index("idx_sensitive_words_level", "level", "is_enabled"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    word: Mapped[str] = mapped_column(Text, nullable=False)
    level: Mapped[str] = mapped_column(
        EnumText(SENSITIVE_LEVEL), nullable=False, default="review", server_default=text("'review'")
    )
    category: Mapped[str] = mapped_column(
        EnumText(SENSITIVE_CATEGORY),
        nullable=False,
        default="other",
        server_default=text("'other'"),
    )
    is_enabled: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    created_by: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", onupdate="CASCADE", ondelete="SET NULL"), nullable=True
    )


class UserBlock(CreatedAtMixin, db.Model):
    """拉黑名单。BR-01 之外的互斥：被拉黑者不能私信、不能下单。"""

    __tablename__ = "user_blocks"
    __table_args__ = (
        Index("uq_user_blocks_pair", "user_id", "blocked_user_id", unique=True),
        Index("idx_user_blocks_blocked", "blocked_user_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", onupdate="CASCADE", ondelete="CASCADE"), nullable=False
    )
    blocked_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", onupdate="CASCADE", ondelete="CASCADE"), nullable=False
    )
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class LoginAttempt(CreatedAtMixin, db.Model):
    """登录尝试记录。FR-A08：账号锁定与 IP 限流的依据。"""

    __tablename__ = "login_attempts"
    __table_args__ = (
        Index("idx_login_attempts_identifier", "identifier", "created_at"),
        Index("idx_login_attempts_ip", "ip", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    identifier: Mapped[str] = mapped_column(Text, nullable=False)
    ip: Mapped[str] = mapped_column(Text, nullable=False)
    success: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    user_agent: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
