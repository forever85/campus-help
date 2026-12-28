"""URL 工具。"""

from __future__ import annotations

from flask import request


def current_target() -> str:
    """当前地址（路径 + 查询串），去掉末尾多余的 "?"。

    Werkzeug 的 ``request.full_path`` 末尾恒带 "?"——没有查询串时是 "/list?"。
    直接把它塞进 ``next=``，登录后就会跳到带问号的地址；
    这里的 "?" 还会被当成查询串的分隔符，让后面带的参数解析跑偏。

    登录后要跳回当前页的地方都用这个函数，别再用 request.full_path。
    """
    return request.full_path.rstrip("?")
