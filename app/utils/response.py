"""统一 JSON 响应。SRS 8.1 / 8.4。

所有 /api/* 接口都走这里，保证结构一致：

    {"code": 0, "message": "ok", "data": {}}
"""

from __future__ import annotations

from typing import Any

from flask import jsonify

from app.utils.errors import BusinessError

# SRS 8.4：业务码 -> HTTP 状态码
CODE_HTTP_STATUS: dict[int, int] = {
    0: 200,
    40001: 400,
    40101: 401,
    40301: 403,
    40401: 404,
    40901: 409,
    42901: 429,
    50001: 500,
}

# 业务码 -> 前端提示文案
CODE_MESSAGE: dict[int, str] = {
    0: "ok",
    40001: "请检查填写内容",
    40101: "请先登录",
    40301: "你没有权限执行此操作",
    40401: "内容不存在或已被删除",
    40901: "该内容状态已变化，请刷新后重试",
    42901: "操作太频繁，请稍后再试",
    50001: "系统开小差了，请稍后再试",
}


def build(code: int, message: str | None = None, data: Any = None) -> dict:
    """组装响应体（不包 HTTP 状态码）。"""
    return {
        "code": code,
        "message": message or CODE_MESSAGE.get(code, "未知错误"),
        "data": data if data is not None else {},
    }


def ok(data: Any = None, message: str = "ok") -> Any:
    """成功响应。"""
    return jsonify(build(0, message, data)), CODE_HTTP_STATUS[0]


def fail(code: int = 40001, message: str | None = None, data: Any = None) -> Any:
    """失败响应。HTTP 状态码与业务码一一对应。"""
    return jsonify(build(code, message, data)), CODE_HTTP_STATUS.get(code, 400)


def from_exception(exc: BusinessError) -> Any:
    """把业务异常转成失败响应。"""
    return fail(exc.code, exc.message, exc.data)
