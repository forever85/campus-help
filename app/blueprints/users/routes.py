"""个人中心：我的资料、我的发布（FR-B04）。

第 9 步会补齐完整的 FR-B（头像、联系方式、收藏、评价等），
这里先把"发布后去哪看"这条链路做通：发布成功跳转到「我的发布」，
按服务/商品/任务分组展示，含审核状态、驳回理由与可执行操作。
"""

from __future__ import annotations

from flask import flash, redirect, render_template, url_for
from flask_login import current_user, login_required

from app.blueprints.users import users_bp
from app.extensions import db
from app.forms import error_text
from app.forms.auth_forms import ChangePasswordForm
from app.models import Goods, Service, Task
from app.services import auth_service, session_service
from app.utils.errors import ValidationError


@users_bp.route("/me")
@login_required
def profile():
    """个人资料页。第 9 步扩展为完整的 FR-B 实现。"""
    return render_template("users/profile.html", form=ChangePasswordForm())


@users_bp.route("/me/posts")
@login_required
def posts():
    """我的发布（FR-B04）：按服务、商品、任务分组。"""
    services = (
        db.session.query(Service)
        .filter(Service.user_id == current_user.id, Service.deleted_at.is_(None))
        .order_by(Service.created_at.desc())
        .all()
    )
    goods = (
        db.session.query(Goods)
        .filter(Goods.user_id == current_user.id, Goods.deleted_at.is_(None))
        .order_by(Goods.created_at.desc())
        .all()
    )
    tasks = (
        db.session.query(Task)
        .filter(Task.publisher_id == current_user.id, Task.deleted_at.is_(None))
        .order_by(Task.created_at.desc())
        .all()
    )

    return render_template(
        "users/posts.html",
        services=services,
        goods=goods,
        tasks=tasks,
        status_labels=STATUS_LABELS,
        kinds=KINDS,
    )


STATUS_LABELS = {
    "pending": "待审核",
    "online": "已上架",
    "on_sale": "在售",
    "reserved": "已预订",
    "sold": "已售出",
    "open": "待接单",
    "taken": "进行中",
    "submitted": "待确认",
    "completed": "已完成",
    "offline": "已下架",
    "rejected": "已驳回",
    "cancelled": "已取消",
    "expired": "已过期",
    "deleted": "已删除",
}

# 各类内容的路由前缀，模板里拼链接用
KINDS = {
    "service": {"prefix": "services", "label": "技能服务"},
    "goods": {"prefix": "goods", "label": "二手集市"},
    "task": {"prefix": "tasks", "label": "悬赏任务"},
}


@users_bp.route("/me/password", methods=["POST"])
@login_required
def change_password():
    """FR-A07 修改密码：需验证原密码，成功后注销当前会话重新登录。"""
    form = ChangePasswordForm()
    if not form.validate_on_submit():
        # 原来只提示"请检查填写内容"，用户不知道是原密码填错、
        # 新密码太短还是两次不一致——把表单自己的提示原样带出来。
        flash(error_text(form), "error")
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
