"""通用工具的自检：金额、分页、校验、状态机、响应结构。"""

from __future__ import annotations

import pytest

from app.utils.errors import StateConflict, ValidationError
from app.utils.money import cents_to_yuan, parse_price_input, yuan_to_cents
from app.utils.pagination import slice_for
from app.utils.response import build
from app.utils.state_machine import (
    CONTENT_MACHINE,
    GOODS_MACHINE,
    ORDER_MACHINE,
    TASK_MACHINE,
)
from app.utils.validators import (
    require_choice,
    require_int,
    require_text,
    validate_password,
    validate_student_no,
)


# ------------------------------------------------------------
# 金额
# ------------------------------------------------------------
@pytest.mark.parametrize(
    "yuan,cents",
    [("30", 3000), ("30.00", 3000), ("0.5", 50), ("0", 0), ("12.34", 1234)],
)
def test_yuan_to_cents(yuan, cents):
    assert yuan_to_cents(yuan) == cents


def test_yuan_to_cents_rejects_garbage():
    with pytest.raises(ValidationError):
        yuan_to_cents("abc")
    with pytest.raises(ValidationError):
        yuan_to_cents("-1")
    with pytest.raises(ValidationError):
        yuan_to_cents("1.234")


def test_cents_to_yuan_is_string():
    assert cents_to_yuan(3000) == "30.00"
    assert cents_to_yuan(0) == "0.00"
    assert cents_to_yuan(None) == "0.00"


def test_parse_price_input():
    assert parse_price_input("") == ("negotiable", 0)
    assert parse_price_input("0") == ("free", 0)
    assert parse_price_input("30") == ("fixed", 3000)


# ------------------------------------------------------------
# 校验
# ------------------------------------------------------------
def test_require_text_bounds():
    assert require_text("  abc  ", "标题", 2, 5) == "abc"
    with pytest.raises(ValidationError):
        require_text("a", "标题", 2, 5)
    with pytest.raises(ValidationError):
        require_text("abcdef", "标题", 2, 5)
    with pytest.raises(ValidationError):
        require_text("", "标题", 2, 5)


def test_require_int_and_choice():
    assert require_int("5", "数量", 1, 10) == 5
    with pytest.raises(ValidationError):
        require_int("11", "数量", 1, 10)
    assert require_choice("good", ("new", "good"), "成色") == "good"
    with pytest.raises(ValidationError):
        require_choice("broken", ("new", "good"), "成色")


def test_validate_password_requires_letters_and_digits():
    assert validate_password("abc12345")
    with pytest.raises(ValidationError):
        validate_password("abcdefgh")   # 没有数字
    with pytest.raises(ValidationError):
        validate_password("12345678")   # 没有字母
    with pytest.raises(ValidationError):
        validate_password("abc123")     # 少于 8 位


def test_validate_student_no():
    assert validate_student_no("20240001") == "20240001"
    with pytest.raises(ValidationError):
        validate_student_no("2024")      # 少于 6 位
    with pytest.raises(ValidationError):
        validate_student_no("2024000-1")  # 含非法字符


# ------------------------------------------------------------
# 状态机
# ------------------------------------------------------------
def test_content_machine_flow():
    assert CONTENT_MACHINE.can("pending", "online")
    assert CONTENT_MACHINE.can("rejected", "pending")
    assert CONTENT_MACHINE.can("online", "offline")
    assert not CONTENT_MACHINE.can("deleted", "online")
    assert CONTENT_MACHINE.is_terminal("deleted")


def test_goods_machine_flow():
    """商品的“在架”状态叫 on_sale，不能跟服务共用一台状态机（SRS 6.2、FR-D09）。"""
    assert GOODS_MACHINE.can("pending", "on_sale")
    assert GOODS_MACHINE.can("rejected", "pending")
    assert GOODS_MACHINE.can("on_sale", "offline")
    assert GOODS_MACHINE.can("offline", "pending")
    # 订单联动的两个状态（SRS 6.9）
    assert GOODS_MACHINE.can("on_sale", "reserved")
    assert GOODS_MACHINE.can("reserved", "sold")
    assert GOODS_MACHINE.can("reserved", "on_sale")
    assert not GOODS_MACHINE.can("pending", "online")
    assert not GOODS_MACHINE.can("deleted", "on_sale")
    assert GOODS_MACHINE.is_terminal("deleted")


def test_order_machine_flow():
    assert ORDER_MACHINE.can("pending", "active")
    assert ORDER_MACHINE.can("confirming", "active")     # 需求方驳回完成
    assert not ORDER_MACHINE.can("completed", "cancelled")
    assert ORDER_MACHINE.is_terminal("expired")


def test_task_machine_flow():
    assert TASK_MACHINE.can("open", "taken")
    assert TASK_MACHINE.can("taken", "submitted")
    assert TASK_MACHINE.can("submitted", "taken")         # 发布者驳回
    assert not TASK_MACHINE.can("open", "completed")


def test_illegal_transition_raises_409():
    with pytest.raises(StateConflict) as excinfo:
        ORDER_MACHINE.assert_can("completed", "active")
    assert excinfo.value.code == 40901


# ------------------------------------------------------------
# 分页与响应
# ------------------------------------------------------------
def test_slice_for():
    page = slice_for(list(range(10)), page=2, page_size=3)
    assert page.items == [3, 4, 5]
    assert page.total == 10
    assert page.pages == 4
    assert page.has_prev is True
    assert page.has_next is True


def test_response_structure():
    """SRS 8.1：统一返回 {code, message, data}。"""
    payload = build(0, "ok", {"a": 1})
    assert payload == {"code": 0, "message": "ok", "data": {"a": 1}}
    payload = build(40401)
    assert payload["code"] == 40401
    assert payload["message"] == "内容不存在或已被删除"
