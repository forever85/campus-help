"""个人资料与联系方式表单（FR-B01 资料编辑、FR-B09 联系方式与可见性）。

字段长度口径：
  * 昵称 2—20 字（与注册一致，FR-A01）；
  * 学院 30 字以内、专业 30 字以内、简介 200 字以内；
  * 年级 1—8 年级，与 schema.sql 的 CHECK 约束一致。

学号不可修改，所以表单里根本没有 student_no 这一项。
"""

from __future__ import annotations

from flask_wtf import FlaskForm
from wtforms import (
    SelectField,
    StringField,
    SubmitField,
    TextAreaField,
)
from wtforms.validators import DataRequired, Length, Optional

# 年级取 1—8（大一到大八）
GRADE_CHOICES = [("", "未填写")] + [(str(year), f"{year} 年级") for year in range(1, 9)]

# 联系方式可见性（FR-B09）
CONTACT_VISIBILITY_CHOICES = [
    ("after_order", "订单建立后可见（对方下过单后能看到）"),
    ("private", "仅自己可见"),
]


class ProfileForm(FlaskForm):
    """资料编辑（FR-B01）。学号不可改，头像单独一个接口（FR-B02）。"""

    nickname = StringField(
        "昵称",
        validators=[
            DataRequired(message="请填写昵称"),
            Length(min=2, max=20, message="昵称 2—20 个字符"),
        ],
    )
    college = StringField(
        "学院",
        validators=[Optional(), Length(max=30, message="学院最多 30 字")],
    )
    major = StringField(
        "专业",
        validators=[Optional(), Length(max=30, message="专业最多 30 字")],
    )
    grade = SelectField("年级", choices=GRADE_CHOICES, validators=[Optional()])
    bio = TextAreaField(
        "简介",
        validators=[Optional(), Length(max=200, message="简介最多 200 字")],
    )
    submit = SubmitField("保存资料")


class ContactForm(FlaskForm):
    """联系方式与可见性（FR-B09）。"""

    contact_wechat = StringField(
        "微信号",
        validators=[Optional(), Length(max=50, message="微信号最多 50 字")],
    )
    contact_qq = StringField(
        "QQ 号",
        validators=[Optional(), Length(max=20, message="QQ 号最多 20 字")],
    )
    contact_phone = StringField(
        "手机号",
        validators=[Optional(), Length(max=20, message="手机号最多 20 字")],
    )
    contact_visibility = SelectField(
        "联系方式可见性",
        choices=CONTACT_VISIBILITY_CHOICES,
        validators=[DataRequired(message="请选择联系方式可见性")],
    )
    submit = SubmitField("保存联系方式")
