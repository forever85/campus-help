"""举报处理（FR-J，完整功能在第 10 步）。

第 5 步先把后台的处理入口做通：管理员可以把举报推进到
处理中 / 已处理 / 已驳回，并附处理说明。举报的提交、证据图片、
对被举报内容的联动处置在第 10 步补齐。
"""

from __future__ import annotations

from typing import Optional

from app.extensions import db
from app.models import Report
from app.services import notify_service
from app.services.audit_service import log_admin_action
from app.services.state_service import transition_report
from app.utils.errors import ValidationError

# 后台处理动作 -> 举报目标状态
HANDLE_ACTIONS = {
    "start": ("processing", "受理"),
    "resolve": ("resolved", "已处理"),
    "reject": ("rejected", "驳回"),
}


def handle(report: Report, action: str, admin_id: int, note: Optional[str] = None) -> Report:
    """推进举报状态。

    SRS 5.10 的完整口径是“处理动作 + 对被举报内容的联动处置”，
    这里只负责举报本身的状态与留痕，联动处置由具体处理人按需再调
    moderation_service 的内容管理动作。
    """
    if action not in HANDLE_ACTIONS:
        raise ValidationError("未知的处理动作")

    target, label = HANDLE_ACTIONS[action]
    transition_report(report, target, handler_id=admin_id, note=note)

    log_admin_action(
        admin_id,
        f"report_{action}",
        "report",
        report.id,
        {"to": target, "note": note},
    )
    notify_service.notify(
        report.reporter_id,
        "report",
        "举报处理结果",
        f"你提交的举报已「{label}」。" + (f"处理说明：{note}" if note else ""),
    )
    db.session.commit()
    return report


def pending_count() -> int:
    from sqlalchemy import func

    return (
        db.session.query(func.count())
        .select_from(Report)
        .filter(Report.status == "pending")
        .scalar()
        or 0
    )
