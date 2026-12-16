"""悬赏任务：发布、编辑、取消、删除（FR-E01、FR-E07、FR-E10 基础）。

接单（FR-E04）、提交完成（FR-E05）、确认（FR-E06）在 tests/test_orders.py 覆盖
（任务接单即建单，属于订单中心）。
"""

from __future__ import annotations

from datetime import timedelta

from app.extensions import db
from app.models import Task, User
from app.models.base import now
from app.services import auth_service

# 种子分类：服务 1—7，商品 8—13，任务 14—18（跑腿代办 = 14）
TASK_CATEGORY = 14


def _deadline(days: int = 2):
    return (now() + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M")


def _register(client, student_no="20240001", nickname="阿林"):
    client.post(
        "/auth/register",
        data={
            "student_no": student_no,
            "nickname": nickname,
            "password": "campus123",
            "password2": "campus123",
            "agree": "y",
        },
    )
    return client


def _task_data(**overrides):
    data = {
        "title": "代取快递到宿舍楼下",
        "category_id": TASK_CATEGORY,
        "description": "帮忙到菜鸟驿站取两个快递，送到 3 号宿舍楼下即可。",
        "finish_standard": "送到宿舍楼下并拍照确认",
        "reward_type": "cash",
        "reward": "5",
        "deadline": _deadline(),
        "campus_id": 1,
        "location": "西区菜鸟驿站",
        "publish_notice": "y",
    }
    data.update(overrides)
    return data


def _publish(client, **overrides):
    return client.post("/tasks/new", data=_task_data(**overrides), follow_redirects=True)


def _task(publisher_id: int, **kwargs) -> Task:
    row = Task(
        publisher_id=publisher_id,
        category_id=kwargs.pop("category_id", TASK_CATEGORY),
        title=kwargs.pop("title", "代取快递到宿舍楼下"),
        description=kwargs.pop("description", "帮忙到菜鸟驿站取两个快递，送到宿舍楼下。"),
        finish_standard=kwargs.pop("finish_standard", "送到楼下并拍照"),
        reward_type=kwargs.pop("reward_type", "cash"),
        reward_cents=kwargs.pop("reward_cents", 500),
        deadline=kwargs.pop("deadline", now() + timedelta(days=2)),
        campus_id=kwargs.pop("campus_id", 1),
        location=kwargs.pop("location", "西区"),
        status=kwargs.pop("status", "open"),
        **kwargs,
    )
    db.session.add(row)
    db.session.commit()
    return row


def _current_user_id() -> int:
    return db.session.query(User).filter_by(student_no="20240001").one().id


# ------------------------------------------------------------
# FR-E01 发布
# ------------------------------------------------------------
def test_publish_task(app, client):
    _register(client)
    response = _publish(client)
    assert "已提交，等待管理员审核" in response.get_data(as_text=True)

    task = db.session.query(Task).filter_by(title="代取快递到宿舍楼下").one()
    assert task.status == "pending"
    assert task.reward_cents == 500
    assert task.finish_standard == "送到宿舍楼下并拍照确认"


def test_publish_task_free_reward_is_zero(app, client):
    _register(client)
    _publish(client, title="免费帮忙搬行李", reward_type="free", reward="")
    task = db.session.query(Task).filter_by(title="免费帮忙搬行李").one()
    assert task.reward_cents == 0
    assert task.reward_type == "free"


def test_publish_task_points_reward(app, client):
    """积分只是展示标签，平台不设积分账户（BR-11）。"""
    _register(client)
    _publish(client, title="积分互助任务测试", reward_type="points", reward="20")
    task = db.session.query(Task).filter_by(title="积分互助任务测试").one()
    assert task.reward_type == "points"
    assert task.reward_cents == 2000


def test_publish_task_cash_requires_positive(app, client):
    _register(client)
    response = _publish(client, reward_type="cash", reward="0")
    assert "大于 0" in response.get_data(as_text=True)


def test_publish_task_deadline_must_be_future(app, client):
    _register(client)
    past = (now() - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
    response = _publish(client, deadline=past)
    assert "截止时间必须晚于当前时间" in response.get_data(as_text=True)


def test_publish_task_title_too_short(app, client):
    _register(client)
    response = _publish(client, title="取件")
    assert "标题长度为 5—40 字" in response.get_data(as_text=True)


def test_publish_task_requires_finish_standard(app, client):
    _register(client)
    response = _publish(client, finish_standard="")
    assert "完成标准" in response.get_data(as_text=True)


def test_publish_task_blocked_by_sensitive_word(app, client):
    _register(client)
    response = _publish(client, title="帮忙代考包过服务")
    assert "不允许发布" in response.get_data(as_text=True)
    assert db.session.query(Task).count() == 0


def test_publish_task_requires_login(app, client):
    response = client.post("/tasks/new", data=_task_data(), follow_redirects=False)
    assert response.status_code == 302
    assert "/auth/login" in response.headers["Location"]


# ------------------------------------------------------------
# FR-E02 列表与 FR-E03 详情
# ------------------------------------------------------------
def test_task_list_shows_open_tasks(app, client):
    _register(client)
    _task(_current_user_id(), title="待接单的代取快递任务")

    body = client.get("/tasks").get_data(as_text=True)
    assert "待接单的代取快递任务" in body


def test_task_detail_visible_for_open(app, client):
    _register(client)
    task = _task(_current_user_id(), title="待接单的代取快递任务")

    response = client.get(f"/tasks/{task.id}")
    assert response.status_code == 200
    assert "待接单的代取快递任务" in response.get_data(as_text=True)


def test_task_detail_visible_after_taken(app, client):
    """任务被接单后详情页仍要能打开——订单页要能点回关联任务。"""
    _register(client)
    task = _task(_current_user_id(), status="taken")

    response = client.get(f"/tasks/{task.id}")
    assert response.status_code == 200


def test_task_detail_completed_still_visible(app, client):
    _register(client)
    task = _task(_current_user_id(), status="completed")

    response = client.get(f"/tasks/{task.id}")
    assert response.status_code == 200


# ------------------------------------------------------------
# FR-E07 取消与删除
# ------------------------------------------------------------
def test_owner_can_cancel_open_task(app, client):
    _register(client)
    task = _task(_current_user_id(), status="open")

    response = client.post(f"/tasks/{task.id}/cancel", follow_redirects=True)
    assert "任务已取消" in response.get_data(as_text=True)
    assert db.session.get(Task, task.id).status == "cancelled"


def test_cannot_cancel_taken_task(app, client):
    """已接单的任务不能直接取消，要管理员介入。"""
    _register(client)
    task = _task(_current_user_id(), status="taken")

    response = client.post(f"/tasks/{task.id}/cancel", follow_redirects=True)
    assert "已接单的任务不能直接取消" in response.get_data(as_text=True)
    assert db.session.get(Task, task.id).status == "taken"


def test_delete_task_is_soft_delete(app, client):
    """任务状态枚举里没有 deleted，只打 deleted_at 标记。"""
    _register(client)
    task = _task(_current_user_id(), status="cancelled")

    response = client.post(f"/tasks/{task.id}/delete", follow_redirects=True)
    assert "已删除" in response.get_data(as_text=True)

    row = db.session.get(Task, task.id)
    assert row.deleted_at is not None
    assert client.get(f"/tasks/{task.id}").status_code == 404


def test_cannot_delete_task_with_active_order(app, client):
    _register(client)
    task = _task(_current_user_id(), status="taken")
    taker = auth_service.register_user("20240002", "小周", "campus123")

    from app.models import Order

    db.session.add(
        Order(
            order_no="20260101-000020",
            biz_type="task",
            biz_id=task.id,
            initiator_id=taker.id,
            owner_id=task.publisher_id,
            title_snapshot=task.title,
            amount_cents=task.reward_cents,
            status="active",
        )
    )
    db.session.commit()

    response = client.post(f"/tasks/{task.id}/delete", follow_redirects=True)
    assert "还有进行中的订单" in response.get_data(as_text=True)


def test_cannot_cancel_others_task(app, client, make_client):
    _register(client)
    publisher_id = _current_user_id()
    auth_service.register_user("20240002", "小周", "campus123")
    task = _task(publisher_id, status="open")

    with make_client(("20240002", "campus123")) as other:
        response = other.post(f"/tasks/{task.id}/cancel", follow_redirects=True)
        assert "只能操作自己发布的内容" in response.get_data(as_text=True)

    assert db.session.get(Task, task.id).status == "open"


# ------------------------------------------------------------
# 我的发布
# ------------------------------------------------------------
def test_my_posts_shows_tasks(app, client):
    _register(client)
    _task(_current_user_id(), title="我发布的一个任务")

    body = client.get("/me/posts").get_data(as_text=True)
    assert "我发布的一个任务" in body
