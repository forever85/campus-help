"""扩展实例。

单独成文件，避免 app/__init__.py 与模型、蓝图之间产生循环导入。
"""

from flask_login import LoginManager
from flask_sqlalchemy import SQLAlchemy
from flask_wtf import CSRFProtect

db = SQLAlchemy()

login_manager = LoginManager()
login_manager.login_view = "auth.login"
login_manager.login_message = "请先登录"
login_manager.login_message_category = "warning"
# 未登录访问受保护页面时，登录后跳回原页面
login_manager.refresh_view = True

csrf = CSRFProtect()
