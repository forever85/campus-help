"""图片上传接口（SRS 8.3）。

    POST   /api/uploads/images          上传图片，返回 URL
    DELETE /api/uploads/images/<id>     删除已上传但未提交的图片
    POST   /api/uploads/images/reorder  调整图片顺序

写操作都要过 CSRF：前端从 <meta name="csrf-token"> 取令牌，放进 X-CSRFToken 头。
"""

from __future__ import annotations

from flask import request
from flask_login import current_user

from app.blueprints.uploads import uploads_bp
from app.services import upload_service
from app.utils.errors import ValidationError
from app.utils.permissions import login_required
from app.utils.response import ok

# 图片归属的业务类型
TARGET_TYPES = ("service", "goods", "task", "user", "report", "message")


@uploads_bp.route("/api/uploads/images", methods=["POST"])
@login_required
def upload_image():
    """上传一张图片。"""
    file_storage = request.files.get("file") or request.files.get("image")
    if file_storage is None or not file_storage.filename:
        raise ValidationError("请选择要上传的图片")

    target_type = (request.form.get("target_type") or "service").strip()
    if target_type not in TARGET_TYPES:
        raise ValidationError("图片归属类型不合法")

    kind = (request.form.get("kind") or "image").strip()
    if kind not in ("image", "avatar"):
        raise ValidationError("图片类型不合法")

    saved = upload_service.save_image(
        file_storage,
        user_id=current_user.id,
        target_type=target_type,
        kind=kind,
    )
    return ok(
        {
            "id": saved.id,
            "url": saved.url,
            "thumbnail_url": saved.thumbnail_url,
            "width": saved.width,
            "height": saved.height,
            "size": saved.size,
        }
    )


@uploads_bp.route("/api/uploads/images/<int:image_id>", methods=["DELETE"])
@login_required
def delete_uploaded_image(image_id: int):
    """删除一张尚未绑定到内容的图片。"""
    upload_service.delete_image(image_id, current_user.id)
    return ok({"id": image_id})


@uploads_bp.route("/api/uploads/images/reorder", methods=["POST"])
@login_required
def reorder_uploaded_images():
    """按给定顺序调整图片排序。"""
    payload = request.get_json(silent=True) or {}
    image_ids = payload.get("image_ids") or []
    if not isinstance(image_ids, list) or not image_ids:
        raise ValidationError("请提供图片顺序列表")
    try:
        image_ids = [int(value) for value in image_ids]
    except (TypeError, ValueError) as exc:
        raise ValidationError("图片顺序列表不合法") from exc

    upload_service.reorder_images(image_ids, current_user.id)
    return ok({"image_ids": image_ids})
