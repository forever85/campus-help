"""技能服务列表与详情。

列表页 FR-C04，详情页 FR-C05；发布与预约在第 4 步补齐。
"""

from __future__ import annotations

from app.blueprints.services import services_bp
from app.services.listing_view import render_detail, render_list


@services_bp.route("/services", endpoint="list")
def list_services():
    """服务列表：分类、校区、价格类型、价格区间、服务方式筛选 + 排序 + 分页。"""
    return render_list("service")


@services_bp.route("/services/<int:service_id>", endpoint="detail")
def detail(service_id: int):
    """服务详情。"""
    return render_detail("service", service_id)
