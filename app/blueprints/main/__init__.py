"""首页与通用入口蓝图。"""

from flask import Blueprint

main_bp = Blueprint("main", __name__)

from app.blueprints.main import routes  # noqa: E402,F401  (注册路由)
