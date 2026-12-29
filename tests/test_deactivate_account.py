"""注销账号（FR-A11）的回归测试。

覆盖：
  * 注销成功：状态转 inactive、个人信息脱敏、在架内容下架、写审计日志、会话失效；
  * 有进行中订单时不给注销；
  * 密码不对、学号不对都不给注销；
  * 后台账号（管理员/审核员）不能自助注销；
  * 多个账号都注销时，脱敏后的学号不撞唯一约束；
  * 历史订单保留，不跟着脱敏一起没了。
"""

from __future__ import annotations

from datetime import timedelta

from app.extensions import db
from app.models import AuditLog, Goods, Order, Service, Task, User
from app.models.base import now
from app.services import auth_service, order_service


# ------------------------------------------------------------
# 造数据
# ------------------------------------------------------------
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


def _goods(owner_id: int, title: str = "27 寸显示器") -> Goods:
    row = Goods(
        user_id=owner_id,
        category_id=8,
        trade_type="sell",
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


def _fill_profile(user) -> None:
    """把个人信息填满，注销后要一样一样查过去。"""
    user.email = "alin@example.edu"
    user.avatar_url = "/uploads/avatar.png"
    user.college = "计算机学院"
    user.major = "软件工程"
    user.grade = 3
    user.bio = "接单三年了，回复很快。"
    user.contact_wechat = "wx_alin_2024"
    user.contact_qq = "123456789"
    user.contact_phone = "13800138000"
    db.session.commit()


def _deactivate(client, student_no: str = "20240001", password: str = "campus123"):
    return client.post(
        "/me/deactivate",
        data={"password": password, "student_no": student_no},
        follow_redirects=True,
    )


# ------------------------------------------------------------
# 注销成功
# ------------------------------------------------------------
def test_deactivate_desensitizes_personal_info(app, make_client):
    """注销后个人信息全部脱敏。"""
    owner = _user()
    _fill_profile(owner)

    with make_client(("20240001", "campus123")) as client:
        body = _deactivate(client).get_data(as_text=True)

    assert "账号已注销" in body
    db.session.refresh(owner)
    assert owner.status == "inactive"
    assert owner.nickname == "已注销用户"
    assert owner.student_no.startswith("deleted_")
    assert owner.email is None
    assert owner.avatar_url is None
    assert owner.college is None
    assert owner.major is None
    assert owner.grade is None
    assert owner.bio is None
    assert owner.contact_wechat is None
    assert owner.contact_qq is None
    assert owner.contact_phone is None


def test_deactivate_offlines_published_content(app, make_client):
    """在架的服务、商品、任务一起下架——账号注销后没法再接单。"""
    owner = _user()
    service = _service(owner.id)
    goods = _goods(owner.id)
    task = _task(owner.id)

    with make_client(("20240001", "campus123")) as client:
        _deactivate(client)

    db.session.refresh(service)
    db.session.refresh(goods)
    db.session.refresh(task)
    assert service.status == "offline"
    assert goods.status == "offline"
    assert task.status == "cancelled"


def test_deactivate_writes_audit_log(app, make_client):
    """注销要留痕：操作人写用户自己，后台查得到。"""
    owner = _user()

    with make_client(("20240001", "campus123")) as client:
        _deactivate(client)

    entry = (
        db.session.query(AuditLog)
        .filter(AuditLog.action == "user_deactivate")
        .one()
    )
    assert entry.target_type == "user"
    assert entry.target_id == owner.id
    assert entry.admin_id == owner.id


def test_deactivate_logs_out_and_blocks_login(app, make_client):
    """注销完会话失效，原密码也登不回去。"""
    _user()

    with make_client(("20240001", "campus123")) as client:
        _deactivate(client)
        # 会话已经清掉，个人中心进不去
        response = client.get("/me")
        assert response.status_code in (302, 401)

    # 换个客户端用原学号登录：学号已脱敏，登录不上
    with make_client() as client:
        body = client.post(
            "/auth/login",
            data={"identifier": "20240001", "password": "campus123"},
            follow_redirects=True,
        ).get_data(as_text=True)
    assert "账号或密码错误" in body


# ------------------------------------------------------------
# 不给注销的情况
# ------------------------------------------------------------
def test_deactivate_blocked_by_active_order(app, make_client):
    """有进行中的订单时不能注销（FR-A11）。"""
    owner = _user()
    buyer = _user("20240002", "小周")
    service = _service(owner.id)
    order_service.create_service_order(
        service,
        buyer.id,
        appointment_at=now() + timedelta(days=1),
        requirement="需要重装系统",
    )

    with make_client(("20240001", "campus123")) as client:
        body = _deactivate(client).get_data(as_text=True)

    assert "进行中的订单" in body
    db.session.refresh(owner)
    assert owner.status == "active"


def test_deactivate_allowed_when_order_finished(app, make_client):
    """已完成的订单不算进行中，注销要给过。"""
    owner = _user()
    buyer = _user("20240002", "小周")
    service = _service(owner.id)
    order = order_service.create_service_order(
        service,
        buyer.id,
        appointment_at=now() + timedelta(days=1),
        requirement="需要重装系统",
    )
    order_service.confirm(order.id, owner.id)
    order_service.complete(order.id, owner.id)
    order_service.complete(order.id, buyer.id)
    db.session.refresh(order)
    assert order.status == "completed"

    with make_client(("20240001", "campus123")) as client:
        body = _deactivate(client).get_data(as_text=True)

    assert "账号已注销" in body
    db.session.refresh(owner)
    assert owner.status == "inactive"


def test_deactivate_requires_correct_password(app, make_client):
    """密码不对不能注销。"""
    owner = _user()

    with make_client(("20240001", "campus123")) as client:
        body = _deactivate(client, password="wrongpass1").get_data(as_text=True)

    assert "登录密码不正确" in body
    db.session.refresh(owner)
    assert owner.status == "active"


def test_deactivate_requires_matching_student_no(app, make_client):
    """学号对不上不能注销（防止拿到别人已登录的浏览器就把他号注销了）。"""
    owner = _user()

    with make_client(("20240001", "campus123")) as client:
        body = _deactivate(client, student_no="20249999").get_data(as_text=True)

    assert "学号与当前账号不一致" in body
    db.session.refresh(owner)
    assert owner.status == "active"


def test_deactivate_blocked_for_admin(app, make_client):
    """后台账号不能自助注销。"""
    admin = auth_service.register_user("ADMIN00002", "审核管理员", "campus123")
    admin.role = "admin"
    db.session.commit()

    with make_client(("ADMIN00002", "campus123")) as client:
        body = _deactivate(client, student_no="ADMIN00002").get_data(as_text=True)

    assert "不能自助注销" in body
    db.session.refresh(admin)
    assert admin.status == "active"


def test_deactivate_page_requires_login(app, client):
    """没登录进不了注销页。"""
    response = client.get("/me/deactivate")
    assert response.status_code in (302, 401)


def test_deactivate_page_renders(app, make_client):
    """注销页要说明后果，并要密码 + 学号两道确认。"""
    _user()

    with make_client(("20240001", "campus123")) as client:
        body = client.get("/me/deactivate").get_data(as_text=True)

    assert "注销账号" in body
    assert "不可逆" in body
    assert 'name="password"' in body
    assert 'name="student_no"' in body


def test_profile_page_has_deactivate_entry(app, make_client):
    """个人中心要有注销账号的入口。"""
    _user()

    with make_client(("20240001", "campus123")) as client:
        body = client.get("/me").get_data(as_text=True)

    assert "/me/deactivate" in body


# ------------------------------------------------------------
# 数据约束
# ------------------------------------------------------------
def test_desensitized_student_no_stays_unique(app, make_client):
    """两个账号都注销，脱敏后的学号不能撞唯一索引。"""
    _user("20240001", "阿林")
    _user("20240002", "小周")

    with make_client(("20240001", "campus123")) as client:
        _deactivate(client, student_no="20240001")
    with make_client(("20240002", "campus123")) as client:
        _deactivate(client, student_no="20240002")

    nos = [row.student_no for row in db.session.query(User).all()]
    assert len(nos) == len(set(nos))


def test_deactivate_keeps_order_history(app, make_client):
    """历史订单保留，用于纠纷追溯。"""
    owner = _user()
    buyer = _user("20240002", "小周")
    service = _service(owner.id)
    order = order_service.create_service_order(
        service,
        buyer.id,
        appointment_at=now() + timedelta(days=1),
        requirement="需要重装系统",
    )
    order_service.confirm(order.id, owner.id)
    order_service.complete(order.id, owner.id)
    order_service.complete(order.id, buyer.id)

    with make_client(("20240001", "campus123")) as client:
        _deactivate(client)

    kept = db.session.get(Order, order.id)
    assert kept is not None
    assert kept.owner_id == owner.id
    # 订单上的快照标题不动，追溯时还能看出当时交易的是什么
    assert kept.title_snapshot
