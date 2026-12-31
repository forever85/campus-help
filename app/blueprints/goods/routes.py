"""二手商品列表、详情与发布管理。

列表页 FR-D03，详情页 FR-D04；
发布 FR-D01，编辑/下架/删除 FR-D02；下单走 order_service（已在订单中心）。
"""

from __future__ import annotations

from flask import flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.blueprints.goods import goods_bp
from app.extensions import db
from app.forms.content_forms import GoodsForm
from app.models import Goods
from app.services import catalog_service, publish_service, upload_service
from app.services.state_service import transition_content
from app.utils.errors import BusinessError, PermissionDenied, ValidationError
from app.utils.permissions import active_required, ensure_owner
from app.utils.response import CODE_HTTP_STATUS
from app.services.listing_view import render_detail, render_list


@goods_bp.route("/goods", endpoint="list")
def list_goods():
    """商品列表：出售/求购切换、分类、成色、价格区间、校区筛选 + 排序 + 分页。"""
    return render_list("goods")


@goods_bp.route("/goods/<int:goods_id>", endpoint="detail")
def detail(goods_id: int):
    """商品详情。"""
    return render_detail("goods", goods_id)


# ------------------------------------------------------------
# 发布与编辑
# ------------------------------------------------------------
def _form_choices(form: GoodsForm) -> None:
    form.category_id.choices = [
        (row["id"], row["name"]) for row in catalog_service.category_options("goods")
    ]
    form.campus_id.choices = [(0, "请选择校区")] + [
        (row["id"], row["name"]) for row in catalog_service.campus_options()
    ]


def _apply_form(form: GoodsForm, goods: Goods | None = None) -> Goods:
    from app.utils.money import parse_price_input

    title = (form.title.data or "").strip()
    description = (form.description.data or "").strip()

    price_cents = parse_price_input(form.price.data)[1]
    if price_cents < 0:
        raise ValidationError("价格不能为负数")
    if price_cents > 99999 * 100:
        raise ValidationError("价格最高 99999 元")

    original_cents = None
    if (form.original_price.data or "").strip():
        original_cents = parse_price_input(form.original_price.data)[1]
        if original_cents < price_cents:
            raise ValidationError("原价不能低于售价")

    needs_review = publish_service.classify_content(title, description)

    if goods is None:
        goods = Goods(
            user_id=current_user.id,
            status=publish_service.initial_status("goods", needs_review),
        )
        db.session.add(goods)

    goods.trade_type = form.trade_type.data
    goods.category_id = form.category_id.data
    goods.title = title
    goods.description = description
    goods.price_cents = price_cents
    goods.original_price_cents = original_cents
    goods.condition = form.condition.data
    goods.trade_method = form.trade_method.data
    goods.campus_id = form.campus_id.data or None
    goods.location = (form.location.data or "").strip() or None

    # 已上架的商品编辑后重新进待审核（SRS 6.2）
    if goods.status == "on_sale":
        goods.status = "pending"

    return goods


def _parse_image_ids(raw: str) -> list[int]:
    if not raw:
        return []
    result = []
    for piece in raw.split(","):
        piece = piece.strip()
        if piece and piece.isdigit():
            result.append(int(piece))
    return result


@goods_bp.route("/goods/new", methods=["GET", "POST"])
@active_required
def publish():
    """FR-D01 发布出售/求购。"""
    form = GoodsForm()
    _form_choices(form)

    if form.validate_on_submit():
        try:
            publish_service.assert_can_publish(current_user)
            goods = _apply_form(form)
            db.session.flush()
            publish_service.sync_images(
                "goods", goods.id, current_user.id, _parse_image_ids(form.image_ids.data)
            )
            db.session.commit()
        except BusinessError as exc:
            db.session.rollback()
            flash(exc.message, "error")
            return (
                render_template("goods/publish.html", form=form, images=[]),
                CODE_HTTP_STATUS.get(exc.code, 400),
            )

        flash("已提交，等待管理员审核", "success")
        return redirect(url_for("users.posts"))

    return render_template("goods/publish.html", form=form, images=[])


@goods_bp.route("/goods/<int:goods_id>/edit", methods=["GET", "POST"])
@active_required
def edit(goods_id: int):
    """FR-D02 编辑商品。仅发布者本人可操作。"""
    goods = db.session.get(Goods, goods_id)
    if goods is None or goods.deleted_at is not None:
        flash("商品不存在或已删除", "error")
        return redirect(url_for("goods.list"))

    try:
        ensure_owner(goods, current_user.id)
    except PermissionDenied as exc:
        flash(exc.message, "error")
        return redirect(url_for("goods.list"))

    # 已预订或交易中的商品不可编辑价格与关键描述（FR-D02）
    if goods.status in ("reserved", "sold"):
        flash("已预订或已售出的商品不能编辑", "error")
        return redirect(url_for("goods.list"))

    if goods.status not in ("pending", "on_sale", "rejected"):
        flash("当前状态不能编辑", "error")
        return redirect(url_for("goods.list"))

    form = GoodsForm(obj=goods)
    _form_choices(form)

    # 编辑页要能看到之前传的那几张图：把已绑定的图片填进表单，
    # 提交时按这份名单同步（去掉的删掉、新传的绑上）。
    images = upload_service.images_for("goods", goods.id)

    if request.method == "GET":
        from app.utils.money import cents_to_yuan

        form.campus_id.data = goods.campus_id or 0
        form.price.data = cents_to_yuan(goods.price_cents)
        form.original_price.data = (
            cents_to_yuan(goods.original_price_cents)
            if goods.original_price_cents
            else ""
        )
        form.image_ids.data = ",".join(str(image.id) for image in images)

    if form.validate_on_submit():
        try:
            goods = _apply_form(form, goods)
            publish_service.sync_images(
                "goods", goods.id, current_user.id, _parse_image_ids(form.image_ids.data)
            )
            db.session.commit()
        except BusinessError as exc:
            db.session.rollback()
            flash(exc.message, "error")
            return render_template("goods/publish.html", form=form, images=images), CODE_HTTP_STATUS.get(exc.code, 400)

        flash("已保存，修改后的内容需重新审核", "success")
        return redirect(url_for("users.posts"))

    return render_template("goods/publish.html", form=form, images=images, editing=goods)


@goods_bp.route("/goods/<int:goods_id>/offline", methods=["POST"])
@login_required
def offline(goods_id: int):
    """FR-D02 下架商品。"""
    goods = db.session.get(Goods, goods_id)
    if goods is None or goods.deleted_at is not None:
        flash("商品不存在或已删除", "error")
        return redirect(url_for("goods.list"))

    try:
        ensure_owner(goods, current_user.id)
    except PermissionDenied as exc:
        flash(exc.message, "error")
        return redirect(url_for("goods.list"))

    if goods.status != "on_sale":
        flash("只有在售的商品才能下架", "error")
        return redirect(url_for("goods.list"))

    transition_content(goods, "offline", operator_id=current_user.id, action="offline")
    db.session.commit()
    flash("已下架", "success")
    return redirect(url_for("users.posts"))


@goods_bp.route("/goods/<int:goods_id>/resubmit", methods=["POST"])
@active_required
def resubmit(goods_id: int):
    """FR-D02 重新提交审核。"""
    goods = db.session.get(Goods, goods_id)
    if goods is None or goods.deleted_at is not None:
        flash("商品不存在或已删除", "error")
        return redirect(url_for("goods.list"))

    try:
        ensure_owner(goods, current_user.id)
    except PermissionDenied as exc:
        flash(exc.message, "error")
        return redirect(url_for("goods.list"))

    if goods.status not in ("rejected", "offline"):
        flash("当前状态不需要重新提交", "error")
        return redirect(url_for("users.posts"))

    transition_content(goods, "pending", operator_id=current_user.id, action="resubmit")
    db.session.commit()
    flash("已重新提交，等待审核", "success")
    return redirect(url_for("users.posts"))


@goods_bp.route("/goods/<int:goods_id>/delete", methods=["POST"])
@login_required
def delete(goods_id: int):
    """FR-D02 删除商品（软删除）。有进行中订单的不许删（BR-04）。"""
    goods = db.session.get(Goods, goods_id)
    if goods is None or goods.deleted_at is not None:
        flash("商品不存在或已删除", "error")
        return redirect(url_for("goods.list"))

    try:
        ensure_owner(goods, current_user.id)
        publish_service.assert_can_delete("goods", goods.id)
    except PermissionDenied as exc:
        flash(exc.message, "error")
        return redirect(url_for("users.posts"))

    transition_content(goods, "deleted", operator_id=current_user.id, action="delete")
    db.session.commit()
    flash("已删除", "success")
    return redirect(url_for("users.posts"))
