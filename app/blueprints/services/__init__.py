"""services 蓝图。"""

from flask import Blueprint

services_bp = Blueprint("services", __name__)

from app.blueprints.services import routes  # noqa: E402,F401  (注册路由)
