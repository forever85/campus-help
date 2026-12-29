"""第 3 批（体验）+ 两个漏项的回归测试。

P9  公告锚点能跳到对应的卡片
P10 注册页的协议是链接
P12 错误页不显示内部业务码
P14 价格区间写反要有提示；页码越界要收敛
P8  订单列表的角色按业务类型分（FR-B05）
"""

from __future__ import annotations

import re
from datetime import timedelta
from pathlib import Path

from app.extensions import db
from app.models import Goods, Service, Task
from app.models.base import now
from app.services import auth_service, order_service
from app.utils.pagination import clamp_page, slice_for

PROJECT_ROOT = Path(__file__).resolve().parent.parent


# ------------------------------------------------------------
# 造数据
# ------------------------------------------------------------
def _service(owner_id: int, title: str = "Windows 重装服务", price_cents: int = 3000) -> Service:
    row = Service(
        user_id=owner_id,
        category_id=1,
        title=title,
        description="提供系统重装与软件安装服务，可现场验货。",
        price_type="fixed",
        price_cents=price_cents,
        service_mode="offline",
        campus_id=1,
        location="东区宿舍",
        available_time="周末",
        status="online",
    )
    db.session.add(row)
    db.session.commit()
    return row


def _goods(owner_id: int, title: str, trade_type: str = "sell") -> Goods:
    row = Goods(
        user_id=owner_id,
        category_id=8,
        trade_type=trade_type,
        title=title,
        description="九成新，校内自提，可现场验货。",
        price_cents=48000,
        condition="like_new",
        campus_id=1,
        location="东区宿舍",
        status="on_sale",
    )
    db.session.add(row)
    db.session.commit()
    return row


def _task(publisher_id: int, title: str = "代取快递到宿舍楼下") -> Task:
    row = Task(
        publisher_id=publisher_id,
        category_id=14,
        title=title,
        description="帮忙到菜鸟驿站取两个快递，送到 3 号宿舍楼下即可。",
        finish_standard="送到宿舍楼下并拍照确认",
        reward_type="cash",
        reward_cents=500,
        deadline=now() + timedelta(days=2),
        campus_id=1,
        location="西区菜鸟驿站",
        status="open",
    )
    db.session.add(row)
    db.session.commit()
    return row


# ------------------------------------------------------------
# P9：公告链接点得动
# ------------------------------------------------------------
def test_home_announcement_links_open_the_detail_page(app, client):
    """首页公告标题必须链到详情页。

    之前链的是 ``/`` 加 ``#announcement-N`` 锚点，而那个锚点就在链接自己所在的
    那一行上——点下去只是原地不动，看起来就是"点了没反应"。
    """
    body = client.get("/").get_data(as_text=True)

    assert 'href="/#announcement-' not in body, "首页公告不能只指向本页锚点"

    links = re.findall(r'href="(/announcements/\d+)"', body)
    assert links, "首页应该有公告详情链接"

    for href in links:
        response = client.get(href)
        assert response.status_code == 200, f"{href} 打不开"
        assert "公告" in response.get_data(as_text=True)


def test_home_announcement_list_is_reachable(app, client):
    """首页要能进公告列表页，不然超过 3 条的公告没人看得到。"""
    body = client.get("/").get_data(as_text=True)

    assert 'href="/announcements"' in body
    assert client.get("/announcements").status_code == 200


# ------------------------------------------------------------
# P10：注册页的协议是链接
# ------------------------------------------------------------
def test_register_page_links_to_terms_and_privacy(app, client):
    body = client.get("/auth/register").get_data(as_text=True)
    assert 'href="/terms"' in body
    assert 'href="/privacy"' in body
    # 协议页本身能打开
    assert client.get("/terms").status_code == 200
    assert client.get("/privacy").status_code == 200


# ------------------------------------------------------------
# P12：错误页不显示内部业务码
# ------------------------------------------------------------
def test_error_page_hides_internal_business_code(app, make_client):
    """业务码（40001 之类）是给程序看的，不该当主标题摆给用户。"""
    auth_service.register_user("20240001", "阿林", "campus123")
    with make_client(("20240001", "campus123")) as user:
        response = user.post(
            "/orders/999999/appeal",
            data={"reason": "测试申诉理由够长了"},
            follow_redirects=True,
        )
    body = response.get_data(as_text=True)

    assert "40001" not in body
    assert "40401" not in body
    # 但具体原因还是要说清楚
    assert "订单不存在" in body
    assert "操作没有完成" in body


# ------------------------------------------------------------
# P14：价格区间写反 + 页码越界
# ------------------------------------------------------------
def test_price_range_min_greater_than_max_shows_hint(app, client):
    """下限大于上限时给提示，别只丢一个空列表。"""
    body = client.get("/services?min_price=100&max_price=10").get_data(as_text=True)
    assert "下限不能大于上限" in body
    assert "筛选条件写反了" in body


def test_price_range_valid_is_unaffected(app, client):
    body = client.get("/services?min_price=10&max_price=100").get_data(as_text=True)
    assert "下限不能大于上限" not in body


def test_clamp_page_limits_page_number():
    assert clamp_page(99, total=0, page_size=12) == 1
    assert clamp_page(99, total=8, page_size=12) == 1
    assert clamp_page(99, total=30, page_size=12) == 3
    assert clamp_page(0, total=30, page_size=12) == 1
    assert clamp_page(2, total=30, page_size=12) == 2


def test_out_of_range_page_falls_back_to_last_page(app, client):
    """page=99 但只有 3 页时，应该显示最后一页，而不是空列表。"""
    owner = auth_service.register_user("20240001", "阿林", "campus123")
    for index in range(13):
        _service(owner.id, title=f"服务 {index:02d}")

    body = client.get("/services?page=99&page_size=5").get_data(as_text=True)
    assert "服务 " in body          # 有内容，不是空列表
    assert "第 3 / 3 页" in body     # 页码收敛到最后一页
    assert "共 13 条" in body


def test_slice_for_clamps_out_of_range():
    """内存分页同样要收敛页码。"""
    page = slice_for([1, 2, 3], page=99, page_size=2)
    assert page.page == 2
    assert page.items == [3]


# ------------------------------------------------------------
# P8：订单列表的角色按业务类型分（FR-B05）
# ------------------------------------------------------------
def _four_orders(owner_id: int, buyer_id: int):
    """造三类业务各一笔订单，返回订单列表。"""
    service = _service(owner_id)
    service_order = order_service.create_service_order(
        service,
        buyer_id,
        appointment_at=now() + timedelta(days=1),
        requirement="需要重装系统",
    )
    task = _task(owner_id)
    task_order = order_service.accept_task(task.id, buyer_id)
    selling = _goods(owner_id, "27 寸显示器", trade_type="sell")
    sell_order = order_service.create_goods_order(selling, buyer_id)
    wanted = _goods(owner_id, "求购一台自行车", trade_type="buy")
    buy_order = order_service.create_goods_order(wanted, buyer_id)
    return [service_order, task_order, sell_order, buy_order]


def test_role_labels_short_by_business_type(app):
    """FR-B05 原文："我买入/我卖出""我预约/被预约""我接单/我发布"。

    直接测服务层：整页文本里筛选下拉也有这些词，只搜页面会假通过。
    """
    owner = auth_service.register_user("20240001", "阿林", "campus123")
    buyer = auth_service.register_user("20240002", "小周", "campus123")
    service_order, task_order, sell_order, buy_order = _four_orders(owner.id, buyer.id)
    orders = [service_order, task_order, sell_order, buy_order]

    as_buyer = order_service.role_labels_short(orders, buyer.id)
    assert as_buyer[service_order.id] == "我预约"
    assert as_buyer[task_order.id] == "我接单"
    assert as_buyer[sell_order.id] == "我买入"
    # 求购方向：我回应了求购，所以我这边是卖家
    assert as_buyer[buy_order.id] == "我卖出"

    as_owner = order_service.role_labels_short(orders, owner.id)
    assert as_owner[service_order.id] == "被预约"
    assert as_owner[task_order.id] == "我发布"
    assert as_owner[sell_order.id] == "我卖出"
    assert as_owner[buy_order.id] == "我求购"


def _orders_body_without_filters(body: str) -> str:
    """把筛选下拉去掉。

    下拉里的角色名（我预约 / 我发布 …）跟订单行里的是同一批词，
    不剔掉的话断言会落在下拉上，测不出订单行到底显示了什么。
    """
    return re.sub(r"<select.*?</select>", "", body, flags=re.S)


def test_orders_list_drops_generic_role_words(app, make_client):
    """列表页不再出现"我发起/我接收"这种跟业务无关的说法。"""
    owner = auth_service.register_user("20240001", "阿林", "campus123")
    buyer = auth_service.register_user("20240002", "小周", "campus123")
    _four_orders(owner.id, buyer.id)

    with make_client(("20240002", "campus123")) as buyer_client:
        body = buyer_client.get("/me/orders").get_data(as_text=True)
    body = _orders_body_without_filters(body)

    assert "我发起" not in body
    assert "我接收" not in body
    assert "我预约" in body
    assert "我买入" in body


def test_orders_list_shows_publisher_side(app, make_client):
    """服务者是发布者那一方 -> 被预约；任务发布者 -> 我发布。"""
    owner = auth_service.register_user("20240001", "阿林", "campus123")
    buyer = auth_service.register_user("20240002", "小周", "campus123")
    _four_orders(owner.id, buyer.id)

    with make_client(("20240001", "campus123")) as owner_client:
        body = owner_client.get("/me/orders").get_data(as_text=True)
    body = _orders_body_without_filters(body)

    assert "被预约" in body
    assert "我发布" in body



# ------------------------------------------------------------
# 后台三处 flash：跟用户侧改密（P17）保持一致
# ------------------------------------------------------------
def _login_admin(app, client) -> None:
    admin = auth_service.register_user("ADMIN00002", "审核管理员", "campus123")
    admin.role = "admin"
    admin.password_hash = auth_service.hash_password("admin12345")
    db.session.commit()
    client.post(
        "/admin/login",
        data={"identifier": "ADMIN00002", "password": "admin12345"},
    )


def test_admin_status_form_error_is_specific(app, client):
    """禁言：没填原因要说清楚是哪一项。"""
    _login_admin(app, client)
    target = auth_service.register_user("20240001", "阿林", "campus123")

    response = client.post(
        f"/admin/users/{target.id}/status",
        data={"status": "muted", "reason": ""},
        follow_redirects=True,
    )
    body = response.get_data(as_text=True)
    assert "必须填写操作原因" in body
    assert "请检查填写内容" not in body


def test_admin_credit_form_error_is_specific(app, client):
    """调整信用分：超出范围要说出来。"""
    _login_admin(app, client)
    target = auth_service.register_user("20240001", "阿林", "campus123")

    response = client.post(
        f"/admin/users/{target.id}/credit",
        data={"change": 200, "reason": "越界的变动值"},
        follow_redirects=True,
    )
    body = response.get_data(as_text=True)
    assert "变动值范围为 -150—150" in body
    assert "请检查填写内容" not in body


def test_admin_reset_password_form_error_is_specific(app, client):
    """重置密码：没填原因要说清楚。"""
    _login_admin(app, client)
    target = auth_service.register_user("20240001", "阿林", "campus123")

    response = client.post(
        f"/admin/users/{target.id}/reset-password",
        data={"reason": ""},
        follow_redirects=True,
    )
    body = response.get_data(as_text=True)
    assert "必须填写原因" in body
    assert "请检查填写内容" not in body
