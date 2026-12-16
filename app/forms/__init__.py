"""表单定义（Flask-WTF）。

服务端校验是必须的（DoD 第 3 条：不能只依赖前端）。
业务层的校验（学号唯一、密码规则、敏感词等）在 app/services/ 里做。
"""

from app.forms.auth_forms import LoginForm, RegisterForm, ChangePasswordForm  # noqa: F401

__all__ = ["LoginForm", "RegisterForm", "ChangePasswordForm"]
