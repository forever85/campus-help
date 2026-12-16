"""图片上传（BR-12 / SRS 8.5 / TC-10）。

TC-10：上传 .php、.exe、伪装成 jpg 的脚本、6MB 图片、正常 jpg
        —— 前三者拒绝；6MB 拒绝；正常图片成功且文件名为 UUID。
"""

from __future__ import annotations

import io
import re
from pathlib import Path

import pytest
from PIL import Image

from app.extensions import db
from app.models import Image as ImageRow
from app.models import User
from app.utils.errors import PermissionDenied, ValidationError
from app.services import upload_service

PNG_BYTES = None


def _make_image(fmt: str = "PNG", size=(120, 90), color=(120, 200, 180)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format=fmt)
    return buffer.getvalue()


@pytest.fixture()
def png_bytes() -> bytes:
    return _make_image("PNG")


@pytest.fixture()
def jpeg_bytes() -> bytes:
    return _make_image("JPEG")


@pytest.fixture()
def logged_in(app, client):
    """注册一个普通用户并保持登录态。"""
    client.post(
        "/auth/register",
        data={
            "student_no": "20240001",
            "nickname": "阿林",
            "password": "campus123",
            "password2": "campus123",
            "agree": "y",
        },
    )
    return client


def _upload(client, data: bytes, filename: str, **extra):
    return client.post(
        "/api/uploads/images",
        data={"file": (io.BytesIO(data), filename), **extra},
        content_type="multipart/form-data",
    )


# ------------------------------------------------------------
# 正常上传
# ------------------------------------------------------------
def test_upload_png_success(app, logged_in, png_bytes):
    response = _upload(logged_in, png_bytes, "photo.png", target_type="service")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["code"] == 0

    data = payload["data"]
    # 文件名是 UUID
    assert re.fullmatch(r"/uploads/service/\d{4}/\d{2}/[0-9a-f]{32}\.png", data["url"])
    assert data["width"] == 120 and data["height"] == 90

    # 文件真的落盘了
    stored = Path(app.config["UPLOAD_FOLDER"]) / data["url"].split("/uploads/", 1)[1]
    assert stored.exists()
    assert stored.read_bytes() == png_bytes

    # 缩略图也在
    thumb = Path(app.config["UPLOAD_FOLDER"]) / data["thumbnail_url"].split("/uploads/", 1)[1]
    assert thumb.exists()

    # images 行写好了，target_id = 0 表示尚未绑定
    row = db.session.get(ImageRow, data["id"])
    assert row.user_id is not None
    assert row.target_id == 0
    assert row.target_type == "service"


def test_upload_jpeg_keeps_jpg_extension(app, logged_in, jpeg_bytes):
    response = _upload(logged_in, jpeg_bytes, "photo.jpeg", target_type="goods")
    assert response.status_code == 200
    assert response.get_json()["data"]["url"].endswith(".jpg")


def test_upload_avatar_is_square(app, logged_in, png_bytes):
    response = _upload(logged_in, png_bytes, "me.png", target_type="user", kind="avatar")
    assert response.status_code == 200
    url = response.get_json()["data"]["url"]
    stored = Path(app.config["UPLOAD_FOLDER"]) / url.split("/uploads/", 1)[1]
    with Image.open(stored) as image:
        assert image.size == (400, 400)


# ------------------------------------------------------------
# 恶意文件
# ------------------------------------------------------------
def test_reject_php_file(app, logged_in):
    """扩展名是 .php 的脚本必须被拒。"""
    response = _upload(logged_in, b"<?php echo 'x'; ?>", "shell.php", target_type="service")
    assert response.status_code == 400
    assert "只允许上传" in response.get_json()["message"]


def test_reject_exe_file(app, logged_in):
    response = _upload(logged_in, b"MZ\x90\x00", "tool.exe", target_type="service")
    assert response.status_code == 400


def test_reject_script_disguised_as_jpg(app, logged_in):
    """伪装成 jpg 的脚本：扩展名合法但魔数不对。"""
    response = _upload(logged_in, b"<?php system($_GET['c']); ?>", "photo.jpg", target_type="service")
    assert response.status_code == 400
    assert "只允许上传" in response.get_json()["message"]


def test_reject_magic_number_mismatch(app, logged_in, png_bytes):
    """真实是 PNG，却写成 .jpg——类型与扩展名不一致要拒。"""
    response = _upload(logged_in, png_bytes, "photo.jpg", target_type="service")
    assert response.status_code == 400
    assert "不一致" in response.get_json()["message"]


def test_reject_truncated_image(app, logged_in, png_bytes):
    """PNG 头合法但内容被截断——Pillow 要能识破。"""
    response = _upload(logged_in, png_bytes[:40], "photo.png", target_type="service")
    assert response.status_code == 400
    assert "不是有效的图片" in response.get_json()["message"]


def test_reject_oversized_file(app, logged_in):
    """6MB 图片超过 5MB 上限。"""
    payload = b"\x89PNG\r\n\x1a\n" + b"0" * (6 * 1024 * 1024)
    response = _upload(logged_in, payload, "big.png", target_type="service")
    assert response.status_code == 400
    assert "过大" in response.get_json()["message"]


def test_reject_empty_file(app, logged_in):
    response = _upload(logged_in, b"", "empty.png", target_type="service")
    assert response.status_code == 400


def test_upload_requires_login(app, client, png_bytes):
    response = _upload(client, png_bytes, "photo.png", target_type="service")
    assert response.status_code == 401
    assert response.get_json()["code"] == 40101


def test_upload_rejects_bad_target_type(app, logged_in, png_bytes):
    response = _upload(logged_in, png_bytes, "photo.png", target_type="../../etc")
    assert response.status_code == 400


# ------------------------------------------------------------
# 删除与排序
# ------------------------------------------------------------
def test_delete_own_unbound_image(app, logged_in, png_bytes):
    response = _upload(logged_in, png_bytes, "photo.png", target_type="service")
    image_id = response.get_json()["data"]["id"]

    response = logged_in.delete(f"/api/uploads/images/{image_id}")
    assert response.status_code == 200
    assert db.session.get(ImageRow, image_id) is None


def test_cannot_delete_others_image(app, logged_in, png_bytes, make_client):
    response = _upload(logged_in, png_bytes, "photo.png", target_type="service")
    image_id = response.get_json()["data"]["id"]

    from app.services import auth_service

    auth_service.register_user("20240002", "小周", "campus123")

    with make_client(("20240002", "campus123")) as other:
        response = other.delete(f"/api/uploads/images/{image_id}")
        assert response.status_code == 403
        assert response.get_json()["code"] == 40301

    assert db.session.get(ImageRow, image_id) is not None


def test_cannot_delete_bound_image(app, logged_in, png_bytes):
    """已绑定到内容的图片不能从上传接口删，要走内容自身的删除流程。"""
    response = _upload(logged_in, png_bytes, "photo.png", target_type="service")
    image_id = response.get_json()["data"]["id"]

    row = db.session.get(ImageRow, image_id)
    row.target_id = 99
    db.session.commit()

    response = logged_in.delete(f"/api/uploads/images/{image_id}")
    assert response.status_code == 400
    assert "已绑定到内容" in response.get_json()["message"]


def test_reorder_images(app, logged_in, png_bytes):
    ids = [
        _upload(logged_in, png_bytes, f"p{i}.png", target_type="service").get_json()["data"]["id"]
        for i in range(3)
    ]
    new_order = [ids[2], ids[0], ids[1]]
    response = logged_in.post(
        "/api/uploads/images/reorder", json={"image_ids": new_order}
    )
    assert response.status_code == 200

    for index, image_id in enumerate(new_order):
        assert db.session.get(ImageRow, image_id).sort_order == index


def test_reorder_rejects_foreign_image(app, logged_in, png_bytes, make_client):
    """排序列表里混入别人的图片要拒。"""
    mine = _upload(logged_in, png_bytes, "p.png", target_type="service").get_json()["data"]["id"]

    from app.services import auth_service

    auth_service.register_user("20240003", "小王", "campus123")
    with make_client(("20240003", "campus123")) as other:
        theirs = _upload(
            other, png_bytes, "p.png", target_type="service"
        ).get_json()["data"]["id"]

        response = other.post(
            "/api/uploads/images/reorder", json={"image_ids": [theirs, mine]}
        )
        assert response.status_code == 403


# ------------------------------------------------------------
# 服务层
# ------------------------------------------------------------
def test_detect_format():
    assert upload_service.detect_format(_make_image("PNG")) == "png"
    assert upload_service.detect_format(_make_image("JPEG")) == "jpeg"
    assert upload_service.detect_format(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "webp"
    assert upload_service.detect_format(b"GIF89a") is None
    assert upload_service.detect_format(b"<?php") is None


def test_bind_images(app, logged_in, png_bytes):
    response = _upload(logged_in, png_bytes, "photo.png", target_type="service")
    image_id = response.get_json()["data"]["id"]

    upload_service.bind_images("service", 42, db.session.get(ImageRow, image_id).user_id, [image_id])
    assert db.session.get(ImageRow, image_id).target_id == 42
