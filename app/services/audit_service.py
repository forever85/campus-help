"""后台操作审计（BR-13）。

审核、封禁、扣分、配置修改必须记录管理员、原因、时间、IP。
业务模块在完成敏感操作后调 ``log_admin_action`` 即可。
"""

from __future__ import annotations

from typing import Any

from flask import has_request_context, request

from app.extensions import db
from app.models.system import AuditLog


def client_ip() -> str | None:
    """取客户端 IP。反向代理下优先用 X-Forwarded-For 的第一段。"""
    if not has_request_context():
        return None
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.remote_addr


def log_admin_action(
    admin_id: int | None,
    action: str,
    target_type: str | None = None,
    target_id: int | None = None,
    detail: Any = None,
    ip: str | None = None,
) -> AuditLog:
    """写一条后台操作日志。detail 传 dict 时自动转 JSON 字符串。"""
    import json

    if isinstance(detail, (dict, list)):
        detail = json.dumps(detail, ensure_ascii=False)
    elif detail is not None:
        detail = str(detail)

    entry = AuditLog(
        admin_id=admin_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        detail=detail,
        ip=ip if ip is not None else client_ip(),
    )
    db.session.add(entry)
    return entry
