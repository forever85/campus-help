"""金额处理。SRS 8.1：数据库以“分”存整数，JSON 接口统一返回“元”的字符串。

前端拿到的是 "30.00" 这种字符串，不做浮点运算，避免精度误差。
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from app.utils.errors import ValidationError

_PRICE_RE = re.compile(r"^\d{1,8}(\.\d{1,2})?$")


def yuan_to_cents(value: str | int | float | Decimal | None) -> int:
    """元 -> 分（整数）。

    非法输入抛 ValidationError；小数按四舍五入到分。
    """
    if value is None or value == "":
        raise ValidationError("金额不能为空")
    if isinstance(value, bool):  # bool 是 int 的子类，单独挡掉
        raise ValidationError("金额格式不正确")
    if isinstance(value, int):
        return value * 100
    if isinstance(value, float):
        value = f"{value:.2f}"
    text_value = str(value).strip()
    if not _PRICE_RE.match(text_value):
        raise ValidationError("金额格式不正确，最多两位小数")
    try:
        amount = Decimal(text_value)
    except InvalidOperation as exc:  # pragma: no cover - 正则已挡住大部分
        raise ValidationError("金额格式不正确") from exc
    cents = int((amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if cents < 0:
        raise ValidationError("金额不能为负数")
    return cents


def cents_to_yuan(cents: int | None) -> str:
    """分 -> 元字符串，如 3000 -> "30.00"。"""
    if cents is None:
        return "0.00"
    sign = "-" if cents < 0 else ""
    cents = abs(int(cents))
    return f"{sign}{cents // 100}.{cents % 100:02d}"


def parse_price_input(raw: str | None) -> tuple[str, int]:
    """解析价格表单。

    返回 (price_type, price_cents)：
      - 空值            -> ("negotiable", 0)   价格面议
      - 0 元            -> ("free", 0)
      - 正数            -> ("fixed", 分)
    """
    text_value = (raw or "").strip()
    if not text_value:
        return "negotiable", 0
    cents = yuan_to_cents(text_value)
    if cents == 0:
        return "free", 0
    return "fixed", cents
