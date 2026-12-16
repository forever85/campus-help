"""goods 蓝图。"""

from flask import Blueprint

goods_bp = Blueprint("goods", __name__)

from app.blueprints.goods import routes  # noqa: E402,F401  (注册路由)
