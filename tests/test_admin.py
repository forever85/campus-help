"""管理后台（FR-K01—FR-K09）。

测试自己的口径：造一个密码不是种子密码的管理员来登录后台，
这样可以绕开“首次登录强制改密”，强制改密流程单独测。
"""

from __future__ import annotations

from app.extensions import db
from app.models import (
    Announcement,
    AuditLog,
    Campus,
    Category,
    Goods,
    Notification,
    SensitiveWord,
    Service,
    SystemSetting,
    Task,
    User,
)
from app.services import auth_service

ADMIN_PASSWORD = "admin12345"


def _make_admin(app, client, student_no="ADMIN00002", nickname="审核管理员"):
    """造一个管理员并登录后台。"""
    user = auth_service.register_user(student_no, nickname, "campus123")
    user.role = "admin"
    user.password_hash = auth_service.hash_password(ADMIN_PASSWORD)
    db.session.commit()

    response = client.post(
        "/admin/login",
        data={"identifier": student_no, "password": ADMIN_PASSWORD},
        follow_redirects=False,
    )
    assert response.status_code in (302, 200)
    return user


def _author() -> User:
    return auth_service.register_user("20240001", "阿林", "campus123")


def _pending_service(author: User, title="待审核的重装服务") -> Service:
    row = Service(
        user_id=author.id,
        category_id=1,
        title=title,
        description="提供系统重装与软件安装服务，可现场验货，支持上门。",
        price_type="fixed",
        price_cents=3000,
        service_mode="offline",
        campus_id=1,
        location="东区宿舍",
        available_time="周末",
        status="pending",
    )
    db.session.add(row)
    db.session.commit()
    return row


def _pending_goods(author: User, title="待审核的二手显示器", status="pending") -> Goods:
    row = Goods(
        user_id=author.id,
        category_id=8,
        trade_type="sell",
        title=title,
        description="九成新 27 寸 2K 显示器，校内自提，可现场验货。",
        price_cents=48000,
        condition="like_new",
        trade_method="pickup",
        campus_id=1,
        location="东区宿舍楼下",
        status=status,
    )
    db.session.add(row)
    db.session.commit()
    return row


# ------------------------------------------------------------
# FR-K01 管理员认证与权限
# ------------------------------------------------------------
def test_admin_login_page_renders(app, client):
    response = client.get("/admin/login")
    assert response.status_code == 200
    assert "后台登录" in response.get_data(as_text=True)


def test_guest_redirected_to_admin_login(app, client):
    response = client.get("/admin/", follow_redirects=False)
    assert response.status_code == 302
    assert "/admin/login" in response.headers["Location"]


def test_normal_user_gets_403(app, client, make_client):
    """FR-K01：普通用户访问后台返回 403。"""
    auth_service.register_user("20240001", "阿林", "campus123")

    with make_client(("20240001", "campus123")) as normal:
        response = normal.get("/admin/")
        assert response.status_code == 403


def test_normal_user_rejected_at_admin_login(app, client, make_client):
    """普通账号从后台入口登录会被拒。"""
    auth_service.register_user("20240001", "阿林", "campus123")

    with make_client() as normal:
        response = normal.post(
            "/admin/login",
            data={"identifier": "20240001", "password": "campus123"},
        )
        assert response.status_code == 403
        assert "不是管理员" in response.get_data(as_text=True)


def test_seed_admin_must_change_password(app, client):
    """FR-K01：种子管理员首次登录强制修改密码。"""
    response = client.post(
        "/admin/login",
        data={"identifier": "ADMIN00001", "password": auth_service.SEED_ADMIN_PASSWORD},
        follow_redirects=False,
    )
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/me")

    # 强制改密状态下，访问后台会被拉回个人中心
    with client.session_transaction() as sess:
        assert sess.get("must_change_password") is True

    response = client.get("/admin/", follow_redirects=False)
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/me")


def test_admin_login_logs_action(app, client):
    admin = _make_admin(app, client)
    log = (
        db.session.query(AuditLog)
        .filter(AuditLog.admin_id == admin.id, AuditLog.action == "admin_login")
        .first()
    )
    assert log is not None


# ------------------------------------------------------------
# FR-K02 数据看板
# ------------------------------------------------------------
def test_dashboard_renders(app, client):
    _make_admin(app, client)
    author = _author()
    _pending_service(author)

    response = client.get("/admin/")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "数据看板" in body
    assert "待审核内容" in body
    assert "分类分布" in body


def test_admin_stats_api(app, client):
    _make_admin(app, client)
    response = client.get("/api/admin/stats")
    assert response.status_code == 200
    data = response.get_json()["data"]
    assert "overview" in data and "pending" in data
    assert len(data["user_trend"]) == 7


# ------------------------------------------------------------
# FR-K04 内容审核
# ------------------------------------------------------------
def test_audits_page_lists_pending(app, client):
    _make_admin(app, client)
    author = _author()
    service = _pending_service(author, "待审核的重装服务")

    body = client.get("/admin/audits").get_data(as_text=True)
    assert "待审核的重装服务" in body
    assert service.title in body


def test_approve_makes_content_public(app, client):
    _make_admin(app, client)
    author = _author()
    service = _pending_service(author)

    response = client.post(
        f"/admin/audits/service/{service.id}/approve",
        data={"reason": "内容合规"},
        follow_redirects=True,
    )
    assert "已通过审核" in response.get_data(as_text=True)
    assert db.session.get(Service, service.id).status == "online"

    # 前台可见
    assert client.get(f"/services/{service.id}").status_code == 200

    # 通知发布者
    note = (
        db.session.query(Notification)
        .filter(Notification.user_id == author.id, Notification.type == "audit")
        .first()
    )
    assert note is not None

    # 写审计日志
    assert (
        db.session.query(AuditLog)
        .filter(AuditLog.action == "audit_approve", AuditLog.target_id == service.id)
        .count()
        == 1
    )


def test_approve_goods_sets_on_sale(app, client):
    """商品的“在架”状态叫 on_sale，审核通过后要落到 on_sale（FR-D09）。"""
    _make_admin(app, client)
    author = _author()
    goods = _pending_goods(author)

    response = client.post(
        f"/admin/audits/goods/{goods.id}/approve",
        data={"reason": "内容合规"},
        follow_redirects=True,
    )
    assert "已通过审核" in response.get_data(as_text=True)
    assert db.session.get(Goods, goods.id).status == "on_sale"

    # 前台可见
    assert client.get(f"/goods/{goods.id}").status_code == 200

    # 通知发布者
    note = (
        db.session.query(Notification)
        .filter(Notification.user_id == author.id, Notification.type == "audit")
        .first()
    )
    assert note is not None


def test_audits_page_lists_pending_goods(app, client):
    """商品审核队列：/admin/audits?type=goods。"""
    _make_admin(app, client)
    _pending_goods(_author(), "待审核的二手自行车")

    body = client.get("/admin/audits?type=goods").get_data(as_text=True)
    assert "待审核的二手自行车" in body


def test_reject_goods_records_reason(app, client):
    _make_admin(app, client)
    goods = _pending_goods(_author())

    client.post(
        f"/admin/audits/goods/{goods.id}/reject",
        data={"reason": "描述里含有违规词"},
        follow_redirects=True,
    )
    row = db.session.get(Goods, goods.id)
    assert row.status == "rejected"
    assert row.reject_reason == "描述里含有违规词"


def test_force_offline_goods(app, client):
    """在售商品被强制下架：on_sale -> offline。"""
    _make_admin(app, client)
    goods = _pending_goods(_author(), status="on_sale")

    client.post(
        f"/admin/audits/goods/{goods.id}/offline",
        data={"reason": "接到举报，先下架核实"},
        follow_redirects=True,
    )
    assert db.session.get(Goods, goods.id).status == "offline"


def test_restore_goods_brings_back_on_sale(app, client):
    """已下架商品恢复上架：offline -> pending -> on_sale。"""
    _make_admin(app, client)
    goods = _pending_goods(_author(), status="offline")

    response = client.post(
        f"/admin/audits/goods/{goods.id}/restore",
        data={"reason": "核实无问题"},
        follow_redirects=True,
    )
    assert "已恢复上架" in response.get_data(as_text=True)
    assert db.session.get(Goods, goods.id).status == "on_sale"


def test_admin_delete_goods_is_soft_delete(app, client):
    _make_admin(app, client)
    goods = _pending_goods(_author())

    client.post(
        f"/admin/audits/goods/{goods.id}/delete",
        data={"reason": "审核阶段直接删除"},
        follow_redirects=True,
    )
    row = db.session.get(Goods, goods.id)
    assert row.status == "deleted"
    assert row.deleted_at is not None


def test_audit_action_on_wrong_state_shows_flash(app, client):
    """状态对不上时给提示并回到审核页，不要甩一个 409 错误页。"""
    _make_admin(app, client)
    goods = _pending_goods(_author(), status="on_sale")

    response = client.post(
        f"/admin/audits/goods/{goods.id}/approve",
        data={"reason": "重复点了"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "不能变更为" in response.get_data(as_text=True)
    assert db.session.get(Goods, goods.id).status == "on_sale"


def test_reject_requires_reason(app, client):
    _make_admin(app, client)
    service = _pending_service(_author())

    response = client.post(
        f"/admin/audits/service/{service.id}/reject",
        data={"reason": ""},
        follow_redirects=True,
    )
    assert "驳回必须填写理由" in response.get_data(as_text=True)
    assert db.session.get(Service, service.id).status == "pending"


def test_reject_records_reason(app, client):
    _make_admin(app, client)
    service = _pending_service(_author())

    client.post(
        f"/admin/audits/service/{service.id}/reject",
        data={"reason": "描述里含有违规词"},
        follow_redirects=True,
    )
    row = db.session.get(Service, service.id)
    assert row.status == "rejected"
    assert row.reject_reason == "描述里含有违规词"


def test_force_offline_requires_reason(app, client):
    _make_admin(app, client)
    author = _author()
    service = _pending_service(author)
    service.status = "online"
    db.session.commit()

    response = client.post(
        f"/admin/audits/service/{service.id}/offline",
        data={"reason": ""},
        follow_redirects=True,
    )
    assert "强制下架必须填写原因" in response.get_data(as_text=True)


def test_force_offline_hides_content(app, client, make_client):
    _make_admin(app, client)
    author = _author()
    service = _pending_service(author)
    service.status = "online"
    db.session.commit()

    client.post(
        f"/admin/audits/service/{service.id}/offline",
        data={"reason": "接到举报，先下架核实"},
        follow_redirects=True,
    )
    assert db.session.get(Service, service.id).status == "offline"

    # 下架后前台不可见：管理员自己还能看，其他人看不到
    assert client.get(f"/services/{service.id}").status_code == 200
    with make_client() as guest:
        assert guest.get(f"/services/{service.id}").status_code == 404


def test_restore_brings_content_back(app, client):
    _make_admin(app, client)
    service = _pending_service(_author())
    service.status = "offline"
    db.session.commit()

    response = client.post(
        f"/admin/audits/service/{service.id}/restore",
        data={"reason": "核实无问题"},
        follow_redirects=True,
    )
    assert "已恢复上架" in response.get_data(as_text=True)
    assert db.session.get(Service, service.id).status == "online"


def test_admin_delete_is_soft_delete(app, client):
    _make_admin(app, client)
    service = _pending_service(_author())

    client.post(
        f"/admin/audits/service/{service.id}/delete",
        data={"reason": "违规内容"},
        follow_redirects=True,
    )
    row = db.session.get(Service, service.id)
    assert row.deleted_at is not None
    assert row.status == "deleted"


def test_admin_can_delete_task_by_marking_deleted_at(app, client):
    """任务的状态枚举里没有 deleted，只能打 deleted_at 标记。"""
    _make_admin(app, client)
    author = _author()
    from app.models.base import now as _now

    task = Task(
        publisher_id=author.id,
        category_id=_category_id("task", "跑腿代办"),
        title="待审核的代取快递任务",
        description="帮忙到菜鸟驿站取两个快递，送到宿舍楼下。",
        reward_type="cash",
        reward_cents=500,
        deadline=_now().replace(year=_now().year + 1),
        status="pending",
    )
    db.session.add(task)
    db.session.commit()

    client.post(
        f"/admin/audits/task/{task.id}/delete",
        data={"reason": "违规任务"},
        follow_redirects=True,
    )
    row = db.session.get(Task, task.id)
    assert row.deleted_at is not None
    assert row.status == "pending"  # 状态不变，只打标记


def test_contents_page_filters_by_status(app, client):
    _make_admin(app, client)
    author = _author()
    online = _pending_service(author, "已经上架的服务")
    online.status = "online"
    _pending_service(author, "还在待审核的服务")
    db.session.commit()

    body = client.get("/admin/contents?type=service&status=online").get_data(as_text=True)
    assert "已经上架的服务" in body
    assert "还在待审核的服务" not in body


def _category_id(biz_type: str, name: str) -> int:
    return db.session.query(Category).filter_by(biz_type=biz_type, name=name).one().id


# ------------------------------------------------------------
# FR-K03 用户管理
# ------------------------------------------------------------
def test_users_page_search(app, client):
    _make_admin(app, client)
    auth_service.register_user("20240001", "阿林", "campus123")
    auth_service.register_user("20240002", "小周", "campus123")

    body = client.get("/admin/users?q=阿林").get_data(as_text=True)
    assert "阿林" in body
    assert "小周" not in body


def test_user_detail_renders(app, client):
    _make_admin(app, client)
    user = _author()

    body = client.get(f"/admin/users/{user.id}").get_data(as_text=True)
    assert "账号资料" in body
    assert user.student_no in body


def test_mute_user(app, client):
    _make_admin(app, client)
    user = _author()

    response = client.post(
        f"/admin/users/{user.id}/status",
        data={"status": "muted", "reason": "多次爽约"},
        follow_redirects=True,
    )
    assert "账号状态已更新" in response.get_data(as_text=True)
    assert db.session.get(User, user.id).status == "muted"


def test_status_change_requires_reason(app, client):
    _make_admin(app, client)
    user = _author()

    client.post(
        f"/admin/users/{user.id}/status",
        data={"status": "muted", "reason": ""},
        follow_redirects=True,
    )
    assert db.session.get(User, user.id).status == "active"


def test_ban_user_forces_content_offline(app, client):
    """4.5：封禁用户的已发布内容强制下架。"""
    _make_admin(app, client)
    user = _author()
    service = _pending_service(user)
    service.status = "online"
    db.session.commit()

    client.post(
        f"/admin/users/{user.id}/status",
        data={"status": "banned", "reason": "涉嫌诈骗"},
        follow_redirects=True,
    )
    assert db.session.get(User, user.id).status == "banned"
    assert db.session.get(Service, service.id).status == "offline"


def test_banned_user_session_is_invalidated(app, client, make_client):
    """4.5：封禁后已有会话失效。"""
    _make_admin(app, client)
    user = _author()

    with make_client(("20240001", "campus123")) as victim:
        assert victim.get("/api/session").get_json()["data"]["authenticated"] is True

        client.post(
            f"/admin/users/{user.id}/status",
            data={"status": "banned", "reason": "违规"},
            follow_redirects=True,
        )

        # 下一次请求即失效
        assert victim.get("/api/session").get_json()["data"]["authenticated"] is False


def test_cannot_ban_admin(app, client, make_client):
    admin = _make_admin(app, client)
    other = auth_service.register_user("ADMIN00003", "另一个管理员", "campus123")
    other.role = "admin"
    db.session.commit()

    response = client.post(
        f"/admin/users/{other.id}/status",
        data={"status": "banned", "reason": "测试"},
        follow_redirects=True,
    )
    assert "不能禁言或封禁其他管理员" in response.get_data(as_text=True)


def test_adjust_credit(app, client):
    _make_admin(app, client)
    user = _author()

    response = client.post(
        f"/admin/users/{user.id}/credit",
        data={"change": -20, "reason": "恶意取消订单"},
        follow_redirects=True,
    )
    assert "信用分已调整为 80" in response.get_data(as_text=True)
    assert db.session.get(User, user.id).credit_score == 80

    from app.models import CreditLog

    log = db.session.query(CreditLog).filter_by(user_id=user.id).first()
    assert log.change == -20
    assert log.balance_after == 80


def test_credit_is_clamped_to_range(app, client):
    _make_admin(app, client)
    user = _author()
    user.credit_score = 140
    db.session.commit()

    client.post(
        f"/admin/users/{user.id}/credit",
        data={"change": 50, "reason": "奖励"},
        follow_redirects=True,
    )
    assert db.session.get(User, user.id).credit_score == 150


def test_reset_password(app, client):
    _make_admin(app, client)
    user = _author()

    response = client.post(
        f"/admin/users/{user.id}/reset-password",
        data={"reason": "用户忘记密码"},
        follow_redirects=True,
    )
    assert "临时密码" in response.get_data(as_text=True)


# ------------------------------------------------------------
# FR-K05 分类管理 / 校区管理
# ------------------------------------------------------------
def test_create_category(app, client):
    _make_admin(app, client)

    response = client.post(
        "/admin/categories",
        data={"name": "论文排版", "biz_type": "service", "icon": "bi-file-text",
              "sort_order": 50, "is_enabled": "y"},
        follow_redirects=True,
    )
    assert "分类已创建" in response.get_data(as_text=True)
    assert (
        db.session.query(Category).filter_by(name="论文排版", biz_type="service").count() == 1
    )


def test_category_name_must_be_unique_per_biz(app, client):
    _make_admin(app, client)

    response = client.post(
        "/admin/categories",
        data={"name": "系统安装", "biz_type": "service", "is_enabled": "y"},
        follow_redirects=True,
    )
    assert "不能重复" in response.get_data(as_text=True)


def test_cannot_delete_used_category(app, client):
    """FR-K05：已被使用的分类不可删除，只能停用。"""
    _make_admin(app, client)
    _pending_service(_author())  # 用了 category_id = 1（系统安装）

    response = client.post("/admin/categories/1/delete", follow_redirects=True)
    assert "不能删除" in response.get_data(as_text=True)
    assert db.session.get(Category, 1) is not None


def test_toggle_category(app, client):
    _make_admin(app, client)
    client.post("/admin/categories/1/toggle", follow_redirects=True)
    assert db.session.get(Category, 1).is_enabled == 0

    # 停用的分类不再出现在前台筛选里
    body = client.get("/services").get_data(as_text=True)
    assert "系统安装" not in body


def test_campus_create_and_toggle(app, client):
    _make_admin(app, client)

    client.post(
        "/admin/campuses",
        data={"name": "新校区", "sort_order": 50, "is_enabled": "y"},
        follow_redirects=True,
    )
    campus = db.session.query(Campus).filter_by(name="新校区").one()
    assert campus.is_enabled == 1

    client.post(f"/admin/campuses/{campus.id}/toggle", follow_redirects=True)
    assert db.session.get(Campus, campus.id).is_enabled == 0


def test_cannot_delete_used_campus(app, client):
    _make_admin(app, client)
    _pending_service(_author())  # campus_id = 1

    response = client.post("/admin/campuses/1/delete", follow_redirects=True)
    assert "不能删除" in response.get_data(as_text=True)


# ------------------------------------------------------------
# FR-J08 敏感词管理
# ------------------------------------------------------------
def test_create_sensitive_word_takes_effect(app, client):
    _make_admin(app, client)

    response = client.post(
        "/admin/words",
        data={"word": "校园贷推广", "level": "block", "category": "fraud", "is_enabled": "y"},
        follow_redirects=True,
    )
    assert "立即生效" in response.get_data(as_text=True)

    # 立即对新内容生效
    author = _author()
    service = Service(
        user_id=author.id,
        category_id=1,
        title="校园贷推广服务信息",
        description="提供校园贷推广相关的所谓咨询服务，请注意风险。",
        price_type="free",
        price_cents=0,
        service_mode="online",
        available_time="随时",
        status="pending",
    )
    db.session.add(service)
    db.session.commit()

    from app.services import publish_service
    from app.utils.errors import ValidationError

    try:
        publish_service.classify_content(service.title, service.description)
        raise AssertionError("新词条没有立即生效")
    except ValidationError:
        pass


def test_word_unique(app, client):
    _make_admin(app, client)
    client.post(
        "/admin/words",
        data={"word": "论文代写", "level": "block", "category": "prohibited", "is_enabled": "y"},
        follow_redirects=True,
    )
    assert db.session.query(SensitiveWord).filter_by(word="论文代写").count() == 1


def test_word_toggle_and_delete(app, client):
    _make_admin(app, client)
    word = db.session.query(SensitiveWord).filter_by(word="代考").one()

    client.post(f"/admin/words/{word.id}/toggle", follow_redirects=True)
    assert db.session.get(SensitiveWord, word.id).is_enabled == 0

    client.post(f"/admin/words/{word.id}/delete", follow_redirects=True)
    assert db.session.get(SensitiveWord, word.id) is None


# ------------------------------------------------------------
# FR-K07 公告管理
# ------------------------------------------------------------
def test_create_announcement(app, client):
    _make_admin(app, client)

    response = client.post(
        "/admin/announcements",
        data={"title": "考试周交易提醒", "content": "考试周请合理安排交易时间，注意保管物品。",
              "is_top": "y"},
        follow_redirects=True,
    )
    assert "公告已发布" in response.get_data(as_text=True)

    row = db.session.query(Announcement).filter_by(title="考试周交易提醒").one()
    assert row.status == "published"
    assert row.published_at is not None

    # 首页与公告列表都能看到
    assert "考试周交易提醒" in client.get("/").get_data(as_text=True)
    assert "考试周交易提醒" in client.get("/announcements").get_data(as_text=True)
    assert client.get(f"/announcements/{row.id}").status_code == 200


def test_offline_announcement_hides_it(app, client):
    _make_admin(app, client)
    client.post(
        "/admin/announcements",
        data={"title": "临时公告标题", "content": "这是一条临时公告内容。"},
        follow_redirects=True,
    )
    row = db.session.query(Announcement).filter_by(title="临时公告标题").one()

    client.post(f"/admin/announcements/{row.id}/toggle", follow_redirects=True)
    assert db.session.get(Announcement, row.id).status == "offline"
    assert client.get(f"/announcements/{row.id}").status_code == 404


# ------------------------------------------------------------
# FR-K08 系统设置
# ------------------------------------------------------------
def test_update_settings(app, client):
    _make_admin(app, client)

    response = client.post(
        "/admin/settings",
        data={
            "site_name": "校园帮测试站",
            "audit_enabled": "y",
            "page_size": 20,
            "max_daily_posts": 5,
            "min_credit": 70,
            "order_timeout_hours": 12,
            "evaluation_window_days": 5,
            "upload_max_mb": 4,
            "max_images_service": 3,
            "max_images_goods": 3,
            "max_images_task": 2,
            "contact_visibility": "after_order",
        },
        follow_redirects=True,
    )
    assert "设置已保存" in response.get_data(as_text=True)

    assert db.session.get(SystemSetting, "site_name").value == "校园帮测试站"
    assert db.session.get(SystemSetting, "min_credit").value == "70"
    assert db.session.get(SystemSetting, "audit_enabled").value == "1"

    # 记录日志
    assert (
        db.session.query(AuditLog).filter(AuditLog.action == "settings_update").count() == 1
    )


def test_settings_change_affects_publish_gate(app, client):
    """把最低信用分调到 90，信用 80 的用户就不能发布了。"""
    _make_admin(app, client)
    author = _author()
    author.credit_score = 80
    db.session.commit()

    client.post(
        "/admin/settings",
        data={
            "site_name": "校园帮",
            "audit_enabled": "y",
            "page_size": 12, "max_daily_posts": 10, "min_credit": 90,
            "order_timeout_hours": 24, "evaluation_window_days": 7, "upload_max_mb": 5,
            "max_images_service": 5, "max_images_goods": 6, "max_images_task": 3,
            "contact_visibility": "after_order",
        },
        follow_redirects=True,
    )

    from app.services import publish_service
    from app.utils.errors import PermissionDenied

    try:
        publish_service.assert_can_publish(author)
        raise AssertionError("信用分门槛没有生效")
    except PermissionDenied:
        pass


# ------------------------------------------------------------
# FR-K09 操作日志
# ------------------------------------------------------------
def test_logs_page_and_filter(app, client):
    admin = _make_admin(app, client)
    service = _pending_service(_author())
    client.post(
        f"/admin/audits/service/{service.id}/approve",
        data={"reason": "ok"},
        follow_redirects=True,
    )

    body = client.get("/admin/logs").get_data(as_text=True)
    assert "audit_approve" in body

    body = client.get(f"/admin/logs?action=audit_approve&admin_id={admin.id}").get_data(
        as_text=True
    )
    assert "审核" in body


# ------------------------------------------------------------
# 后台 JSON 接口
# ------------------------------------------------------------
def test_api_audit_endpoint(app, client):
    _make_admin(app, client)
    service = _pending_service(_author())

    response = client.post(
        f"/api/admin/audits/service/{service.id}",
        json={"action": "approve", "reason": "合规"},
    )
    assert response.status_code == 200
    assert response.get_json()["code"] == 0
    assert db.session.get(Service, service.id).status == "online"


def test_api_requires_admin(app, client, make_client):
    auth_service.register_user("20240001", "阿林", "campus123")

    with make_client(("20240001", "campus123")) as normal:
        response = normal.get("/api/admin/stats")
        assert response.status_code == 403
        assert response.get_json()["code"] == 40301
