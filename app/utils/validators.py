"""字段校验（BR-18：业务校验在前，数据库约束兜底）。

要求：
  * 校验范围以需求文档为准，允许比数据库 CHECK 更宽，不得更严；
  * 统一抛 ValidationError（40001），由全局错误处理器转成统一响应；
  * 各模块的表单校验请复用这里的函数，不要各写各的。
"""

from __future__ import annotations

import re
from typing import Any, Iterable

from app.utils.errors import ValidationError

STUDENT_NO_RE = re.compile(r"^[A-Za-z0-9]{6,20}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^1[3-9]\d{9}$")
QQ_RE = re.compile(r"^[1-9]\d{4,11}$")


def require_text(
    value: Any,
    field: str = "内容",
    min_len: int = 1,
    max_len: int | None = None,
    required: bool = True,
    strip: bool = True,
) -> str | None:
    """文本校验。min_len / max_len 按字符数（trim 后）算。"""
    if value is None:
        value = ""
    text = str(value).strip() if strip else str(value)
    if not text:
        if required:
            raise ValidationError(f"{field}不能为空")
        return None
    if len(text) < min_len:
        raise ValidationError(f"{field}至少 {min_len} 个字符")
    if max_len is not None and len(text) > max_len:
        raise ValidationError(f"{field}最多 {max_len} 个字符")
    return text


def require_int(
    value: Any,
    field: str = "数值",
    minimum: int | None = None,
    maximum: int | None = None,
    required: bool = True,
) -> int | None:
    """整数校验。"""
    if value is None or value == "":
        if required:
            raise ValidationError(f"{field}不能为空")
        return None
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"{field}必须是整数") from exc
    if minimum is not None and number < minimum:
        raise ValidationError(f"{field}不能小于 {minimum}")
    if maximum is not None and number > maximum:
        raise ValidationError(f"{field}不能大于 {maximum}")
    return number


def require_choice(
    value: Any,
    choices: Iterable[str],
    field: str = "选项",
    required: bool = True,
) -> str | None:
    """枚举校验。"""
    choices = tuple(choices)
    if value is None or value == "":
        if required:
            raise ValidationError(f"{field}不能为空")
        return None
    text = str(value).strip()
    if text not in choices:
        raise ValidationError(f"{field}取值不合法")
    return text


def require_bool(value: Any, field: str = "开关") -> bool:
    """布尔值解析（表单里的 "on" / "1" / True）。"""
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).strip().lower() in {"1", "true", "on", "yes"}


def validate_student_no(value: Any) -> str:
    """FR-A01：学号 6—20 位字母数字。"""
    text = require_text(value, "学号", 6, 20)
    assert text is not None
    if not STUDENT_NO_RE.match(text):
        raise ValidationError("学号只能包含字母和数字，长度 6—20 位")
    return text


def validate_nickname(value: Any) -> str:
    """FR-A01：昵称 2—20 字符。"""
    text = require_text(value, "昵称", 2, 20)
    assert text is not None
    return text


def validate_password(value: Any) -> str:
    """FR-A01：密码 8—32 位且同时包含字母和数字。"""
    text = require_text(value, "密码", 8, 32, strip=False)
    assert text is not None
    has_letter = any(ch.isalpha() for ch in text)
    has_digit = any(ch.isdigit() for ch in text)
    if not (has_letter and has_digit):
        raise ValidationError("密码必须同时包含字母和数字")
    return text


def validate_email(value: Any, required: bool = False) -> str | None:
    """邮箱校验。"""
    if value is None or str(value).strip() == "":
        if required:
            raise ValidationError("邮箱不能为空")
        return None
    text = str(value).strip()
    if not EMAIL_RE.match(text):
        raise ValidationError("邮箱格式不正确")
    return text


def validate_phone(value: Any, required: bool = False) -> str | None:
    """手机号校验（11 位大陆号码）。"""
    if value is None or str(value).strip() == "":
        if required:
            raise ValidationError("手机号不能为空")
        return None
    text = str(value).strip()
    if not PHONE_RE.match(text):
        raise ValidationError("手机号格式不正确")
    return text


def validate_qq(value: Any, required: bool = False) -> str | None:
    """QQ 号校验（5—12 位，不以 0 开头）。"""
    if value is None or str(value).strip() == "":
        if required:
            raise ValidationError("QQ 不能为空")
        return None
    text = str(value).strip()
    if not QQ_RE.match(text):
        raise ValidationError("QQ 号格式不正确")
    return text
