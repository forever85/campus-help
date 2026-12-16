"""搜索蓝图。SRS 8.2 的 /search 与 8.3 的 /api/search。"""

from flask import Blueprint

search_bp = Blueprint("search", __name__)

from app.blueprints.search import routes  # noqa: E402,F401  (注册路由)
