"""内容发布与预约表单。

字段长度口径以需求文档为准（BR-18：业务校验在前，数据库约束兜底）：
  标题 5—40 字、描述 20—2000 字。
"""

from __future__ import annotations

from flask_wtf import FlaskForm
from wtforms import (
    BooleanField,
    DateField,
    DateTimeLocalField,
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


class GoodsForm(FlaskForm):
    """发布 / 编辑二手商品（FR-D01 / FR-D02）。出售与求购共用同一套字段。"""

    trade_type = SelectField(
        "类型",
        choices=[("sell", "出售"), ("buy", "求购")],
        default="sell",
        validators=[DataRequired(message="请选择类型")],
    )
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
            Length(min=10, max=2000, message="描述长度为 10—2000 字"),
        ],
    )
    price = StringField(
        "价格（元）",
        validators=[DataRequired(message="请填写价格")],
    )
    original_price = StringField(
        "原价（元，可选）",
        validators=[Optional()],
    )
    condition = SelectField(
        "成色",
        choices=[
            ("new", "全新"),
            ("like_new", "几乎全新"),
            ("good", "良好"),
            ("fair", "一般"),
        ],
        default="good",
        validators=[DataRequired(message="请选择成色")],
    )
    trade_method = SelectField(
        "交易方式",
        choices=[
            ("meetup", "当面交易"),
            ("pickup", "上门自提"),
            ("express", "快递邮寄"),
        ],
        default="meetup",
        validators=[DataRequired(message="请选择交易方式")],
    )
    campus_id = SelectField(
        "校区",
        coerce=int,
        validators=[DataRequired(message="请选择校区")],
    )
    location = StringField(
        "具体地点",
        validators=[Optional(), Length(max=100)],
    )
    image_ids = HiddenField("图片")
    publish_notice = BooleanField(
        "我已阅读发布须知，确认内容不涉及违禁品",
        validators=[DataRequired(message="请先确认发布须知")],
    )
    submit = SubmitField("提交")


class TaskForm(FlaskForm):
    """发布悬赏任务（FR-E01）。

    报酬口径：免费互助时金额记 0，现金与积分必须大于 0。
    积分只是展示标签，平台不设积分账户（BR-11）。
    """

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
    finish_standard = TextAreaField(
        "完成标准",
        validators=[
            DataRequired(message="请填写完成标准"),
            Length(min=5, max=500, message="完成标准长度为 5—500 字"),
        ],
    )
    reward_type = SelectField(
        "报酬类型",
        choices=[("cash", "现金"), ("points", "积分"), ("free", "免费互助")],
        default="cash",
        validators=[DataRequired(message="请选择报酬类型")],
    )
    reward = StringField("报酬金额", validators=[Optional()])
    deadline = DateTimeLocalField(
        "截止时间",
        format="%Y-%m-%dT%H:%M",
        validators=[DataRequired(message="请选择截止时间")],
    )
    campus_id = SelectField(
        "校区",
        coerce=int,
        validators=[DataRequired(message="请选择校区")],
    )
    location = StringField(
        "具体地点",
        validators=[Optional(), Length(max=100)],
    )
    image_ids = HiddenField("参考图片")
    publish_notice = BooleanField(
        "我已阅读发布须知，确认内容不涉及违禁品",
        validators=[DataRequired(message="请先确认发布须知")],
    )
    submit = SubmitField("提交")
