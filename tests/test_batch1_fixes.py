"""第 1 批（流程阻断）回归测试：P1 / P3 / P4。

P1  接口返回体的键名（前端拿 data.id 拼订单详情页）
P3  服务端校验预约时间（必填 + 必须是未来时间）
P4  AJAX 提交失败后恢复提交按钮（前端脚本行为，见 tests/js/）
"""

from __future__ import annotations

import shutil
import subprocess
from datetime import timedelta
from pathlib import Path

import pytest

from app.extensions import db
from app.models import Service, Task
from app.models.base import now
from app.services import auth_service

PROJECT_ROOT = Path(__file__).resolve().parent.parent
JS_TEST = Path(__file__).resolve().parent / "js" / "submit_state.test.js"


# ------------------------------------------------------------
# 造数据
# ------------------------------------------------------------
def _task(publisher_id: int) -> Task:
    row = Task(
        publisher_id=publisher_id,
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
    db.session.add(row)
    db.session.commit()
    return row


def _service(owner_id: int) -> Service:
    row = Service(
        user_id=owner_id,
        category_id=1,
        title="Windows 重装服务",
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


def _book(client, service_id: int, appointment_at):
    payload = {
        "biz_type": "service",
        "biz_id": service_id,
        "requirement": "需要重装系统并安装常用软件",
        "note": "工作日下午方便",
    }
    if appointment_at is not None:
        payload["appointment_at"] = appointment_at
    return client.post("/api/orders", json=payload)


# ------------------------------------------------------------
# P1：任务接口返回体的键名
# ------------------------------------------------------------
def test_task_accept_returns_order_id_under_id(app, make_client):
    """接单接口要返回 id —— 前端拿 data.id 拼 /orders/<id>。

    早先这里返回的是 order_id，前端拼出来就成了 /orders/undefined（404）。
    """
    publisher = auth_service.register_user("20240001", "阿林", "campus123")
    task = _task(publisher.id)
    auth_service.register_user("20240002", "小周", "campus123")

    with make_client(("20240002", "campus123")) as taker:
        response = taker.post(f"/api/tasks/{task.id}/accept")
        assert response.status_code == 200
        data = response.get_json()["data"]
        assert data["id"] > 0
        assert data["order_no"]
        assert data["status"] == "active"
        # 旧键名不能再出现，避免两边混用
        assert "order_id" not in data


def test_task_submit_and_confirm_return_order_id_under_id(app, make_client):
    """提交完成、确认完成两个接口同样返回 id。"""
    publisher = auth_service.register_user("20240001", "阿林", "campus123")
    task = _task(publisher.id)
    auth_service.register_user("20240002", "小周", "campus123")

    with make_client(("20240002", "campus123")) as taker:
        accepted = taker.post(f"/api/tasks/{task.id}/accept").get_json()["data"]
        submitted = taker.post(f"/api/tasks/{task.id}/submit").get_json()["data"]
        assert submitted["id"] == accepted["id"]
        assert submitted["status"] == "confirming"

    with make_client(("20240001", "campus123")) as owner:
        confirmed = owner.post(f"/api/tasks/{task.id}/confirm").get_json()["data"]
        assert confirmed["id"] == accepted["id"]
        assert confirmed["status"] == "completed"


# ------------------------------------------------------------
# P3：预约时间必须在未来
# ------------------------------------------------------------
def test_booking_rejects_past_appointment_time(app, make_client):
    """服务端拒绝过去的时间（绕开页面直接打接口也要拦）。"""
    owner = auth_service.register_user("20240001", "阿林", "campus123")
    service = _service(owner.id)
    auth_service.register_user("20240002", "小周", "campus123")

    past = (now() - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")
    with make_client(("20240002", "campus123")) as buyer:
        response = _book(buyer, service.id, past)
        assert response.status_code == 400
        payload = response.get_json()
        assert payload["code"] == 40001
        assert "期望时间必须晚于当前时间" in payload["message"]


def test_booking_requires_appointment_time(app, make_client):
    """期望时间必填，漏传也要报错。"""
    owner = auth_service.register_user("20240001", "阿林", "campus123")
    service = _service(owner.id)
    auth_service.register_user("20240002", "小周", "campus123")

    with make_client(("20240002", "campus123")) as buyer:
        response = _book(buyer, service.id, None)
        assert response.status_code == 400
        payload = response.get_json()
        assert payload["code"] == 40001
        assert "请选择期望时间" in payload["message"]


def test_booking_accepts_future_appointment_time(app, make_client):
    """正常路径不能被上面的校验误伤。"""
    owner = auth_service.register_user("20240001", "阿林", "campus123")
    service = _service(owner.id)
    auth_service.register_user("20240002", "小周", "campus123")

    future = (now() + timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
    with make_client(("20240002", "campus123")) as buyer:
        response = _book(buyer, service.id, future)
        assert response.status_code == 200
        assert response.get_json()["data"]["status"] == "pending"


# ------------------------------------------------------------
# P4：AJAX 提交失败后按钮要能恢复
# ------------------------------------------------------------
def test_detail_page_restores_submit_button_on_failure():
    """商品下单、服务预约两个弹窗的 catch 都要恢复按钮。"""
    template = (PROJECT_ROOT / "app" / "templates" / "content" / "detail.html").read_text(
        encoding="utf-8"
    )
    assert template.count("resetSubmitState(form)") == 2

    script = (PROJECT_ROOT / "app" / "static" / "js" / "app.js").read_text(encoding="utf-8")
    assert "window.resetSubmitState" in script


@pytest.mark.skipif(shutil.which("node") is None, reason="需要 node 才能跑前端脚本测试")
def test_submit_button_is_restored_after_failed_request():
    """前端脚本行为：请求失败后按钮不再卡在禁用状态。"""
    result = subprocess.run(
        ["node", str(JS_TEST)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
