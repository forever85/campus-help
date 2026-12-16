"""注册 / 登录 / 退出。

FR-A01 学号注册、FR-A02 登录、FR-A03 退出、FR-A04 会话、FR-A08 登录安全。
"""

from __future__ import annotations

from flask import flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.blueprints.auth import auth_bp
from app.forms.auth_forms import LoginForm, RegisterForm
from app.services import auth_service, session_service
from app.services.auth_service import AuthFailed
from app.utils.errors import ValidationError


def _safe_next(target: str | None) -> str:
    """只允许站内相对路径跳转，防止开放重定向。"""
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return url_for("main.index")


def _client_ip() -> str:
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.remote_addr or "0.0.0.0"


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    """FR-A01 学号注册。注册成功自动登录并跳转首页。"""
    if current_user.is_authenticated:
        return redirect(url_for("main.index"))

    form = RegisterForm()
    error = None
    if form.validate_on_submit():
        ip = _client_ip()
        if auth_service.ip_rate_limited(ip):
            error = "操作太频繁，请稍后再试"
        else:
            try:
                user = auth_service.register_user(
                    student_no=form.student_no.data.strip(),
                    nickname=form.nickname.data.strip(),
                    password=form.password.data,
                    email=(form.email.data or "").strip() or None,
                )
            except ValidationError as exc:
                error = exc.message
            else:
                session_service.mark_login(user, remember=False)
                flash("注册成功，已自动登录", "success")
                return redirect(url_for("main.index"))

    return render_template("auth/register.html", form=form, error=error), (
        429 if error and "频繁" in error else 200
    )


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """FR-A02 登录：学号或邮箱 + 密码。"""
    if current_user.is_authenticated:
        return redirect(url_for("main.index"))

    form = LoginForm()
    error = None
    status = 200
    if form.validate_on_submit():
        identifier = form.identifier.data.strip()
        ip = _client_ip()
        user_agent = request.headers.get("User-Agent", "")

        # IP 限流与账号锁定各自独立计数（FR-A08）
        if auth_service.ip_rate_limited(ip):
            error = "操作太频繁，请稍后再试"
            status = 429
        elif auth_service.account_locked(identifier):
            minutes = max(auth_service.lock_remaining_seconds(identifier) // 60 + 1, 1)
            error = f"账号已锁定，请 {minutes} 分钟后再试"
            status = 429
        else:
            try:
                user = auth_service.authenticate(identifier, form.password.data)
            except AuthFailed as exc:
                auth_service.record_attempt(identifier, ip, False, user_agent)
                error = str(exc)
                status = 401
            else:
                auth_service.record_attempt(identifier, ip, True, user_agent)
                auth_service.touch_login(user)
                session_service.mark_login(user, remember=bool(form.remember.data))

                # FR-K01：管理员还在用种子初始密码，强制先改密码
                if auth_service.is_seed_password(form.password.data):
                    session_service.mark_password_change_required()
                    flash("首次登录请先修改初始密码", "warning")
                    return redirect(url_for("users.profile"))

                flash("登录成功", "success")
                return redirect(_safe_next(request.args.get("next")))

    return render_template("auth/login.html", form=form, error=error), status


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    """FR-A03 退出：清除服务端会话与“记住我”令牌。"""
    session_service.clear_login()
    flash("已退出登录", "success")
    return redirect(url_for("main.index"))
