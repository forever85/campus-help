"""登录会话（FR-A04）。

口径：普通会话 2 小时，勾选“记住我”为 7 天，两者均为**滑动过期**
（每次有效请求重新计时），同时有**绝对上限**（2 小时 / 7 天），到点即失效。

实现要点：
  * session 里记 abs_exp（绝对到期时间戳）与 sliding_ttl（滑动窗口秒数）；
  * 每次请求前比对 abs_exp，超时强制登出；
  * 通过动态设置 app.permanent_session_lifetime，让会话 cookie 的有效期
    跟着滑动窗口走（Flask 的 SESSION_REFRESH_EACH_REQUEST 会刷新 cookie）。
"""

from __future__ import annotations

import time
from datetime import timedelta

from flask import current_app, flash, session
from flask_login import current_user, login_user, logout_user

# FR-A04：普通会话 2 小时
LOGIN_TTL = 2 * 60 * 60
# FR-A04：记住我 7 天
REMEMBER_TTL = 7 * 24 * 60 * 60

ABS_EXP = "auth_abs_exp"
SLIDING_TTL = "auth_sliding_ttl"
LOGIN_AT = "auth_login_at"


def mark_login(user, remember: bool = False) -> None:
    """登录成功后调用：建立会话并设置滑动窗口与绝对上限。"""
    ttl = REMEMBER_TTL if remember else LOGIN_TTL
    session.permanent = True
    session[ABS_EXP] = int(time.time()) + ttl
    session[SLIDING_TTL] = ttl
    session[LOGIN_AT] = int(time.time())
    # 立刻把 cookie 有效期对齐到滑动窗口，否则本次响应的会话 cookie
    # 还会用配置里的默认值（2 小时），记住我就只生效 2 小时。
    current_app.permanent_session_lifetime = timedelta(seconds=ttl)
    login_user(user, remember=remember)


def clear_login() -> None:
    """清除会话与“记住我”令牌（FR-A03）。

    顺序有讲究：先清 session，再 logout_user()。
    logout_user() 会写 session["_remember"]="clear" 让 Flask-Login 在响应里
    删掉 remember cookie；如果先 logout_user() 再 session.clear()，
    这个标记会被抹掉，remember cookie 就留在浏览器里了。
    """
    session.clear()
    logout_user()


def enforce_lifetime() -> bool:
    """请求前置校验：会话到期则强制登出。

    返回 True 表示会话仍然有效。
    """
    abs_exp = session.get(ABS_EXP)
    if abs_exp is None:
        return True

    if int(time.time()) >= int(abs_exp):
        clear_login()
        flash("登录已过期，请重新登录", "warning")
        return False

    # 滑动续期：刷新 cookie 有效期，绝对上限不变
    sliding = int(session.get(SLIDING_TTL, LOGIN_TTL))
    current_app.permanent_session_lifetime = timedelta(seconds=sliding)
    return True


def is_remembered() -> bool:
    """当前会话是不是“记住我”。"""
    return int(session.get(SLIDING_TTL, LOGIN_TTL)) >= REMEMBER_TTL


def remaining_seconds() -> int:
    """剩余有效秒数。"""
    abs_exp = session.get(ABS_EXP)
    if abs_exp is None:
        return 0
    return max(int(abs_exp) - int(time.time()), 0)


def require_login() -> bool:
    """未登录时提示并返回 False。"""
    if current_user.is_authenticated:
        return True
    flash("请先登录", "warning")
    return False
