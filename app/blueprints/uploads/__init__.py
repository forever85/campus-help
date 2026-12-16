"""上传相关接口。SRS 8.3。"""

from flask import Blueprint

uploads_bp = Blueprint("uploads", __name__)

from app.blueprints.uploads import routes  # noqa: E402,F401  (注册路由)
