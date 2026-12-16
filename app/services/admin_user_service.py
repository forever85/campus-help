"""用户管理（FR-K03 / FR-A09）。

禁言、封禁、解封、调整信用分。
每个操作都要写 audit_logs（BR-13），并通知被处理的用户。
"""

from __future__ import annotations

from typing import Optional

from app.extensions import db
from app.models import AuditLog, Goods, Service, Task, User
from app.models.base import now
from app.services import credit_service, notify_service
from app.services.audit_service import log_admin_action
from app.services.state_service import transition_content
from app.utils.errors import ValidationError

# 管理员可设置的状态（inactive 由用户注销流程产生，不在这里改）
SETTABLE_STATUS = {
    "active": "解封／解除禁言",
    "muted": "禁言",
    "banned": "封禁",
}

STATUS_LABELS = {
    "active": "正常",
    "muted": "禁言",
    "banned": "封禁",
    "inactive": "已注销",
}


def set_user_status(
    user: User,
    status: str,
    admin_id: int,
    reason: str,
) -> User:
    """设置账号状态（FR-A09）。

    封禁时把已发布内容强制下架（4.5 表：封禁用户的已发布内容强制下架）。
    """
    from app.utils.errors import PermissionDenied

    if status not in SETTABLE_STATUS:
        raise ValidationError("账号状态不合法")
    if not (reason or "").strip():
        raise ValidationError("必须填写操作原因")

    admin = db.session.get(User, admin_id)
    if admin is not None and admin.id == user.id:
        raise PermissionDenied("不能对自己执行账号状态操作")

    if user.role == "admin" and status != "active":
        raise PermissionDenied("不能禁言或封禁其他管理员")

    before = user.status
    user.status = status

    if status == "banned":
        _force_offline_all(user, admin_id)

    log_admin_action(
        admin_id,
        f"user_status_{status}",
        "user",
        user.id,
        {"from": before, "to": status, "reason": reason},
    )
    notify_service.notify(
        user.id,
        "system",
        "账号状态已变更",
        f"你的账号状态已变更为「{STATUS_LABELS.get(status, status)}」，原因：{reason}。",
    )
    db.session.commit()
    return user


def _force_offline_all(user: User, admin_id: int) -> None:
    """封禁用户时，把他已上架的内容全部下架。

    三类业务的“在架”状态名不一样，活跃状态也不一样，所以分开写条件，
    不要用同一个条件集合去套——EnumText 会直接拒绝非法取值。
    """
    plans = (
        (Service, Service.user_id, ("online",), "offline"),
        (Goods, Goods.user_id, ("on_sale",), "offline"),
        (Task, Task.publisher_id, ("open", "taken", "submitted"), "cancelled"),
    )
    for model, owner_column, active_statuses, target in plans:
        rows = (
            db.session.query(model)
            .filter(
                owner_column == user.id,
                model.status.in_(active_statuses),
                model.deleted_at.is_(None),
            )
            .all()
        )
        for row in rows:
            try:
                transition_content(
                    row,
                    target,
                    operator_id=admin_id,
                    action="ban_force_offline",
                    note="账号封禁，内容强制下架",
                )
            except Exception:
                # 状态机不接受时跳过（比如任务在 taken 状态），不影响封禁本身
                continue


def adjust_credit(
    user: User,
    change: int,
    admin_id: int,
    reason: str,
    reason_type: str = "admin",
) -> User:
    """调整信用分（FR-K03）。必须填写原因。"""
    if not (reason or "").strip():
        raise ValidationError("调整信用分必须填写原因")
    if change == 0:
        raise ValidationError("变动值不能为 0")

    before = user.credit_score
    credit_service.adjust_credit(
        user,
        change,
        reason_type=reason_type,
        reason=reason,
        operator_id=admin_id,
    )
    log_admin_action(
        admin_id,
        "user_credit",
        "user",
        user.id,
        {"from": before, "to": user.credit_score, "change": change, "reason": reason},
    )
    notify_service.notify(
        user.id,
        "system",
        "信用分已调整",
        f"你的信用分由 {before} 调整为 {user.credit_score}，原因：{reason}。",
        link="/me/credit",
    )
    db.session.commit()
    return user


def reset_password(user: User, admin_id: int, reason: str, new_password: str | None = None) -> str:
    """重置密码（FR-K03）。

    没有邮件服务，所以由管理员设定一个临时密码并当面/私信告知，
    用户登录后应自行修改。
    """
    import secrets
    import string

    from app.services.auth_service import hash_password

    if not (reason or "").strip():
        raise ValidationError("重置密码必须填写原因")

    if not new_password:
        # 必须同时含字母和数字，否则自己都过不了 validate_password
        digits = "".join(secrets.choice(string.digits) for _ in range(4))
        letters = "".join(secrets.choice(string.ascii_letters) for _ in range(6))
        chars = list(digits + letters)
        secrets.SystemRandom().shuffle(chars)
        new_password = "".join(chars)

    from app.utils.validators import validate_password

    validate_password(new_password)

    user.password_hash = hash_password(new_password)
    log_admin_action(
        admin_id, "user_reset_password", "user", user.id, {"reason": reason}
    )
    notify_service.notify(
        user.id,
        "system",
        "密码已被重置",
        "你的登录密码已被管理员重置，请尽快使用新密码登录并修改。",
    )
    db.session.commit()
    return new_password


# ------------------------------------------------------------
# 用户检索与详情（FR-K03）
# ------------------------------------------------------------
def search_users(
    keyword: str | None = None,
    status: str | None = None,
    role: str | None = None,
):
    """按学号或昵称搜索用户。返回 Core select，交给 paginate 分页。"""
    stmt = db.select(User).where(User.deleted_at.is_(None))
    if keyword:
        from app.services.content_service import escape_like

        pattern = f"%{escape_like(keyword)}%"
        stmt = stmt.where(
            User.student_no.like(pattern, escape="\\")
            | User.nickname.like(pattern, escape="\\")
        )
    if status:
        stmt = stmt.where(User.status == status)
    if role:
        stmt = stmt.where(User.role == role)
    return stmt.order_by(User.created_at.desc(), User.id.desc())


def user_overview(user: User) -> dict:
    """后台看的用户概览：资料、信用、发布、订单、举报记录（FR-K03）。"""
    from sqlalchemy import func

    from app.models import CreditLog, Order, Report, Review

    published = {
        "service": db.session.query(func.count()).select_from(Service)
        .filter(Service.user_id == user.id, Service.deleted_at.is_(None)).scalar() or 0,
        "goods": db.session.query(func.count()).select_from(Goods)
        .filter(Goods.user_id == user.id, Goods.deleted_at.is_(None)).scalar() or 0,
        "task": db.session.query(func.count()).select_from(Task)
        .filter(Task.publisher_id == user.id, Task.deleted_at.is_(None)).scalar() or 0,
    }

    orders = (
        db.session.query(Order)
        .filter((Order.initiator_id == user.id) | (Order.owner_id == user.id))
        .order_by(Order.created_at.desc())
        .limit(20)
        .all()
    )

    reports_against = (
        db.session.query(Report)
        .filter(Report.target_type == "user", Report.target_id == user.id)
        .order_by(Report.created_at.desc())
        .limit(20)
        .all()
    )

    credit_logs = (
        db.session.query(CreditLog)
        .filter(CreditLog.user_id == user.id)
        .order_by(CreditLog.created_at.desc())
        .limit(30)
        .all()
    )

    reviews_received = (
        db.session.query(Review)
        .filter(Review.reviewee_id == user.id)
        .order_by(Review.created_at.desc())
        .limit(10)
        .all()
    )

    return {
        "published": published,
        "orders": orders,
        "reports_against": reports_against,
        "credit_logs": credit_logs,
        "reviews": reviews_received,
    }


def recent_audit_logs(limit: int = 10):
    """某个管理员最近的操作。"""
    return (
        db.session.query(AuditLog)
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .limit(limit)
        .all()
    )
