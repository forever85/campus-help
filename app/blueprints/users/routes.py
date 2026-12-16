"""个人资料与修改密码。

FR-A07 修改密码（验证原密码，改后重新登录）。
FR-B01 资料查看与编辑在第 9 步补齐，这里先渲染占位页。
"""

from __future__ import annotations

from flask import flash, redirect, render_template, url_for
from flask_login import current_user, login_required

from app.blueprints.users import users_bp
from app.forms.auth_forms import ChangePasswordForm
from app.services import auth_service, session_service
from app.utils.errors import ValidationError


@users_bp.route("/me")
@login_required
def profile():
    """个人资料页。第 9 步扩展为完整的 FR-B 实现。"""
    return render_template("users/profile.html", form=ChangePasswordForm())


@users_bp.route("/me/password", methods=["POST"])
@login_required
def change_password():
    """FR-A07 修改密码：需验证原密码，成功后注销当前会话重新登录。"""
    form = ChangePasswordForm()
    if not form.validate_on_submit():
        flash("请检查填写内容", "error")
        return redirect(url_for("users.profile"))

    try:
        auth_service.change_password(
            current_user,
            form.old_password.data,
            form.password.data,
        )
    except ValidationError as exc:
        flash(exc.message, "error")
        return redirect(url_for("users.profile"))

    session_service.clear_password_change_required()
    session_service.clear_login()
    flash("密码已修改，请使用新密码重新登录", "success")
    return redirect(url_for("auth.login"))
