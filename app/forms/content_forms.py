"""内容发布与预约表单。

字段长度口径以需求文档为准（BR-18：业务校验在前，数据库约束兜底）：
  标题 5—40 字、描述 20—2000 字。
"""

from __future__ import annotations

from flask_wtf import FlaskForm
from wtforms import (
    BooleanField,
    DateField,
    HiddenField,
    SelectField,
    StringField,
    SubmitField,
    TextAreaField,
)
from wtforms.validators import DataRequired, Length, Optional


class ServiceForm(FlaskForm):
    """发布 / 编辑技能服务（FR-C02 / FR-C03）。"""

    title = StringField(
        "标题",
        validators=[
            DataRequired(message="请填写标题"),
            Length(min=5, max=40, message="标题长度为 5—40 字"),
        ],
    )
    category_id = SelectField(
        "分类",
        coerce=int,
        validators=[DataRequired(message="请选择分类")],
    )
    description = TextAreaField(
        "描述",
        validators=[
            DataRequired(message="请填写描述"),
            Length(min=20, max=2000, message="描述长度为 20—2000 字"),
        ],
    )
    price_type = SelectField(
        "价格类型",
        choices=[("fixed", "一口价"), ("free", "免费"), ("negotiable", "面议")],
        default="fixed",
    )
    price = StringField("价格（元）", validators=[Optional()])
    service_mode = SelectField(
        "服务方式",
        choices=[("offline", "线下"), ("online", "线上"), ("both", "线上线下均可")],
        default="offline",
    )
    available_time = StringField(
        "可服务时间",
        validators=[DataRequired(message="请填写可服务时间"), Length(max=100)],
    )
    campus_id = SelectField(
        "校区",
        coerce=int,
        validators=[Optional()],
    )
    location = StringField(
        "具体地点",
        validators=[Optional(), Length(max=100)],
    )
    tags = StringField(
        "标签",
        validators=[Optional(), Length(max=200, message="标签过长")],
    )
    image_ids = HiddenField("图片")
    # 发布须知确认
    publish_notice = BooleanField(
        "我已阅读发布须知，确认内容不涉及违禁品",
        validators=[DataRequired(message="请先确认发布须知")],
    )
    submit = SubmitField("提交")


class BookingForm(FlaskForm):
    """服务预约（FR-C06）。"""

    appointment_at = DateField(
        "期望时间",
        validators=[DataRequired(message="请选择期望时间")],
    )
    requirement = TextAreaField(
        "需求说明",
        validators=[
            DataRequired(message="请填写需求说明"),
            Length(min=5, max=500, message="需求说明长度为 5—500 字"),
        ],
    )
    note = TextAreaField(
        "备注",
        validators=[Optional(), Length(max=500, message="备注过长")],
    )
    submit = SubmitField("提交预约")
