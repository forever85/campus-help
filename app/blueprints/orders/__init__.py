"""订单中心蓝图。订单详情与我的订单列表（FR-F02 / FR-B05）。"""

from flask import Blueprint

orders_bp = Blueprint("orders", __name__)

from app.blueprints.orders import routes  # noqa: E402,F401  (注册路由)


@orders_bp.before_request
def lazily_expire_orders():
    """6.10 兜底方案：进订单相关页面前先做一次惰性超时判定。

    定时任务没跑（比如演示当天忘了配 cron）时，界面也不会长期显示脏状态。
    条件更新 + 索引命中，开销很小。
    """
    from app.services import order_service

    order_service.expire_stale_orders()
