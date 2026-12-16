"""权限与账号状态校验。

SRS 4.4 数据可见性规则、FR-A09 账号状态、BR-01 账号状态优先。

约定：
  * /api/* 请求缺权限时返回 401/403 JSON；
  * 页面路由缺权限时跳登录页或回 403 页面；
  * 装饰器只做“入口拦截”，对象归属校验（是不是我的内容）在各模块的
    服务层里做，不要放到这里。
"""

from __future__ import annotations

from functools import wraps

from flask import abort, current_app, request
from flask_login import current_user

from app.utils.errors import AuthRequired, PermissionDenied
from app.utils.response import fail


def _is_api_request() -> bool:
    return request.path.startswith("/api/")


def login_required(view):
    """要求已登录。"""

    @wraps(view)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated:
            if _is_api_request():
                return fail(AuthRequired.code, AuthRequired.message)
            return current_app.login_manager.unauthorized()
        return view(*args, **kwargs)

    return wrapper


def active_required(view):
    """要求账号状态为“正常”。

    禁言（muted）用户不能发布、接单、私信（FR-A09 / BR-01）；
    封禁（banned）与已注销（inactive）用户连登录都不允许。
    """

    @wraps(view)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated:
            if _is_api_request():
                return fail(AuthRequired.code, AuthRequired.message)
            return current_app.login_manager.unauthorized()
        if not current_user.can_publish:
            message = "账号已被封禁，无法执行该操作" if current_user.status == "banned" else "账号处于禁言状态，无法执行该操作"
            if _is_api_request():
                return fail(PermissionDenied.code, message)
            abort(403, description=message)
        return view(*args, **kwargs)

    return wrapper


def admin_required(view):
    """要求管理员角色（role='admin'）。"""

    @wraps(view)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated:
            if _is_api_request():
                return fail(AuthRequired.code, AuthRequired.message)
            return current_app.login_manager.unauthorized()
        if not current_user.is_admin:
            if _is_api_request():
                return fail(PermissionDenied.code, PermissionDenied.message)
            abort(403)
        return view(*args, **kwargs)

    return wrapper


def staff_required(view):
    """要求后台角色：admin / auditor / support（Q15）。"""

    @wraps(view)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated:
            if _is_api_request():
                return fail(AuthRequired.code, AuthRequired.message)
            return current_app.login_manager.unauthorized()
        if not current_user.is_staff:
            if _is_api_request():
                return fail(PermissionDenied.code, PermissionDenied.message)
            abort(403)
        return view(*args, **kwargs)

    return wrapper


def ensure_owner(obj, user_id: int, message: str = "只能操作自己发布的内容") -> None:
    """对象归属校验。BR-04：只有发布者可编辑/下架。"""
    owner_id = getattr(obj, "user_id", None)
    if owner_id is None:
        owner_id = getattr(obj, "publisher_id", None)
    if owner_id != user_id:
        raise PermissionDenied(message)


def ensure_not_blocked(user_id: int, peer_id: int) -> None:
    """拉黑互斥校验（FR-G / BR-07 延伸）。"""
    from app.models.user import UserBlock

    blocked = UserBlock.query.filter(
        (UserBlock.user_id == user_id)
        & (UserBlock.blocked_user_id == peer_id)
        | (UserBlock.user_id == peer_id)
        & (UserBlock.blocked_user_id == user_id)
    ).first()
    if blocked:
        raise PermissionDenied("与对方存在拉黑关系，操作无法进行")
