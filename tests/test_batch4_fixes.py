"""第 4 批（资料与联系方式可见性）+ P2 举报按钮的回归测试。

P5/P11  资料编辑页：昵称/学院/专业/年级/简介可改，学号不可改
P5/P11  联系方式与 contact_visibility：用户自己选"仅自己可见"还是"订单建立后可见"
P2      举报按钮先藏起来，相关文案不再教用户去点一个点不动的按钮
"""

from __future__ import annotations

import io
from datetime import timedelta

from PIL import Image

from app.extensions import db
from app.models import Service
from app.models.base import now
from app.models.system import SystemSetting
from app.services import auth_service, order_service
from app.utils.settings import invalidate_settings_cache


# ------------------------------------------------------------
# 造数据
# ------------------------------------------------------------
def _png_bytes() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (120, 90), (120, 200, 180)).save(buffer, format="PNG")
    return buffer.getvalue()


def _user(student_no: str = "20240001", nickname: str = "阿林"):
    return auth_service.register_user(student_no, nickname, "campus123")


def _service(owner_id: int, title: str = "Windows 重装服务") -> Service:
    row = Service(
        user_id=owner_id,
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


def _set_contact(user, visibility: str = "after_order") -> None:
    """给用户塞联系方式，并把可见性设成指定值。"""
    user.contact_wechat = "wx_alice_2024"
    user.contact_qq = "123456789"
    user.contact_phone = "13800138000"
    user.contact_visibility = visibility
    db.session.commit()


def _service_order(owner_id: int, buyer_id: int):
    """建一笔待确认的服务预约。"""
    service = _service(owner_id)
    return order_service.create_service_order(
        service,
        buyer_id,
        appointment_at=now() + timedelta(days=1),
        requirement="需要重装系统",
    )


# ------------------------------------------------------------
# P5/P11：资料编辑页
# ------------------------------------------------------------
def test_profile_page_has_profile_form(app, make_client):
    """个人中心要有能改的资料表单。"""
    _user()
    with make_client(("20240001", "campus123")) as user:
        response = user.get("/me")
    assert response.status_code == 200
    body = response.get_data(as_text=True)

    for field in ("nickname", "college", "major", "grade", "bio"):
        assert f'name="{field}"' in body, f"资料表单缺少 {field} 字段"


def test_profile_form_has_no_student_no_input(app, make_client):
    """学号不可修改（FR-B01），表单里就不该有这一项。"""
    _user()
    with make_client(("20240001", "campus123")) as user:
        body = user.get("/me").get_data(as_text=True)
    assert 'name="student_no"' not in body


def test_profile_update_saves_fields(app, make_client):
    """改资料要真的存进去。"""
    user = _user()
    with make_client(("20240001", "campus123")) as client:
        response = client.post(
            "/me",
            data={
                "nickname": "阿林改名",
                "college": "计算机学院",
                "major": "软件工程",
                "grade": "3",
                "bio": "接单更快，回复及时。",
            },
            follow_redirects=True,
        )
    assert response.status_code == 200
    assert "资料已保存" in response.get_data(as_text=True)

    db.session.expire_all()
    stored = db.session.get(type(user), user.id)
    assert stored.nickname == "阿林改名"
    assert stored.college == "计算机学院"
    assert stored.major == "软件工程"
    assert stored.grade == 3
    assert stored.bio == "接单更快，回复及时。"


def test_profile_nickname_too_short_is_rejected(app, make_client):
    """昵称太短要说清楚，不能悄悄存进去。"""
    user = _user()
    with make_client(("20240001", "campus123")) as client:
        response = client.post(
            "/me",
            data={"nickname": "林"},
            follow_redirects=True,
        )
    body = response.get_data(as_text=True)
    assert "昵称 2—20 个字符" in body

    db.session.expire_all()
    assert db.session.get(type(user), user.id).nickname == "阿林"


def test_failed_profile_save_keeps_contact_fields(app, make_client):
    """资料没保存成功时，联系方式那几栏不能被清空。

    联系方式表单不在 /me 这条路由提交，内容一律取自数据库；
    要是它跟着本次 POST 的 request.form 走，重渲染时用户已经填好的
    微信/QQ/手机号就变成空白了。
    """
    user = _user()
    _set_contact(user)
    with make_client(("20240001", "campus123")) as client:
        response = client.post(
            "/me",
            data={"nickname": "林"},
            follow_redirects=True,
        )
    body = response.get_data(as_text=True)
    assert "昵称 2—20 个字符" in body
    assert 'value="wx_alice_2024"' in body
    assert 'value="13800138000"' in body


def test_profile_nickname_with_sensitive_word_is_rejected(app, make_client):
    """昵称命中敏感词要拦下来（跟注册同一口径）。"""
    user = _user()
    with make_client(("20240001", "campus123")) as client:
        response = client.post(
            "/me",
            data={"nickname": "代考小助手"},
            follow_redirects=True,
        )
    body = response.get_data(as_text=True)
    assert "不允许使用的词" in body

    db.session.expire_all()
    assert db.session.get(type(user), user.id).nickname == "阿林"


def test_student_no_cannot_be_changed_by_post(app, make_client):
    """就算伪造 student_no 提交，学号也不能变。"""
    user = _user()
    with make_client(("20240001", "campus123")) as client:
        client.post(
            "/me",
            data={"nickname": "阿林改名", "student_no": "99999999"},
            follow_redirects=True,
        )

    db.session.expire_all()
    assert db.session.get(type(user), user.id).student_no == "20240001"


# ------------------------------------------------------------
# P5/P11：联系方式与可见性
# ------------------------------------------------------------
def test_new_user_visibility_defaults_to_after_order(app):
    """默认口径跟 SRS 4.4 一致：订单建立后对交易对手可见。"""
    user = _user()
    assert user.contact_visibility == "after_order"


def test_contact_form_saves_wechat_qq_phone(app, make_client):
    """三个联系方式都能存。"""
    user = _user()
    with make_client(("20240001", "campus123")) as client:
        response = client.post(
            "/me/contact",
            data={
                "contact_wechat": "wx_alice_2024",
                "contact_qq": "123456789",
                "contact_phone": "13800138000",
                "contact_visibility": "after_order",
            },
            follow_redirects=True,
        )
    assert "联系方式已保存" in response.get_data(as_text=True)

    db.session.expire_all()
    stored = db.session.get(type(user), user.id)
    assert stored.contact_wechat == "wx_alice_2024"
    assert stored.contact_qq == "123456789"
    assert stored.contact_phone == "13800138000"


def test_contact_form_rejects_bad_qq(app, make_client):
    """QQ 格式不对要说清楚是哪一项。"""
    _user()
    with make_client(("20240001", "campus123")) as client:
        response = client.post(
            "/me/contact",
            data={
                "contact_wechat": "wx_alice_2024",
                "contact_qq": "abc",
                "contact_phone": "13800138000",
                "contact_visibility": "after_order",
            },
            follow_redirects=True,
        )
    assert "QQ 号格式不正确" in response.get_data(as_text=True)


def test_contact_form_rejects_bad_phone(app, make_client):
    """手机号格式不对也要说清楚。"""
    _user()
    with make_client(("20240001", "campus123")) as client:
        response = client.post(
            "/me/contact",
            data={
                "contact_wechat": "wx_alice_2024",
                "contact_qq": "123456789",
                "contact_phone": "123",
                "contact_visibility": "after_order",
            },
            follow_redirects=True,
        )
    assert "手机号格式不正确" in response.get_data(as_text=True)


def test_visibility_private_hides_contact_from_counterparty(app, make_client):
    """对方选了"仅自己可见"：即使订单已经确认，也不给联系方式。"""
    owner = _user("20240001", "阿林")
    buyer = _user("20240002", "小周")
    _set_contact(owner, visibility="private")
    order = _service_order(owner.id, buyer.id)
    order_service.confirm(order.id, owner.id)

    with make_client(("20240002", "campus123")) as buyer_client:
        body = buyer_client.get(f"/orders/{order.id}").get_data(as_text=True)

    assert "仅自己可见" in body
    assert "wx_alice_2024" not in body
    assert "13800138000" not in body


def test_visibility_after_order_shows_contact_after_confirm(app, make_client):
    """默认口径：订单确认后，交易对手能看到完整联系方式。"""
    owner = _user("20240001", "阿林")
    buyer = _user("20240002", "小周")
    _set_contact(owner, visibility="after_order")
    order = _service_order(owner.id, buyer.id)
    order_service.confirm(order.id, owner.id)

    with make_client(("20240002", "campus123")) as buyer_client:
        body = buyer_client.get(f"/orders/{order.id}").get_data(as_text=True)

    assert "wx_alice_2024" in body
    assert "13800138000" in body


def test_visibility_after_order_hides_contact_before_confirm(app, make_client):
    """订单还没确认时不给联系方式，并说明什么时候能看到。"""
    owner = _user("20240001", "阿林")
    buyer = _user("20240002", "小周")
    _set_contact(owner, visibility="after_order")
    order = _service_order(owner.id, buyer.id)

    with make_client(("20240002", "campus123")) as buyer_client:
        body = buyer_client.get(f"/orders/{order.id}").get_data(as_text=True)

    assert "订单确认后" in body
    assert "wx_alice_2024" not in body


def test_platform_policy_always_shows_masked_contact(app, make_client):
    """平台策略 always：给的是脱敏号码，不是完整号码。"""
    owner = _user("20240001", "阿林")
    buyer = _user("20240002", "小周")
    _set_contact(owner, visibility="after_order")
    order = _service_order(owner.id, buyer.id)
    order_service.confirm(order.id, owner.id)

    setting = db.session.get(SystemSetting, "contact_visibility")
    setting.value = "always"
    db.session.commit()
    invalidate_settings_cache()

    with make_client(("20240002", "campus123")) as buyer_client:
        body = buyer_client.get(f"/orders/{order.id}").get_data(as_text=True)

    assert "脱敏" in body
    assert "wx_alice_2024" not in body
    assert "13800138000" not in body


def test_contact_not_exposed_in_public_detail_page(app, client):
    """FR-B09：前台详情页不直接展示完整号码。"""
    owner = _user("20240001", "阿林")
    _set_contact(owner, visibility="after_order")
    service = _service(owner.id)

    body = client.get(f"/services/{service.id}").get_data(as_text=True)
    assert "wx_alice_2024" not in body
    assert "13800138000" not in body
    assert "123456789" not in body


def test_masked_contact_hides_middle_digits(app):
    """脱敏规则：保留头尾，中间打码（位数 - 4 个星号）。"""
    user = _user()
    user.contact_phone = "13800138000"
    user.contact_qq = "123456789"
    db.session.commit()

    masked = user.masked_contact()
    assert masked["phone"] == "13*******00"
    assert masked["qq"] == "12*****89"


# ------------------------------------------------------------
# P5/P11：头像（FR-B02）
# ------------------------------------------------------------
def test_avatar_upload_sets_avatar_url(app, make_client):
    """上传头像后地址要落到用户资料上。"""
    user = _user()
    with make_client(("20240001", "campus123")) as client:
        response = client.post(
            "/me/avatar",
            data={"file": (io.BytesIO(_png_bytes()), "avatar.png")},
            follow_redirects=True,
        )
    assert "头像已更新" in response.get_data(as_text=True)

    db.session.expire_all()
    stored = db.session.get(type(user), user.id)
    assert stored.avatar_url
    assert stored.avatar_url.startswith("/uploads/user/")


def test_avatar_upload_rejects_non_image(app, make_client):
    """不是图片的文件要拒掉，不能只看扩展名。"""
    user = _user()
    with make_client(("20240001", "campus123")) as client:
        response = client.post(
            "/me/avatar",
            data={"file": (io.BytesIO(b"<?php echo 1; ?>"), "avatar.png")},
            follow_redirects=True,
        )
    body = response.get_data(as_text=True)
    assert "只允许上传 jpg / png / webp 图片" in body

    db.session.expire_all()
    assert db.session.get(type(user), user.id).avatar_url is None


# ------------------------------------------------------------
# P2：举报按钮
# ------------------------------------------------------------
def test_content_detail_has_no_report_button(app, client):
    """举报功能没做之前，详情页别摆一个点了没反应的按钮。"""
    owner = _user("20240001", "阿林")
    service = _service(owner.id)

    body = client.get(f"/services/{service.id}").get_data(as_text=True)
    assert "举报" not in body


def test_prohibited_page_does_not_ask_to_click_report(app, client):
    """违禁品规则页别再教用户去点"举报"。"""
    body = client.get("/prohibited").get_data(as_text=True)

    assert "正在开发中" in body
    assert "点击“举报”" not in body
    assert "点击「举报」" not in body


def test_help_page_does_not_ask_to_click_report(app, client):
    """帮助中心同理。"""
    body = client.get("/help").get_data(as_text=True)

    assert "正在开发中" in body
    assert "点击“举报”" not in body
    assert "点击「举报」" not in body


def test_report_button_removed_from_all_content_kinds(app, client):
    """服务 / 商品 / 任务三类详情页共用 content/detail.html，都要检查。"""
    owner = _user("20240001", "阿林")
    service = _service(owner.id)

    from app.models import Goods, Task

    goods = Goods(
        user_id=owner.id,
        category_id=8,
        trade_type="sell",
        title="27 寸 2K 显示器",
        description="九成新，校内自提，可现场验货。",
        price_cents=48000,
        condition="like_new",
        campus_id=1,
        location="东区宿舍",
        status="on_sale",
    )
    task = Task(
        publisher_id=owner.id,
        category_id=14,
        title="代取快递到宿舍楼下",
        description="帮忙到菜鸟驿站取两个快递，送到 3 号宿舍楼下即可。",
        finish_standard="送到宿舍楼下并拍照确认",
        reward_type="cash",
        reward_cents=500,
        deadline=now() + timedelta(days=2),
        campus_id=1,
        location="西区菜鸟驿站",
        status="open",
    )
    db.session.add_all([goods, task])
    db.session.commit()

    for url in (
        f"/services/{service.id}",
        f"/goods/{goods.id}",
        f"/tasks/{task.id}",
    ):
        response = client.get(url)
        assert response.status_code == 200, url
        assert "举报" not in response.get_data(as_text=True), f"{url} 还留着举报入口"
