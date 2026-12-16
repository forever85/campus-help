"""悬赏任务列表与详情。

列表页 FR-E02，详情页 FR-E03；发布与接单在第 8 步补齐。
"""

from __future__ import annotations

from app.blueprints.tasks import tasks_bp
from app.services.listing_view import render_detail, render_list


@tasks_bp.route("/tasks", endpoint="list")
def list_tasks():
    """任务列表：分类、报酬区间、截止时间、校区筛选 + 排序 + 分页。"""
    return render_list("task")


@tasks_bp.route("/tasks/<int:task_id>", endpoint="detail")
def detail(task_id: int):
    """任务详情。"""
    return render_detail("task", task_id)
