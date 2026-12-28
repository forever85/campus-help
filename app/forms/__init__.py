"""表单定义（Flask-WTF）。

服务端校验是必须的（DoD 第 3 条：不能只依赖前端）。
业务层的校验（学号唯一、密码规则、敏感词等）在 app/services/ 里做。
"""

from app.forms.auth_forms import ChangePasswordForm, LoginForm, RegisterForm  # noqa: F401


def error_text(form) -> str:
    """把表单各字段的校验提示拼成一句话。

    表单校验失败后如果只回一句"请检查填写内容"，用户不知道是哪一项不对；
    这里把 WTForms 攒好的每条提示原样带出来（多个用"；"隔开）。
    """
    messages = [msg for field_errors in form.errors.values() for msg in field_errors]
    return "；".join(messages) or "请检查填写内容"


__all__ = ["LoginForm", "RegisterForm", "ChangePasswordForm", "error_text"]
