"""注册、登录与登录安全（FR-A01 / A02 / A07 / A08 / A09）。

登录安全口径（FR-A08），判定依据是 login_attempts 表：
  * 账号锁定：同一账号最近 15 分钟内失败次数 >= 5，锁定 15 分钟；
  * IP 限流：同一 IP 最近 1 分钟内请求次数 > 10。
两者独立计数，互不影响。
"""

from __future__ import annotations

from datetime import timedelta
from typing import Optional

from sqlalchemy import func, or_

from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import db
from app.models import LoginAttempt, User
from app.models.base import now
from app.services import sensitive_service
from app.utils.errors import PermissionDenied, ValidationError
from app.utils.validators import validate_email

# FR-A08
LOCK_THRESHOLD = 5
LOCK_MINUTES = 15
IP_LIMIT_PER_MINUTE = 10

# seed.sql 里种子管理员的初始密码。用它登录即视为“首次登录”，
# 后台会强制要求先改密码（FR-K01）。
SEED_ADMIN_PASSWORD = "Admin@123456"


class AuthFailed(Exception):
    """登录失败。提示文案对外统一为“账号或密码错误”。"""


# ------------------------------------------------------------
# 密码
# ------------------------------------------------------------
def hash_password(password: str) -> str:
    """生成密码哈希。数据库只存哈希，不存明文、不存可逆密文。"""
    return generate_password_hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    return check_password_hash(password_hash, password)


def is_seed_password(password: str) -> bool:
    """用户是不是还在用种子初始密码（FR-K01 的判定依据）。"""
    return password == SEED_ADMIN_PASSWORD


# ------------------------------------------------------------
# 注册（FR-A01）
# ------------------------------------------------------------
def student_no_exists(student_no: str) -> bool:
    """学号是否已注册。数据库索引是 NOCASE，比较时也要忽略大小写。"""
    return (
        db.session.query(User)
        .filter(func.lower(User.student_no) == student_no.lower())
        .first()
        is not None
    )


def email_exists(email: str) -> bool:
    return (
        db.session.query(User)
        .filter(func.lower(User.email) == email.lower())
        .first()
        is not None
    )


def register_user(
    student_no: str,
    nickname: str,
    password: str,
    email: Optional[str] = None,
) -> User:
    """创建用户。

    学号唯一、昵称不含敏感词；重复学号返回“该学号已注册”。
    邮箱格式在这里统一校验并规范化（去空格、转小写），
    所有创建用户的入口都覆盖得到，不只注册表单。
    """
    if student_no_exists(student_no):
        raise ValidationError("该学号已注册")
    email = validate_email(email)
    if email:
        email = email.lower()
    if email and email_exists(email):
        raise ValidationError("该邮箱已被使用")

    sensitive_service.assert_clean(nickname, "昵称")

    user = User(
        student_no=student_no,
        nickname=nickname,
        email=email,
        password_hash=hash_password(password),
        role="user",
        status="active",
        credit_score=100,
    )
    db.session.add(user)
    db.session.commit()
    return user


# ------------------------------------------------------------
# 登录（FR-A02 / A09）
# ------------------------------------------------------------
def find_by_identifier(identifier: str) -> Optional[User]:
    """按学号或邮箱找用户。"""
    key = identifier.strip().lower()
    return (
        db.session.query(User)
        .filter(
            or_(
                func.lower(User.student_no) == key,
                func.lower(User.email) == key,
            )
        )
        .first()
    )


def authenticate(identifier: str, password: str) -> User:
    """校验账号密码。

    失败一律抛 AuthFailed，文案统一为“账号或密码错误”，不暴露账号是否存在。
    """
    user = find_by_identifier(identifier)
    if user is None or not verify_password(user.password_hash, password):
        raise AuthFailed("账号或密码错误")

    # 密码正确后才提示封禁/注销——不构成账号枚举
    if user.status == "banned":
        raise AuthFailed("账号已被封禁，请联系管理员")
    if user.status == "inactive":
        raise AuthFailed("账号已注销")
    return user


def touch_login(user: User) -> None:
    """记录最近登录时间。"""
    user.last_login_at = now()
    db.session.commit()


# ------------------------------------------------------------
# 登录安全（FR-A08）
# ------------------------------------------------------------
def recent_failures(identifier: str, minutes: int = LOCK_MINUTES) -> int:
    """该账号**连续**失败次数（最近 N 分钟内，且在最近一次成功之后）。

    FR-A08 说的是“连续 5 次失败”——中间只要成功过一次，计数就重新开始。
    """
    since = now() - timedelta(minutes=minutes)
    key = identifier.lower()

    last_success = (
        db.session.query(LoginAttempt)
        .filter(
            LoginAttempt.identifier == key,
            LoginAttempt.success == 1,
            LoginAttempt.created_at >= since,
        )
        .order_by(LoginAttempt.created_at.desc())
        .first()
    )

    query = db.session.query(LoginAttempt).filter(
        LoginAttempt.identifier == key,
        LoginAttempt.success == 0,
        LoginAttempt.created_at >= since,
    )
    if last_success is not None:
        query = query.filter(LoginAttempt.created_at > last_success.created_at)
    return query.count()


def account_locked(identifier: str) -> bool:
    """账号是否已被锁定（最近 15 分钟连续失败 >= 5 次）。"""
    return recent_failures(identifier) >= LOCK_THRESHOLD


def lock_remaining_seconds(identifier: str) -> int:
    """锁定还剩多少秒。

    锁定期间不再记录失败（见 app/blueprints/auth/routes.py），
    所以触发锁定的那次失败时间不会变，锁定到点自动解除。
    """
    since = now() - timedelta(minutes=LOCK_MINUTES)
    key = identifier.lower()

    last_success = (
        db.session.query(LoginAttempt)
        .filter(
            LoginAttempt.identifier == key,
            LoginAttempt.success == 1,
            LoginAttempt.created_at >= since,
        )
        .order_by(LoginAttempt.created_at.desc())
        .first()
    )

    query = db.session.query(LoginAttempt).filter(
        LoginAttempt.identifier == key,
        LoginAttempt.success == 0,
        LoginAttempt.created_at >= since,
    )
    if last_success is not None:
        query = query.filter(LoginAttempt.created_at > last_success.created_at)

    attempts = query.order_by(LoginAttempt.created_at.desc()).all()
    if len(attempts) < LOCK_THRESHOLD:
        return 0

    trigger = attempts[LOCK_THRESHOLD - 1]  # 触发锁定的那次失败
    created = trigger.created_at
    if isinstance(created, str):
        from app.models.base import from_str

        created = from_str(created)
    if created is None:
        return 0
    unlock_at = created + timedelta(minutes=LOCK_MINUTES)
    return max(int((unlock_at - now()).total_seconds()), 0)


def ip_requests_in_last_minute(ip: str) -> int:
    """该 IP 最近 1 分钟内的登录请求次数。"""
    since = now() - timedelta(minutes=1)
    return (
        db.session.query(LoginAttempt)
        .filter(LoginAttempt.ip == ip, LoginAttempt.created_at >= since)
        .count()
    )


def ip_rate_limited(ip: str) -> bool:
    """IP 是否触发限流。已有 10 次记录时，本次（第 11 次）应被拒。"""
    return ip_requests_in_last_minute(ip) >= IP_LIMIT_PER_MINUTE


def record_attempt(
    identifier: str,
    ip: str,
    success: bool,
    user_agent: Optional[str] = None,
) -> None:
    """记录一次登录尝试（成功与失败都记）。"""
    db.session.add(
        LoginAttempt(
            identifier=(identifier or "").strip().lower(),
            ip=ip,
            success=1 if success else 0,
            user_agent=(user_agent or "")[:255] or None,
        )
    )
    db.session.commit()


# ------------------------------------------------------------
# 修改密码（FR-A07）
# ------------------------------------------------------------
def change_password(user: User, old_password: str, new_password: str) -> None:
    """修改密码，需验证原密码。修改后要求重新登录。"""
    if not verify_password(user.password_hash, old_password):
        raise ValidationError("原密码不正确")
    user.password_hash = hash_password(new_password)
    db.session.commit()


# ------------------------------------------------------------
# 账号状态（FR-A09）
# ------------------------------------------------------------
def can_login(user: User) -> bool:
    """封禁与已注销不能登录；禁言可以登录，只是受限。"""
    return user.status in ("active", "muted")


def assert_not_muted(user: User, action: str = "该操作") -> None:
    """禁言用户不能发布、接单、私信（FR-A09 / BR-01）。"""
    if user.status == "muted":
        raise PermissionDenied("账号处于禁言状态，暂时不能" + action)
    if user.status == "banned":
        raise PermissionDenied("账号已被封禁，暂时不能" + action)
