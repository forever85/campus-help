"""账号与认证相关表单。"""

from __future__ import annotations

from flask_wtf import FlaskForm
from wtforms import BooleanField, PasswordField, StringField, SubmitField
from wtforms.validators import (
    DataRequired,
    EqualTo,
    Length,
    Optional,
    Regexp,
    ValidationError,
)

from app.utils.validators import EMAIL_RE

# FR-A01：学号 6—20 位字母数字
STUDENT_NO_RE = r"^[A-Za-z0-9]{6,20}$"
# FR-A01：密码 8—32 位且同时包含字母和数字
PASSWORD_RE = r"^(?=.*[A-Za-z])(?=.*\d)[\S]{8,32}$"


def check_email(form, field):
    """邮箱格式校验（FR-A01）。

    邮箱是可选的，空白一律当没填——不该因为多打一个空格就报错。
    复用 app/utils/validators.py 的 EMAIL_RE，和服务层的 validate_email 同一口径。
    """
    value = (field.data or "").strip()
    if not value:
        return
    if not EMAIL_RE.match(value):
        raise ValidationError("邮箱格式不正确")


class RegisterForm(FlaskForm):
    """学号注册（FR-A01）。"""

    student_no = StringField(
        "学号",
        validators=[
            DataRequired(message="请填写学号"),
            Length(min=6, max=20, message="学号长度为 6—20 位"),
            Regexp(STUDENT_NO_RE, message="学号只能包含字母和数字"),
        ],
    )
    nickname = StringField(
        "昵称",
        validators=[
            DataRequired(message="请填写昵称"),
            Length(min=2, max=20, message="昵称长度为 2—20 个字符"),
        ],
    )
    email = StringField(
        "邮箱（可选，用于找回密码）",
        validators=[
            Optional(),
            Length(max=100, message="邮箱过长"),
            check_email,
        ],
    )
    password = PasswordField(
        "密码",
        validators=[
            DataRequired(message="请填写密码"),
            Length(min=8, max=32, message="密码长度为 8—32 位"),
            Regexp(PASSWORD_RE, message="密码必须同时包含字母和数字"),
        ],
    )
    password2 = PasswordField(
        "确认密码",
        validators=[
            DataRequired(message="请再次输入密码"),
            EqualTo("password", message="两次输入的密码不一致"),
        ],
    )
    # FR-A10：未勾选不可提交
    agree = BooleanField(
        "我已阅读并同意《用户协议》《隐私政策》",
        validators=[DataRequired(message="请先阅读并同意用户协议和隐私政策")],
    )
    submit = SubmitField("注册")


class LoginForm(FlaskForm):
    """登录（FR-A02）。"""

    identifier = StringField(
        "学号或邮箱",
        validators=[
            DataRequired(message="请填写学号或邮箱"),
            Length(max=100, message="过长"),
        ],
    )
    password = PasswordField(
        "密码",
        validators=[DataRequired(message="请填写密码")],
    )
    # FR-A04：记住我
    remember = BooleanField("记住我（7 天内免登录）")
    submit = SubmitField("登录")


class ChangePasswordForm(FlaskForm):
    """修改密码（FR-A07）。"""

    old_password = PasswordField(
        "原密码",
        validators=[DataRequired(message="请填写原密码")],
    )
    password = PasswordField(
        "新密码",
        validators=[
            DataRequired(message="请填写新密码"),
            Length(min=8, max=32, message="密码长度为 8—32 位"),
            Regexp(PASSWORD_RE, message="密码必须同时包含字母和数字"),
        ],
    )
    password2 = PasswordField(
        "确认新密码",
        validators=[
            DataRequired(message="请再次输入新密码"),
            EqualTo("password", message="两次输入的密码不一致"),
        ],
    )
    submit = SubmitField("确认修改")
