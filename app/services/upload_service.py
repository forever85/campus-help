"""图片上传（BR-12 / SRS 8.5）。

要求：
  * 类型白名单 + **魔数校验**（读文件头判断真实类型，不信任扩展名与 Content-Type）；
  * 大小限制：普通图片 5MB，头像 2MB；
  * UUID 重命名，保留真实类型的扩展名，按日期分目录；
  * 上传目录禁止执行脚本（见 uploads/.htaccess 与 README 部署说明）；
  * 先校验、后落盘——落盘的就是校验过的那份字节，不重新读流。

落盘后同时写一行 images：
  target_type = 图片归属的业务类型（service / goods / task / user …）
  target_id   = 0，表示“已上传但尚未绑定到内容”
  user_id     = 上传者，删除与排序接口据此校验归属（迁移 003）
内容提交后由业务层把 target_id 更新成内容主键。
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from PIL import Image, ImageOps, UnidentifiedImageError

from app.extensions import db
from app.models import Image as ImageRow
from app.utils.errors import ValidationError

# ---- 魔数表：只认这三种，其余一律拒绝 ----
MAGIC_SIGNATURES: list[tuple[bytes, str, str]] = [
    (b"\xff\xd8\xff", "jpeg", ".jpg"),
    (b"\x89PNG\r\n\x1a\n", "png", ".png"),
]

WEBP_RIFF = b"RIFF"
WEBP_TAG = b"WEBP"

ALLOWED_FORMATS = {"jpeg", "png", "webp"}

# 内容图片缩略图最长边；头像正方形边长
THUMBNAIL_MAX_SIZE = 800
AVATAR_SIZE = 400
AVATAR_THUMB_SIZE = 100


@dataclass
class SavedImage:
    """上传结果。"""

    id: int
    url: str
    thumbnail_url: str
    width: int
    height: int
    size: int


def detect_format(data: bytes) -> Optional[str]:
    """按文件头判断真实图片类型，判断不出返回 None。"""
    for signature, fmt, _ext in MAGIC_SIGNATURES:
        if data.startswith(signature):
            return fmt
    # WebP 是 RIFF 容器：前 4 字节 RIFF，第 9—12 字节是 WEBP
    if len(data) >= 12 and data[:4] == WEBP_RIFF and data[8:12] == WEBP_TAG:
        return "webp"
    return None


def _read_with_limit(file_storage, max_bytes: int) -> bytes:
    """读入并限制大小。"""
    data = file_storage.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValidationError(f"文件过大，单张不能超过 {max_bytes // (1024 * 1024)}MB")
    if not data:
        raise ValidationError("没有读到文件内容")
    return data


def save_image(
    file_storage,
    user_id: int,
    target_type: str = "service",
    kind: str = "image",
    max_mb: Optional[int] = None,
) -> SavedImage:
    """校验并保存一张图片。

    kind: image（内容图片）/ avatar（头像，正方形裁剪）
    """
    if max_mb is None:
        max_mb = 2 if kind == "avatar" else 5
    max_bytes = max_mb * 1024 * 1024

    original_name = (file_storage.filename or "").lower()
    data = _read_with_limit(file_storage, max_bytes)

    # 1. 魔数校验：不信扩展名与 Content-Type
    fmt = detect_format(data)
    if fmt is None:
        raise ValidationError("只允许上传 jpg / png / webp 图片")
    if fmt not in ALLOWED_FORMATS:
        raise ValidationError("只允许上传 jpg / png / webp 图片")

    # 2. 扩展名与真实类型必须一致（防止 .php / .exe 伪装）
    ext = ".jpg" if fmt == "jpeg" else f".{fmt}"
    claimed_ext = Path(original_name).suffix.lower()
    if claimed_ext and claimed_ext not in {".jpg", ".jpeg", ".png", ".webp"}:
        raise ValidationError("只允许上传 jpg / png / webp 图片")
    if claimed_ext in {".jpg", ".jpeg"} and fmt != "jpeg":
        raise ValidationError("文件类型与扩展名不一致")
    if claimed_ext == ".png" and fmt != "png":
        raise ValidationError("文件类型与扩展名不一致")
    if claimed_ext == ".webp" and fmt != "webp":
        raise ValidationError("文件类型与扩展名不一致")

    # 3. Pillow 完整解析：能挡住截断、伪造的文件
    try:
        with Image.open(io.BytesIO(data)) as probe:
            probe.verify()
        with Image.open(io.BytesIO(data)) as image:
            image.load()
            width, height = image.size
            source_format = image.format
    except (UnidentifiedImageError, OSError) as exc:
        raise ValidationError("文件不是有效的图片") from exc

    if source_format and source_format.upper() not in {"JPEG", "PNG", "WEBP"}:
        raise ValidationError("只允许上传 jpg / png / webp 图片")

    # 4. 落盘：UUID 命名 + 按日期分目录
    import uuid
    from datetime import datetime

    from app.models.base import CST

    now = datetime.now(CST)
    stem = uuid.uuid4().hex
    relative_dir = Path(target_type) / f"{now.year:04d}" / f"{now.month:02d}"
    filename = f"{stem}{ext}"
    thumbnail_filename = f"thumb_{stem}{ext}"

    from flask import current_app

    upload_root = Path(current_app.config["UPLOAD_FOLDER"])
    directory = upload_root / relative_dir
    directory.mkdir(parents=True, exist_ok=True)

    # 写的就是校验过的那份字节
    (directory / filename).write_bytes(data)

    # 5. 缩略图
    with Image.open(io.BytesIO(data)) as image:
        image.load()
        if kind == "avatar":
            # 正方形居中裁剪
            square = ImageOps.fit(image.convert("RGB"), (AVATAR_SIZE, AVATAR_SIZE))
            square.save(directory / filename, format=source_format or "JPEG", quality=85)
            thumb = square.resize((AVATAR_THUMB_SIZE, AVATAR_THUMB_SIZE), Image.LANCZOS)
            thumb.save(directory / thumbnail_filename, format=source_format or "JPEG", quality=80)
        else:
            thumbnail = image.copy()
            thumbnail.thumbnail((THUMBNAIL_MAX_SIZE, THUMBNAIL_MAX_SIZE), Image.LANCZOS)
            thumbnail.save(directory / thumbnail_filename, format=source_format or "JPEG", quality=85)

    url = f"/uploads/{relative_dir.as_posix()}/{filename}"
    thumbnail_url = f"/uploads/{relative_dir.as_posix()}/{thumbnail_filename}"

    # 6. 写 images 行（target_id = 0 表示尚未绑定到内容）
    next_order = (
        db.session.query(db.func.coalesce(db.func.max(ImageRow.sort_order), -1))
        .filter(ImageRow.user_id == user_id, ImageRow.target_type == target_type)
        .scalar()
        or -1
    ) + 1

    row = ImageRow(
        target_type=target_type,
        target_id=0,
        url=url,  # images 表只存原图地址，缩略图地址按同目录 thumb_ 前缀推导
        sort_order=next_order,
        user_id=user_id,
    )
    db.session.add(row)
    db.session.commit()

    return SavedImage(
        id=row.id,
        url=url,
        thumbnail_url=thumbnail_url,
        width=width,
        height=height,
        size=len(data),
    )


def delete_image(image_id: int, user_id: int) -> None:
    """删除一张**尚未绑定到内容**的图片。

    只有上传者能删；已绑定到内容的图片要走内容本身的删除流程（BR-14 软删除）。
    """
    row = db.session.get(ImageRow, image_id)
    if row is None:
        raise ValidationError("图片不存在")
    if row.user_id != user_id:
        from app.utils.errors import PermissionDenied

        raise PermissionDenied("只能删除自己上传的图片")
    if row.target_id != 0:
        raise ValidationError("该图片已绑定到内容，请从内容管理处删除")

    _remove_file(row.url)
    db.session.delete(row)
    db.session.commit()


def reorder_images(image_ids: list[int], user_id: int) -> list[int]:
    """按给定顺序调整图片排序。"""
    rows = (
        db.session.query(ImageRow)
        .filter(ImageRow.id.in_(image_ids), ImageRow.user_id == user_id)
        .all()
    )
    if len(rows) != len(set(image_ids)):
        from app.utils.errors import PermissionDenied

        raise PermissionDenied("存在无权操作的图片")

    order_map = {image_id: index for index, image_id in enumerate(image_ids)}
    for row in rows:
        row.sort_order = order_map[row.id]
    db.session.commit()
    return image_ids


def bind_images(target_type: str, target_id: int, user_id: int, image_ids: list[int]) -> None:
    """内容提交后，把待绑定图片挂到内容上。"""
    if not image_ids:
        return
    rows = (
        db.session.query(ImageRow)
        .filter(
            ImageRow.id.in_(image_ids),
            ImageRow.user_id == user_id,
            ImageRow.target_type == target_type,
            ImageRow.target_id == 0,
        )
        .all()
    )
    for row in rows:
        row.target_id = target_id
    db.session.commit()


def thumbnail_url(url: str) -> str:
    """原图地址 -> 缩略图地址。

    images 表只存原图地址，缩略图是同目录下的 ``thumb_`` 前缀文件
    （见 save_image），所以这里按同样的规则推出来，不用再存一列。
    """
    if not url:
        return ""
    directory, _, filename = url.rpartition("/")
    if not directory:
        return url
    return f"{directory}/thumb_{filename}"


def images_for(target_type: str, target_id: int) -> list[ImageRow]:
    """某个内容已绑定的图片，按 sort_order 排。"""
    return (
        db.session.query(ImageRow)
        .filter(ImageRow.target_type == target_type, ImageRow.target_id == target_id)
        .order_by(ImageRow.sort_order, ImageRow.id)
        .all()
    )


def covers_for(target_type: str, target_ids: list[int]) -> dict[int, ImageRow]:
    """一批内容的封面图（每个内容第一张），一次查完，避免 N+1。

    返回 {内容 id: 图片行}。
    """
    if not target_ids:
        return {}
    rows = (
        db.session.query(ImageRow)
        .filter(ImageRow.target_type == target_type, ImageRow.target_id.in_(target_ids))
        .order_by(ImageRow.sort_order, ImageRow.id)
        .all()
    )
    covers: dict[int, ImageRow] = {}
    for row in rows:
        covers.setdefault(row.target_id, row)
    return covers


def sync_images(
    target_type: str, target_id: int, user_id: int, image_ids: list[int]
) -> None:
    """把内容的图片同步成 ``image_ids`` 里的那些（编辑时用）。

    三种情况：
      * 新上传的（target_id = 0）-> 绑定到内容上；
      * 原来有、这次仍然保留的 -> 不动；
      * 原来有、这次被去掉的 -> 删掉行与磁盘上的文件。

    之前编辑内容时图片是直接丢的：编辑页把 image_ids 清空，
    bind_images 收到空列表什么也不做，用户以为图还在，其实编辑页里
    已经看不见、也没法再管它们了。
    """
    keep = {int(image_id) for image_id in image_ids}

    # 新上传的：绑到内容上
    bind_images(target_type, target_id, user_id, list(keep))

    # 原来有、这次去掉的：删掉
    existing = images_for(target_type, target_id)
    for row in existing:
        if row.id in keep:
            continue
        if row.user_id != user_id:
            continue
        _remove_file(row.url)
        db.session.delete(row)
    db.session.commit()


def _remove_file(url: str) -> None:
    """删掉磁盘上的文件与缩略图。"""
    from flask import current_app

    if not url:
        return
    relative = url.split("/uploads/", 1)[-1] if "/uploads/" in url else ""
    if not relative:
        return
    upload_root = Path(current_app.config["UPLOAD_FOLDER"])
    path = upload_root / relative
    # 防路径穿越
    try:
        path.resolve().relative_to(upload_root.resolve())
    except ValueError:
        return
    for candidate in (path, path.with_name(f"thumb_{path.name}")):
        try:
            if candidate.exists():
                candidate.unlink()
        except OSError:  # pragma: no cover - 文件被占用等情况
            pass
