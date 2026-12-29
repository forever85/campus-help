"""个人中心：我的资料、我的发布（FR-B01、FR-B04、FR-B09）。

资料编辑、联系方式与可见性、头像上传、注销账号都在这里；
收藏、评价等其余 FR-B 功能顺延到 R2。
"""

from __future__ import annotations

from flask import flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.blueprints.users import users_bp
from app.extensions import db
from app.forms import error_text
from app.forms.auth_forms import ChangePasswordForm
from app.forms.user_forms import ContactForm, DeactivateAccountForm, ProfileForm
from app.models import Goods, Service, Task
from app.services import (
    account_service,
    auth_service,
    profile_service,
    session_service,
    upload_service,
)
from app.utils.errors import PermissionDenied, ValidationError


@users_bp.route("/me", methods=["GET", "POST"])
@login_required
def profile():
    """个人资料：查看 + 编辑（FR-B01）。

    学号不可修改，所以表单里没有这一项；昵称改动要过敏感词校验。
    """
    form = ProfileForm(
        nickname=current_user.nickname or "",
        college=current_user.college or "",
        major=current_user.major or "",
        grade=str(current_user.grade or ""),
        bio=current_user.bio or "",
    )
    # formdata=None：这个表单不在本路由提交，内容一律取自数据库，
    # 显式声明，免得它跟着本次 POST 的 request.form 走。
    contact_form = ContactForm(
        formdata=None,
        contact_wechat=current_user.contact_wechat or "",
        contact_qq=current_user.contact_qq or "",
        contact_phone=current_user.contact_phone or "",
        contact_visibility=current_user.contact_visibility or "after_order",
    )

    if request.method == "POST":
        if form.validate_on_submit():
            try:
                profile_service.update_profile(
                    current_user,
                    nickname=form.nickname.data,
                    college=form.college.data,
                    major=form.major.data,
                    grade=form.grade.data,
                    bio=form.bio.data,
                )
            except ValidationError as exc:
                flash(exc.message, "error")
            else:
                flash("资料已保存", "success")
                return redirect(url_for("users.profile"))
        # 校验没过：带着表单自己的提示重新渲染，别把用户填的东西清空
        return render_template(
            "users/profile.html",
            form=form,
            password_form=ChangePasswordForm(),
            contact_form=contact_form,
        )

    return render_template(
        "users/profile.html",
        form=form,
        password_form=ChangePasswordForm(),
        contact_form=contact_form,
    )


@users_bp.route("/me/contact", methods=["POST"])
@login_required
def update_contact():
    """保存联系方式与可见性（FR-B09）。"""
    form = ContactForm()
    if not form.validate_on_submit():
        flash(error_text(form), "error")
        return redirect(url_for("users.profile"))

    try:
        profile_service.update_contact(
            current_user,
            contact_wechat=form.contact_wechat.data,
            contact_qq=form.contact_qq.data,
            contact_phone=form.contact_phone.data,
            contact_visibility=form.contact_visibility.data,
        )
    except ValidationError as exc:
        flash(exc.message, "error")
        return redirect(url_for("users.profile"))

    flash("联系方式已保存", "success")
    return redirect(url_for("users.profile"))


@users_bp.route("/me/avatar", methods=["POST"])
@login_required
def upload_avatar():
    """上传头像（FR-B02）。

    走 upload_service：魔数校验真实类型、≤2MB、正方形裁剪、UUID 文件名。
    """
    file_storage = request.files.get("file") or request.files.get("avatar")
    if file_storage is None or not file_storage.filename:
        flash("请选择要上传的头像", "error")
        return redirect(url_for("users.profile"))

    try:
        saved = upload_service.save_image(
            file_storage,
            user_id=current_user.id,
            target_type="user",
            kind="avatar",
        )
    except ValidationError as exc:
        flash(exc.message, "error")
        return redirect(url_for("users.profile"))

    profile_service.set_avatar(current_user, saved.url)
    flash("头像已更新", "success")
    return redirect(url_for("users.profile"))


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


@users_bp.route("/me/deactivate", methods=["GET", "POST"])
@login_required
def deactivate():
    """注销账号（FR-A11）。

    不可逆操作，所以单独一个页面：先讲清楚后果，再用密码 + 学号两道确认。
    """
    form = DeactivateAccountForm()

    if request.method == "POST":
        if not form.validate_on_submit():
            flash(error_text(form), "error")
            return render_template("users/deactivate.html", form=form)

        try:
            account_service.deactivate_account(
                current_user,
                form.password.data,
                form.student_no.data,
            )
        except PermissionDenied as exc:
            flash(exc.message, "error")
            return redirect(url_for("users.profile"))
        except ValidationError as exc:
            flash(exc.message, "error")
            return render_template("users/deactivate.html", form=form)

        # 注销完立刻踢出会话，别让人还挂着已登录的页面
        session_service.clear_login()
        flash("账号已注销，个人信息已脱敏，历史订单保留用于纠纷追溯", "success")
        return redirect(url_for("main.index"))

    return render_template("users/deactivate.html", form=form)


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
