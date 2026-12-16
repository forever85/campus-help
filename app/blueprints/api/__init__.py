"""跨模块复用的 JSON 接口。SRS 8.3。

各业务模块自己的接口放在各自的蓝图里，这里只放“多个模块都要用”的：
分类、校区、搜索等。
"""

from flask import Blueprint

api_bp = Blueprint("api", __name__)

from app.blueprints.api import routes  # noqa: E402,F401  (注册路由)
