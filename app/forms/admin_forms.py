"""后台管理表单。"""

from __future__ import annotations

from flask_wtf import FlaskForm
from wtforms import (
    BooleanField,
    IntegerField,
    SelectField,
    StringField,
    SubmitField,
    TextAreaField,
)
from wtforms.validators import DataRequired, Length, NumberRange, Optional


class AuditForm(FlaskForm):
    """审核动作。目标状态由服务端决定，这里只收理由。"""

    reason = TextAreaField(
        "理由 / 备注",
        validators=[Optional(), Length(max=500, message="理由过长")],
    )
    submit = SubmitField("提交")


class RejectForm(FlaskForm):
    """驳回必须填理由（SRS 6.2）。"""

    reason = TextAreaField(
        "驳回理由",
        validators=[
            DataRequired(message="驳回必须填写理由"),
            Length(min=2, max=500, message="理由长度为 2—500 字"),
        ],
    )
    submit = SubmitField("确认驳回")


class UserStatusForm(FlaskForm):
    """账号状态操作（FR-K03 / FR-A09）。"""

    status = SelectField(
        "目标状态",
        choices=[("active", "解封／解除禁言"), ("muted", "禁言"), ("banned", "封禁")],
        validators=[DataRequired(message="请选择目标状态")],
    )
    reason = TextAreaField(
        "操作原因",
        validators=[
            DataRequired(message="必须填写操作原因"),
            Length(min=2, max=500, message="原因长度为 2—500 字"),
        ],
    )
    submit = SubmitField("确认执行")


class CreditForm(FlaskForm):
    """调整信用分（FR-K03）。"""

    change = IntegerField(
        "变动值",
        validators=[
            DataRequired(message="请填写变动值"),
            NumberRange(min=-150, max=150, message="变动值范围为 -150—150"),
        ],
    )
    reason = TextAreaField(
        "原因",
        validators=[
            DataRequired(message="必须填写原因"),
            Length(min=2, max=500, message="原因长度为 2—500 字"),
        ],
    )
    submit = SubmitField("确认调整")


class ResetPasswordForm(FlaskForm):
    """重置密码（FR-K03）。没有邮件服务，由管理员生成临时密码。"""

    reason = TextAreaField(
        "原因",
        validators=[
            DataRequired(message="必须填写原因"),
            Length(min=2, max=500, message="原因长度为 2—500 字"),
        ],
    )
    submit = SubmitField("生成临时密码")


class CategoryForm(FlaskForm):
    """分类管理（FR-K05）。"""

    name = StringField(
        "名称",
        validators=[
            DataRequired(message="请填写分类名称"),
            Length(min=1, max=20, message="名称长度为 1—20 字"),
        ],
    )
    biz_type = SelectField(
        "业务类型",
        choices=[("service", "技能服务"), ("goods", "二手商品"), ("task", "悬赏任务")],
        validators=[DataRequired(message="请选择业务类型")],
    )
    icon = StringField(
        "图标类名",
        validators=[Optional(), Length(max=50)],
    )
    sort_order = IntegerField(
        "排序",
        default=0,
        validators=[Optional(), NumberRange(min=0, max=9999, message="排序值不合法")],
    )
    is_enabled = BooleanField("启用", default=True)
    submit = SubmitField("保存")


class CampusForm(FlaskForm):
    """校区管理。"""

    name = StringField(
        "名称",
        validators=[
            DataRequired(message="请填写校区名称"),
            Length(min=1, max=20, message="名称长度为 1—20 字"),
        ],
    )
    sort_order = IntegerField(
        "排序",
        default=0,
        validators=[Optional(), NumberRange(min=0, max=9999, message="排序值不合法")],
    )
    is_enabled = BooleanField("启用", default=True)
    submit = SubmitField("保存")


class SensitiveWordForm(FlaskForm):
    """敏感词管理（FR-J08）。"""

    word = StringField(
        "词条",
        validators=[
            DataRequired(message="请填写词条"),
            Length(min=1, max=50, message="词条长度为 1—50 字"),
        ],
    )
    level = SelectField(
        "级别",
        choices=[("block", "直接拦截"), ("review", "转人工审核")],
        validators=[DataRequired(message="请选择级别")],
    )
    category = SelectField(
        "分类",
        choices=[
            ("fraud", "欺诈"),
            ("prohibited", "违禁"),
            ("copyright", "侵权"),
            ("harassment", "骚扰"),
            ("privacy", "隐私"),
            ("porn", "色情"),
            ("other", "其他"),
        ],
        validators=[DataRequired(message="请选择分类")],
    )
    is_enabled = BooleanField("启用", default=True)
    submit = SubmitField("保存")


class AnnouncementForm(FlaskForm):
    """公告管理（FR-K07）。"""

    title = StringField(
        "标题",
        validators=[
            DataRequired(message="请填写标题"),
            Length(min=2, max=80, message="标题长度为 2—80 字"),
        ],
    )
    content = TextAreaField(
        "内容",
        validators=[
            DataRequired(message="请填写内容"),
            Length(min=5, max=5000, message="内容长度为 5—5000 字"),
        ],
    )
    is_top = BooleanField("置顶")
    submit = SubmitField("保存")


class SettingsForm(FlaskForm):
    """系统设置（FR-K08）。键名与 seed.sql 保持一致，不要在代码里硬编码。"""

    site_name = StringField("站点名称", validators=[DataRequired(message="请填写站点名称")])
    audit_enabled = BooleanField("新内容先审后发")
    allow_register = BooleanField("开放注册")
    announcement_enabled = BooleanField("首页显示公告")
    sensitive_filter_enabled = BooleanField("启用敏感词过滤")

    page_size = IntegerField(
        "列表每页条数", validators=[NumberRange(min=1, max=50, message="范围为 1—50")]
    )
    max_daily_posts = IntegerField(
        "每人每日发布上限", validators=[NumberRange(min=1, max=100, message="范围为 1—100")]
    )
    min_credit = IntegerField(
        "发布与接单最低信用分", validators=[NumberRange(min=0, max=150, message="范围为 0—150")]
    )
    order_timeout_hours = IntegerField(
        "订单超时小时数", validators=[NumberRange(min=1, max=720, message="范围为 1—720")]
    )
    evaluation_window_days = IntegerField(
        "评价开放天数", validators=[NumberRange(min=1, max=60, message="范围为 1—60")]
    )
    upload_max_mb = IntegerField(
        "单张图片最大 MB", validators=[NumberRange(min=1, max=20, message="范围为 1—20")]
    )

    max_images_service = IntegerField(
        "服务最多图片数", validators=[NumberRange(min=1, max=9, message="范围为 1—9")]
    )
    max_images_goods = IntegerField(
        "商品最多图片数", validators=[NumberRange(min=1, max=9, message="范围为 1—9")]
    )
    max_images_task = IntegerField(
        "任务最多图片数", validators=[NumberRange(min=1, max=9, message="范围为 1—9")]
    )

    contact_visibility = SelectField(
        "联系方式可见策略",
        choices=[("after_order", "订单建立后可见"), ("always", "始终可见（脱敏）")],
    )
    submit = SubmitField("保存设置")
