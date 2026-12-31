"""悬赏任务列表、详情与发布管理。

列表页 FR-E02，详情页 FR-E03；
发布 FR-E01，取消 FR-E07；接单与提交/确认走 order_service + /api/tasks/*。
"""

from __future__ import annotations

from flask import flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.blueprints.tasks import tasks_bp
from app.extensions import db
from app.forms.content_forms import TaskForm
from app.models import Task
from app.models.base import now
from app.services import catalog_service, publish_service, upload_service
from app.services.state_service import transition_content
from app.utils.errors import BusinessError, PermissionDenied, ValidationError
from app.utils.permissions import active_required, ensure_owner
from app.utils.response import CODE_HTTP_STATUS
from app.services.listing_view import render_detail, render_list


@tasks_bp.route("/tasks", endpoint="list")
def list_tasks():
    """任务列表：分类、报酬区间、截止时间、校区筛选 + 排序 + 分页。"""
    return render_list("task")


@tasks_bp.route("/tasks/<int:task_id>", endpoint="detail")
def detail(task_id: int):
    """任务详情。"""
    return render_detail("task", task_id)


# ------------------------------------------------------------
# 发布（FR-E01）
# ------------------------------------------------------------
def _form_choices(form: TaskForm) -> None:
    form.category_id.choices = [
        (row["id"], row["name"]) for row in catalog_service.category_options("task")
    ]
    form.campus_id.choices = [(0, "请选择校区")] + [
        (row["id"], row["name"]) for row in catalog_service.campus_options()
    ]


def _parse_reward(reward_type: str, raw: str | None) -> int:
    """报酬换算成分。

    BR-11：积分只是展示标签，单位沿用“分”只是为了复用同一列，
    实际含义由 reward_type 决定；平台不设积分账户。
    """
    from app.utils.money import yuan_to_cents

    text = (raw or "").strip()
    if reward_type == "free":
        return 0
    if not text:
        raise ValidationError("现金与积分报酬必须填写金额")
    cents = yuan_to_cents(text)
    if cents <= 0:
        raise ValidationError("现金与积分报酬必须大于 0")
    return cents


def _parse_image_ids(raw: str) -> list[int]:
    if not raw:
        return []
    return [int(p) for p in raw.split(",") if p.strip().isdigit()]


@tasks_bp.route("/tasks/new", methods=["GET", "POST"])
@active_required
def publish():
    """FR-E01 发布任务。"""
    form = TaskForm()
    _form_choices(form)

    if form.validate_on_submit():
        try:
            publish_service.assert_can_publish(current_user)

            deadline = form.deadline.data
            if deadline is None or deadline <= now():
                raise ValidationError("截止时间必须晚于当前时间")

            title = (form.title.data or "").strip()
            description = (form.description.data or "").strip()
            reward_cents = _parse_reward(form.reward_type.data, form.reward.data)

            needs_review = publish_service.classify_content(title, description)

            task = Task(
                publisher_id=current_user.id,
                category_id=form.category_id.data,
                title=title,
                description=description,
                finish_standard=(form.finish_standard.data or "").strip(),
                reward_type=form.reward_type.data,
                reward_cents=reward_cents,
                deadline=deadline,
                campus_id=form.campus_id.data or None,
                location=(form.location.data or "").strip() or None,
                status=publish_service.initial_status("task", needs_review),
            )
            db.session.add(task)
            db.session.flush()
            publish_service.sync_images(
                "task", task.id, current_user.id, _parse_image_ids(form.image_ids.data)
            )
            db.session.commit()
        except BusinessError as exc:
            db.session.rollback()
            flash(exc.message, "error")
            return (
                render_template("tasks/publish.html", form=form, images=[]),
                CODE_HTTP_STATUS.get(exc.code, 400),
            )

        flash("已提交，等待管理员审核", "success")
        return redirect(url_for("users.posts"))

    return render_template("tasks/publish.html", form=form, images=[])


@tasks_bp.route("/tasks/<int:task_id>/edit", methods=["GET", "POST"])
@active_required
def edit(task_id: int):
    """编辑任务。仅发布者，且只在待审核/待接单/被驳回时可改。"""
    task = db.session.get(Task, task_id)
    if task is None or task.deleted_at is not None:
        flash("任务不存在或已删除", "error")
        return redirect(url_for("tasks.list"))

    try:
        ensure_owner(task, current_user.id)
    except PermissionDenied as exc:
        flash(exc.message, "error")
        return redirect(url_for("tasks.list"))

    if task.status not in ("pending", "open", "rejected"):
        flash("已有人接单或已结束的任务不能编辑", "error")
        return redirect(url_for("tasks.list"))

    form = TaskForm(obj=task)
    _form_choices(form)

    # 编辑页要能看到之前传的那几张图：把已绑定的图片填进表单，
    # 提交时按这份名单同步（去掉的删掉、新传的绑上）。
    images = upload_service.images_for("task", task.id)

    if request.method == "GET":
        from app.utils.money import cents_to_yuan

        form.campus_id.data = task.campus_id or 0
        form.reward.data = (
            cents_to_yuan(task.reward_cents) if task.reward_type != "free" else ""
        )
        form.image_ids.data = ",".join(str(image.id) for image in images)

    if form.validate_on_submit():
        try:
            deadline = form.deadline.data
            if deadline is None or deadline <= now():
                raise ValidationError("截止时间必须晚于当前时间")

            title = (form.title.data or "").strip()
            description = (form.description.data or "").strip()
            publish_service.classify_content(title, description)

            task.title = title
            task.category_id = form.category_id.data
            task.description = description
            task.finish_standard = (form.finish_standard.data or "").strip()
            task.reward_type = form.reward_type.data
            task.reward_cents = _parse_reward(form.reward_type.data, form.reward.data)
            task.deadline = deadline
            task.campus_id = form.campus_id.data or None
            task.location = (form.location.data or "").strip() or None

            # 已上架的任务编辑后重新进待审核（SRS 6.2）
            if task.status == "open":
                task.status = "pending"

            publish_service.sync_images(
                "task", task.id, current_user.id, _parse_image_ids(form.image_ids.data)
            )
            db.session.commit()
        except BusinessError as exc:
            db.session.rollback()
            flash(exc.message, "error")
            return render_template("tasks/publish.html", form=form, images=images, editing=task), CODE_HTTP_STATUS.get(exc.code, 400)

        flash("已保存，修改后的内容需重新审核", "success")
        return redirect(url_for("users.posts"))

    return render_template("tasks/publish.html", form=form, images=images, editing=task)


@tasks_bp.route("/tasks/<int:task_id>/cancel", methods=["POST"])
@login_required
def cancel(task_id: int):
    """FR-E07 发布者取消任务。

    只在待审核 / 待接单时允许直接取消；已接单后需要管理员介入，
    与订单中心的规则保持一致（FR-F04）。
    """
    task = db.session.get(Task, task_id)
    if task is None or task.deleted_at is not None:
        flash("任务不存在或已删除", "error")
        return redirect(url_for("tasks.list"))

    try:
        ensure_owner(task, current_user.id)
    except PermissionDenied as exc:
        flash(exc.message, "error")
        return redirect(url_for("tasks.list"))

    if task.status not in ("pending", "rejected", "open"):
        flash("已接单的任务不能直接取消，请通过订单申诉联系管理员", "error")
        return redirect(url_for("tasks.detail", task_id=task_id))

    # 待审核、被驳回、待接单都直接取消（TASK_MACHINE 允许 pending/rejected/open -> cancelled）
    transition_content(task, "cancelled", operator_id=current_user.id, action="cancel")

    db.session.commit()
    flash("任务已取消", "success")
    return redirect(url_for("tasks.detail", task_id=task_id))


@tasks_bp.route("/tasks/<int:task_id>/delete", methods=["POST"])
@login_required
def delete(task_id: int):
    """FR-E07 删除任务（软删除）。有进行中订单的不许删（BR-04）。

    任务的状态枚举里没有 deleted（见 schema.sql），所以只打 deleted_at 标记。
    """
    task = db.session.get(Task, task_id)
    if task is None or task.deleted_at is not None:
        flash("任务不存在或已删除", "error")
        return redirect(url_for("tasks.list"))

    try:
        ensure_owner(task, current_user.id)
        publish_service.assert_can_delete("task", task.id)
    except PermissionDenied as exc:
        flash(exc.message, "error")
        return redirect(url_for("users.posts"))

    task.deleted_at = now()
    db.session.commit()
    flash("已删除", "success")
    return redirect(url_for("users.posts"))
