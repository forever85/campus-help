"""个人中心蓝图。第 1 步只放资料占位页与修改密码，其余在第 9 步补齐。"""

from flask import Blueprint

users_bp = Blueprint("users", __name__)

from app.blueprints.users import routes  # noqa: E402,F401  (注册路由)
