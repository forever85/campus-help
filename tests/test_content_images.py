"""内容图片：编辑页要看得见之前传的图，前台也要看得见（第 9 批）。

用户反馈："发布服务／商品／任务时上传了图片，之后想改一下标题或价格，点「编辑」
进入编辑页——本来应该能看到之前传的那几张图，现在图片位置却是空的，原来上传的图没了。"

查下来是三处一起缺：

  1. **编辑页不显示已有图片**：``image_uploader`` 宏压根没有渲染已有图片的参数，
     编辑路由还把 ``form.image_ids`` 显式清空了，提交时 ``bind_images`` 收到空列表
     什么也不做——图片其实没被删（库里还在），但用户在编辑页里既看不见也管不着，
     看起来就像"图没了"；
  2. **详情页没有图片区**（FR-C05 / FR-D04 / 9.2 都是 P0）——上传的图片只有后台
     审核队列看得到；
  3. **列表卡片没有封面图**（9.2 卡片字段）——同上。

顺带把三个 publish.html 里各抄一份的上传脚本收进一个静态文件：
改一处要改三处，这次就漏了。
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

from app.extensions import db
from app.models import Goods, Image, Service
from app.services import auth_service, upload_service

PROJECT_ROOT = Path(__file__).resolve().parent.parent
JS_TEST = Path(__file__).resolve().parent / "js" / "image_uploader.test.js"


# ------------------------------------------------------------
# 造数据
# ------------------------------------------------------------
def _service(author_id: int, title: str = "Windows 重装服务") -> Service:
    row = Service(
        user_id=author_id,
        category_id=1,
        title=title,
        description="提供系统重装与软件安装服务，可现场验货。",
        price_type="fixed",
        price_cents=3000,
        service_mode="offline",
        campus_id=1,
        location="东区宿舍",
        available_time="周末",
        status="online",
    )
    db.session.add(row)
    db.session.commit()
    return row


_image_seq = [0]


def _image(owner_id: int, target_type: str = "service", target_id: int = 0) -> Image:
    _image_seq[0] += 1
    row = Image(
        target_type=target_type,
        target_id=target_id,
        url=f"/uploads/user/2026/12/pic{_image_seq[0]}.png",
        sort_order=0,
        user_id=owner_id,
    )
    db.session.add(row)
    db.session.commit()
    return row


def _login(client, student_no="20240001", password="campus123"):
    client.post(
        "/auth/login",
        data={"identifier": student_no, "password": password},
        follow_redirects=True,
    )


# ------------------------------------------------------------
# 一、编辑页：之前传的图片要看得见
# ------------------------------------------------------------
def test_edit_page_shows_previous_images(app, client):
    """编辑页要显示之前传的那几张图，不能是一片空白。"""
    owner = auth_service.register_user("20240001", "阿林", "campus123")
    service = _service(owner.id)
    image = _image(owner.id, "service", service.id)

    _login(client)
    body = client.get(f"/services/{service.id}/edit").get_data(as_text=True)

    assert upload_service.thumbnail_url(image.url) in body, "编辑页没有显示之前上传的图片"
    assert f'value="{image.id}"' in body, "表单的 image_ids 里没有已有图片"


def test_edit_page_removes_the_preview_of_deleted_images(app, client):
    """编辑页点 × 去掉的那张，提交后要真的被删掉（同步，不是只绑定新的）。"""
    owner = auth_service.register_user("20240001", "阿林", "campus123")
    service = _service(owner.id)
    keep = _image(owner.id, "service", service.id)
    drop = _image(owner.id, "service", service.id)

    _login(client)
    client.post(
        f"/services/{service.id}/edit",
        data={
            "title": service.title,
            "category_id": 1,
            "description": service.description,
            "price_type": "fixed",
            "price": "30",
            "service_mode": "offline",
            "available_time": "周末",
            "campus_id": 1,
            "location": "东区宿舍",
            "image_ids": str(keep.id),
            "publish_notice": "y",
        },
        follow_redirects=True,
    )

    assert db.session.get(Image, keep.id) is not None, "保留的图片不该被删"
    assert db.session.get(Image, drop.id) is None, "去掉的图片应该被删掉"


def test_edit_keeps_images_when_only_title_changes(app, client):
    """只改标题时，之前传的图要原封不动地留着。"""
    owner = auth_service.register_user("20240001", "阿林", "campus123")
    service = _service(owner.id)
    image = _image(owner.id, "service", service.id)

    _login(client)
    client.post(
        f"/services/{service.id}/edit",
        data={
            "title": "改了个标题",
            "category_id": 1,
            "description": service.description,
            "price_type": "fixed",
            "price": "30",
            "service_mode": "offline",
            "available_time": "周末",
            "campus_id": 1,
            "location": "东区宿舍",
            "image_ids": str(image.id),
            "publish_notice": "y",
        },
        follow_redirects=True,
    )

    db.session.refresh(service)
    assert service.title == "改了个标题"
    kept = db.session.get(Image, image.id)
    assert kept is not None, "图片不该被删"
    assert kept.target_id == service.id


# ------------------------------------------------------------
# 二、详情页：图片区（SRS FR-C05 / FR-D04 / 9.2）
# ------------------------------------------------------------
def test_detail_page_shows_images(app, client):
    """详情页要展示图片（之前只有后台审核队列看得到）。"""
    owner = auth_service.register_user("20240001", "阿林", "campus123")
    service = _service(owner.id)
    image = _image(owner.id, "service", service.id)

    body = client.get(f"/services/{service.id}").get_data(as_text=True)

    assert image.url in body, "详情页没有显示内容图片"
    assert "carousel" in body, "详情页的图片区应该是个轮播"


# ------------------------------------------------------------
# 三、列表卡片：封面图（9.2 卡片字段）
# ------------------------------------------------------------
def test_list_card_shows_cover_image(app, client):
    """列表页的卡片要显示封面图（用缩略图）。"""
    owner = auth_service.register_user("20240001", "阿林", "campus123")
    service = _service(owner.id)
    image = _image(owner.id, "service", service.id)

    body = client.get("/services").get_data(as_text=True)

    assert upload_service.thumbnail_url(image.url) in body, "卡片没有显示封面图"


def test_thumbnail_url_rule():
    """缩略图地址 = 同目录下的 thumb_ 前缀文件。"""
    assert (
        upload_service.thumbnail_url("/uploads/user/2026/12/abc.png")
        == "/uploads/user/2026/12/thumb_abc.png"
    )
    assert upload_service.thumbnail_url("") == ""


# ------------------------------------------------------------
# 四、三个 publish 模板共用一份上传脚本
# ------------------------------------------------------------
def test_publish_templates_share_one_script():
    """上传脚本收进静态文件，三处引用同一份，别再各抄一份。"""
    for folder in ("services", "goods", "tasks"):
        template = (
            PROJECT_ROOT / "app" / "templates" / folder / "publish.html"
        ).read_text(encoding="utf-8")
        assert "js/image_uploader.js" in template, f"{folder} 没引用共享脚本"
        assert "apiRequest('/api/uploads/images'" not in template, (
            f"{folder} 里还留着一份内联的上传脚本"
        )
        assert re.search(r"image_uploader\([^)]*images", template), (
            f"{folder} 的上传控件没把已有图片传进去"
        )


@pytest.mark.skipif(shutil.which("node") is None, reason="需要 node 才能跑前端脚本测试")
def test_remove_bound_image_only_drops_it_from_the_form():
    """点已有图片的 ×：只从表单里去掉，提交时由服务端删。

    删除接口只管"已上传但还没绑到内容"的图片（target_id = 0），
    已经绑在内容上的图走接口会被拒，所以这里只改表单。
    """
    import subprocess

    result = subprocess.run(
        ["node", str(JS_TEST)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
