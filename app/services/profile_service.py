"""个人资料与联系方式（FR-B01、FR-B09）。

这一层放三件事：
  * 资料编辑：昵称要过敏感词，保存后立即生效；
  * 联系方式：微信 / QQ / 手机号各自的格式校验；
  * 可见性：用户自己选"仅自己可见"还是"订单建立后可见"。

学号不可修改，所以这里根本没有改学号的入口（FR-B01）。
"""

from __future__ import annotations

from app.extensions import db
from app.models import User
from app.services import sensitive_service
from app.utils.errors import ValidationError
from app.utils.validators import validate_phone, validate_qq


def update_profile(
    user: User,
    nickname: str,
    college: str = "",
    major: str = "",
    grade: str | int | None = None,
    bio: str = "",
) -> User:
    """保存资料（FR-B01）。

    昵称是短字段，命中任何敏感词都要用户改（跟注册时同一口径）。
    """
    nickname = (nickname or "").strip()
    if len(nickname) < 2 or len(nickname) > 20:
        raise ValidationError("昵称 2—20 个字符")
    sensitive_service.assert_clean(nickname, "昵称")

    college = (college or "").strip() or None
    major = (major or "").strip() or None
    bio = (bio or "").strip() or None

    if college and len(college) > 30:
        raise ValidationError("学院最多 30 字")
    if major and len(major) > 30:
        raise ValidationError("专业最多 30 字")
    if bio and len(bio) > 200:
        raise ValidationError("简介最多 200 字")

    grade_value = _parse_grade(grade)

    user.nickname = nickname
    user.college = college
    user.major = major
    user.grade = grade_value
    user.bio = bio
    db.session.commit()
    return user


def update_contact(
    user: User,
    contact_wechat: str = "",
    contact_qq: str = "",
    contact_phone: str = "",
    contact_visibility: str = "after_order",
) -> User:
    """保存联系方式与可见性（FR-B09）。

    三个联系方式都可以留空；留空表示"我没填这个渠道"。
    """
    wechat = (contact_wechat or "").strip() or None
    if wechat and len(wechat) > 50:
        raise ValidationError("微信号最多 50 字")

    qq = validate_qq(contact_qq)
    phone = validate_phone(contact_phone)

    if contact_visibility not in ("private", "after_order"):
        raise ValidationError("联系方式可见性不合法")

    user.contact_wechat = wechat
    user.contact_qq = qq
    user.contact_phone = phone
    user.contact_visibility = contact_visibility
    db.session.commit()
    return user


def set_avatar(user: User, avatar_url: str | None) -> User:
    """设置头像地址（FR-B02）。上传与裁剪由 upload_service 负责。"""
    user.avatar_url = avatar_url or None
    db.session.commit()
    return user


def _parse_grade(raw) -> int | None:
    """年级：留空就是没填；填了必须是 1—8（schema.sql 的 CHECK 也是这个范围）。"""
    if raw in (None, "", "0"):
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValidationError("年级不合法") from exc
    if not 1 <= value <= 8:
        raise ValidationError("年级只能在 1—8 之间")
    return value
