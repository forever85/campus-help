"""账号注销（FR-A11）。

注销是用户自己发起的不可逆操作，口径来自 SRS FR-A11 / 4.5 / 7.7 / 10.3：

  * 有进行中订单时不允许注销（FR-A11）；
  * 注销后个人信息脱敏（昵称、头像、学号、邮箱、学院专业年级、简介、联系方式）；
  * 历史订单、评价与操作日志保留，用于纠纷追溯（7.7 / 10.3）；
  * 账号状态变成 inactive —— 这个状态本来就在 users.status 的取值里，
    FR-A09 明确写了「已注销（inactive，由注销流程产生）」，
    登录、发布、接单、私信都会被现有代码挡住，不用额外加判断。

已发布的内容一并下架：注销后账号无法再接单、私信、发货，
留着只会让人下到一个已经没人能接的单（确认订单那一步会被冻结）。
处理方式和封禁一致（见 admin_user_service._force_offline_all）。

操作人写的是用户自己，不是管理员——后台照样能查到谁在什么时候注销的。
"""

from __future__ import annotations

import secrets

from app.extensions import db
from app.models import Goods, Order, Service, Task, User
from app.services.audit_service import log_admin_action
from app.services.state_service import transition_content
from app.utils.errors import PermissionDenied, StateConflict, ValidationError

# 进行中的订单：待处理 / 进行中 / 待确认。已完成、已取消、已过期不算。
ACTIVE_ORDER_STATUSES = ("pending", "active", "confirming")

# 脱敏后统一展示的昵称
ANON_NICKNAME = "已注销用户"


def active_orders(user: User) -> list[Order]:
    """这个账号参与的进行中订单（自己发起的 + 自己是发布者的）。"""
    return (
        db.session.query(Order)
        .filter(
            (Order.initiator_id == user.id) | (Order.owner_id == user.id),
            Order.status.in_(ACTIVE_ORDER_STATUSES),
        )
        .order_by(Order.created_at.desc())
        .all()
    )


def can_deactivate(user: User) -> tuple[bool, str]:
    """能不能注销。返回 (可以?, 不能时的原因)。给页面显示提示用。"""
    if user.role != "user":
        return False, "后台账号不能自助注销，请联系管理员处理"

    orders = active_orders(user)
    if orders:
        nos = "、".join(order.order_no for order in orders[:3])
        more = f"等 {len(orders)} 笔" if len(orders) > 3 else ""
        return False, f"你还有 {len(orders)} 笔进行中的订单（{nos}{more}），请先完成或取消后再注销"
    return True, ""


def deactivate_account(user: User, password: str, student_no: str) -> None:
    """注销账号（FR-A11）。

    校验通过后：内容下架 -> 个人信息脱敏 -> 状态置 inactive -> 写审计日志。
    """
    from app.services.auth_service import hash_password, verify_password

    if not verify_password(user.password_hash, password or ""):
        raise ValidationError("登录密码不正确")
    if (student_no or "").strip().upper() != (user.student_no or "").strip().upper():
        raise ValidationError("学号与当前账号不一致")

    ok, reason = can_deactivate(user)
    if not ok:
        if user.role != "user":
            raise PermissionDenied(reason)
        raise ValidationError(reason)

    offlined = _offline_all_content(user)
    _desensitize(user)

    before = user.status
    user.status = "inactive"
    # 密码一并随机化：万一以后有人改回去，这个账号也回不来。
    user.password_hash = hash_password(secrets.token_urlsafe(24))

    log_admin_action(
        user.id,
        "user_deactivate",
        "user",
        user.id,
        {
            "from": before,
            "to": "inactive",
            "offlined": offlined,
        },
    )
    db.session.commit()


def _desensitize(user: User) -> None:
    """个人信息脱敏。

    学号不能置空——users.student_no 有唯一索引，多个注销用户都是空串会撞唯一约束。
    换成 deleted_<用户 id>：学号列有 6—20 字符的 CHECK 约束，这个长度合规，
    而且每个用户都不一样。
    """
    user.student_no = f"deleted_{user.id}"
    user.nickname = ANON_NICKNAME
    user.email = None
    user.avatar_url = None
    user.college = None
    user.major = None
    user.grade = None
    user.bio = None
    user.contact_wechat = None
    user.contact_qq = None
    user.contact_phone = None


def _offline_all_content(user: User) -> dict[str, int]:
    """把在架的内容全部下架。返回各类下架条数，写进审计日志。"""
    plans = (
        (Service, Service.user_id, ("online",), "offline"),
        (Goods, Goods.user_id, ("on_sale",), "offline"),
        (Task, Task.publisher_id, ("open", "taken", "submitted"), "cancelled"),
    )
    counts: dict[str, int] = {}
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
        done = 0
        for row in rows:
            try:
                transition_content(row, target, operator_id=user.id)
            except StateConflict:
                # 状态机不接受就跳过（比如任务已到 submitted，不能直接取消），
                # 注销本身不能因为一条内容卡住。
                continue
            done += 1
        counts[model.__name__] = done
    return counts
