"""二手商品列表与详情。

列表页 FR-D03，详情页 FR-D04；发布与下单在第 7 步补齐。
"""

from __future__ import annotations

from app.blueprints.goods import goods_bp
from app.services.listing_view import render_detail, render_list


@goods_bp.route("/goods", endpoint="list")
def list_goods():
    """商品列表：出售/求购切换、分类、成色、价格区间、校区筛选 + 排序 + 分页。"""
    return render_list("goods")


@goods_bp.route("/goods/<int:goods_id>", endpoint="detail")
def detail(goods_id: int):
    """商品详情。"""
    return render_detail("goods", goods_id)
