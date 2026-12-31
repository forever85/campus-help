"""技能服务列表、详情与发布管理。

列表页 FR-C04，详情页 FR-C05；
发布 FR-C02，编辑/下架/删除 FR-C03；预约在第 6 步接订单中心。
"""

from __future__ import annotations

from flask import flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.blueprints.services import services_bp
from app.extensions import db
from app.forms.content_forms import ServiceForm
from app.models import Service
from app.services import catalog_service, publish_service, upload_service
from app.services.state_service import transition_content
from app.utils.errors import BusinessError, PermissionDenied, ValidationError
from app.utils.permissions import active_required, ensure_owner
from app.utils.response import CODE_HTTP_STATUS, ok
from app.services.listing_view import render_detail, render_list


@services_bp.route("/services", endpoint="list")
def list_services():
    """服务列表：分类、校区、价格类型、价格区间、服务方式筛选 + 排序 + 分页。"""
    return render_list("service")


@services_bp.route("/services/<int:service_id>", endpoint="detail")
def detail(service_id: int):
    """服务详情。"""
    return render_detail("service", service_id)


# ------------------------------------------------------------
# 发布与编辑
# ------------------------------------------------------------
def _form_choices(form: ServiceForm) -> None:
    """把分类与校区选项灌进表单。"""
    form.category_id.choices = [
        (row["id"], row["name"]) for row in catalog_service.category_options("service")
    ]
    form.campus_id.choices = [(0, "请选择校区")] + [
        (row["id"], row["name"]) for row in catalog_service.campus_options()
    ]


def _parse_image_ids(raw: str) -> list[int]:
    if not raw:
        return []
    result = []
    for piece in raw.split(","):
        piece = piece.strip()
        if not piece:
            continue
        try:
            result.append(int(piece))
        except ValueError:
            continue
    return result


def _apply_form(form: ServiceForm, service: Service | None = None) -> Service:
    """把表单内容写进 Service 对象，并做条件校验与敏感词检测。

    只改内存里的对象，不提交——提交由调用方决定。
    """
    from app.utils.money import parse_price_input

    service_mode = form.service_mode.data
    campus_id = form.campus_id.data or None
    location = (form.location.data or "").strip() or None

    # 线下服务必须选择校区并填写具体地点（FR-C02）
    if service_mode in ("offline", "both"):
        if not campus_id:
            raise ValidationError("线下服务必须选择校区")
        if not location:
            raise ValidationError("线下服务必须填写具体地点")

    price_type = form.price_type.data
    price_cents = 0
    if price_type == "fixed":
        price_cents = parse_price_input(form.price.data)[1]
        if price_cents <= 0:
            raise ValidationError("一口价必须大于 0")
    else:
        price_cents = 0

    title = (form.title.data or "").strip()
    description = (form.description.data or "").strip()
    tags = (form.tags.data or "").strip()

    # 敏感词检测（FR-D10 / FR-I07）：block 级拦截，review 级转人工审核
    needs_review = publish_service.classify_content(title, description, tags)

    if service is None:
        service = Service(
            user_id=current_user.id,
            status=publish_service.initial_status("service", needs_review),
        )
        db.session.add(service)

    service.category_id = form.category_id.data
    service.title = title
    service.description = description
    service.price_type = price_type
    service.price_cents = price_cents
    service.service_mode = service_mode
    service.campus_id = campus_id
    service.location = location
    service.available_time = (form.available_time.data or "").strip()
    service.tags = tags or None

    # 已上架的内容编辑后要重新进待审核（SRS 6.2）
    if service.status == "online":
        service.status = "pending"

    return service


@services_bp.route("/services/new", methods=["GET", "POST"])
@active_required
def publish():
    """FR-C02 发布服务。"""
    form = ServiceForm()
    _form_choices(form)

    if form.validate_on_submit():
        try:
            publish_service.assert_can_publish(current_user)
            service = _apply_form(form)
            db.session.flush()
            publish_service.sync_images(
                "service", service.id, current_user.id, _parse_image_ids(form.image_ids.data)
            )
            db.session.commit()
        except BusinessError as exc:
            db.session.rollback()
            flash(exc.message, "error")
            return (
                render_template("services/publish.html", form=form, images=[]),
                CODE_HTTP_STATUS.get(exc.code, 400),
            )

        flash("已提交，等待管理员审核", "success")
        return redirect(url_for("users.posts"))

    return render_template("services/publish.html", form=form, images=[])


@services_bp.route("/services/<int:service_id>/edit", methods=["GET", "POST"])
@active_required
def edit(service_id: int):
    """FR-C03 编辑服务。仅发布者本人可操作。"""
    service = db.session.get(Service, service_id)
    if service is None or service.deleted_at is not None:
        flash("服务不存在或已删除", "error")
        return redirect(url_for("services.list"))

    try:
        ensure_owner(service, current_user.id)
    except PermissionDenied as exc:
        flash(exc.message, "error")
        return redirect(url_for("services.list"))

    if service.status not in ("pending", "online", "rejected"):
        flash("当前状态不能编辑", "error")
        return redirect(url_for("services.list"))

    form = ServiceForm(obj=service)
    _form_choices(form)

    # 编辑页要能看到之前传的那几张图：把已绑定的图片填进表单，
    # 提交时按这份名单同步（去掉的删掉、新传的绑上）。
    images = upload_service.images_for("service", service.id)

    if request.method == "GET":
        from app.utils.money import cents_to_yuan

        form.campus_id.data = service.campus_id or 0
        form.price.data = (
            cents_to_yuan(service.price_cents) if service.price_type == "fixed" else ""
        )
        form.image_ids.data = ",".join(str(image.id) for image in images)

    if form.validate_on_submit():
        try:
            service = _apply_form(form, service)
            publish_service.sync_images(
                "service", service.id, current_user.id, _parse_image_ids(form.image_ids.data)
            )
            db.session.commit()
        except ValidationError as exc:
            db.session.rollback()
            flash(exc.message, "error")
            return render_template("services/publish.html", form=form, images=images), 400

        flash("已保存，修改后的内容需重新审核", "success")
        return redirect(url_for("users.posts"))

    return render_template("services/publish.html", form=form, images=images, editing=service)


@services_bp.route("/services/<int:service_id>/offline", methods=["POST"])
@login_required
def offline(service_id: int):
    """FR-C03 下架服务。下架后前台不可见。"""
    service = db.session.get(Service, service_id)
    if service is None or service.deleted_at is not None:
        flash("服务不存在或已删除", "error")
        return redirect(url_for("services.list"))

    try:
        ensure_owner(service, current_user.id)
    except PermissionDenied as exc:
        flash(exc.message, "error")
        return redirect(url_for("services.list"))

    if service.status != "online":
        flash("只有已上架的服务才能下架", "error")
        return redirect(url_for("services.list"))

    transition_content(service, "offline", operator_id=current_user.id, action="offline")
    db.session.commit()
    flash("已下架", "success")
    return redirect(url_for("users.posts"))


@services_bp.route("/services/<int:service_id>/resubmit", methods=["POST"])
@active_required
def resubmit(service_id: int):
    """FR-C03 重新提交审核（被驳回或已下架的内容）。"""
    service = db.session.get(Service, service_id)
    if service is None or service.deleted_at is not None:
        flash("服务不存在或已删除", "error")
        return redirect(url_for("services.list"))

    try:
        ensure_owner(service, current_user.id)
    except PermissionDenied as exc:
        flash(exc.message, "error")
        return redirect(url_for("services.list"))

    if service.status not in ("rejected", "offline"):
        flash("当前状态不需要重新提交", "error")
        return redirect(url_for("users.posts"))

    transition_content(service, "pending", operator_id=current_user.id, action="resubmit")
    db.session.commit()
    flash("已重新提交，等待审核", "success")
    return redirect(url_for("users.posts"))


@services_bp.route("/services/<int:service_id>/delete", methods=["POST"])
@login_required
def delete(service_id: int):
    """FR-C03 删除服务（软删除）。有进行中订单的不许删（BR-04）。"""
    service = db.session.get(Service, service_id)
    if service is None or service.deleted_at is not None:
        flash("服务不存在或已删除", "error")
        return redirect(url_for("services.list"))

    try:
        ensure_owner(service, current_user.id)
        publish_service.assert_can_delete("service", service.id)
    except PermissionDenied as exc:
        flash(exc.message, "error")
        return redirect(url_for("users.posts"))

    transition_content(service, "deleted", operator_id=current_user.id, action="delete")
    db.session.commit()
    flash("已删除", "success")
    return redirect(url_for("users.posts"))
