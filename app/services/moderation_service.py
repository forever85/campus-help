"""内容审核与后台内容管理（FR-K01、FR-K04、FR-J01—FR-J03）。

所有状态变更都走 state_service.transition_content（BR-15），
所有敏感操作都写 audit_logs（BR-13），并通知发布者。
"""

from __future__ import annotations

from typing import Any, Optional

from app.extensions import db
from app.models import Goods, Service, Task
from app.services import notify_service
from app.services.audit_service import log_admin_action
from app.services.publish_service import ONLINE_STATUS
from app.services.state_service import transition_content
from app.utils.errors import NotFound, ValidationError

BIZ_MODELS = {"service": Service, "goods": Goods, "task": Task}

BIZ_LABELS = {"service": "技能服务", "goods": "二手商品", "task": "悬赏任务"}


def get_content(biz_type: str, content_id: int) -> Any:
    """按业务类型取内容行。"""
    model = BIZ_MODELS.get(biz_type)
    if model is None:
        raise ValidationError("业务类型不合法")
    obj = db.session.get(model, content_id)
    if obj is None:
        raise NotFound("内容不存在或已被删除")
    return obj


def approve(biz_type: str, content_id: int, admin_id: int, note: Optional[str] = None) -> Any:
    """审核通过：待审核 -> 已上架 / 在售 / 待接单。"""
    obj = get_content(biz_type, content_id)
    target = ONLINE_STATUS[biz_type]
    transition_content(obj, target, operator_id=admin_id, action="approve", note=note)
    log_admin_action(admin_id, "audit_approve", biz_type, content_id, {"to": target})
    notify_service.notify(
        _owner_id(obj),
        "audit",
        "内容审核通过",
        f"你发布的「{obj.title}」已通过审核，现在可以在前台看到了。",
        link=_public_link(biz_type, content_id),
    )
    db.session.commit()
    return obj


def reject(biz_type: str, content_id: int, admin_id: int, reason: str) -> Any:
    """驳回：待审核 -> 已驳回，必须填写理由（SRS 6.2）。"""
    if not (reason or "").strip():
        raise ValidationError("驳回必须填写理由")
    obj = get_content(biz_type, content_id)
    transition_content(obj, "rejected", operator_id=admin_id, action="reject", note=reason)
    log_admin_action(admin_id, "audit_reject", biz_type, content_id, {"reason": reason})
    notify_service.notify(
        _owner_id(obj),
        "audit",
        "内容被驳回",
        f"你发布的「{obj.title}」未通过审核：{reason}。修改后可以重新提交。",
        link="/me",
    )
    db.session.commit()
    return obj


def force_offline(biz_type: str, content_id: int, admin_id: int, reason: str) -> Any:
    """强制下架：已上架 -> 已下架；任务则取消。

    后台强制下架必须填写原因并通知发布者（SRS 6.2）。
    """
    if not (reason or "").strip():
        raise ValidationError("强制下架必须填写原因")
    obj = get_content(biz_type, content_id)

    target = "cancelled" if biz_type == "task" else "offline"
    transition_content(obj, target, operator_id=admin_id, action="force_offline", note=reason)

    log_admin_action(admin_id, "force_offline", biz_type, content_id, {"reason": reason})
    notify_service.notify(
        _owner_id(obj),
        "audit",
        "内容已被下架",
        f"你发布的「{obj.title}」已被管理员下架，原因：{reason}。",
        link="/me",
    )
    db.session.commit()
    return obj


def restore(biz_type: str, content_id: int, admin_id: int, note: Optional[str] = None) -> Any:
    """恢复上架：已下架 / 已驳回 -> 待审核 -> 已上架。

    状态机里已下架只能回到待审核，而管理员执行“恢复”的意图是直接放回前台，
    所以这里连着走两步（两步都必须合法），只记一条审计日志。
    """
    obj = get_content(biz_type, content_id)

    if obj.status in ("rejected", "offline"):
        transition_content(obj, "pending", operator_id=admin_id, action="restore")
        transition_content(
            obj, ONLINE_STATUS[biz_type], operator_id=admin_id, action="restore"
        )
    else:
        raise ValidationError("当前状态不需要恢复")

    log_admin_action(admin_id, "restore", biz_type, content_id, {"note": note})
    notify_service.notify(
        _owner_id(obj),
        "audit",
        "内容已恢复",
        f"你发布的「{obj.title}」已恢复上架。",
        link=_public_link(biz_type, content_id),
    )
    db.session.commit()
    return obj


def delete_content(biz_type: str, content_id: int, admin_id: int, reason: str) -> Any:
    """后台删除（软删除，BR-14）。

    注意：tasks 的状态枚举里没有 deleted（见 schema.sql），
    所以任务只打 deleted_at 标记，不改状态。
    """
    if not (reason or "").strip():
        raise ValidationError("删除必须填写原因")
    obj = get_content(biz_type, content_id)

    if biz_type in ("service", "goods"):
        transition_content(obj, "deleted", operator_id=admin_id, action="admin_delete", note=reason)
    else:
        from app.models.base import now

        obj.deleted_at = now()

    log_admin_action(admin_id, "delete_content", biz_type, content_id, {"reason": reason})
    notify_service.notify(
        _owner_id(obj),
        "audit",
        "内容已被删除",
        f"你发布的「{obj.title}」已被管理员删除，原因：{reason}。",
        link="/me",
    )
    db.session.commit()
    return obj


def _owner_id(obj) -> int:
    return getattr(obj, "user_id", None) or getattr(obj, "publisher_id")


def _public_link(biz_type: str, content_id: int) -> str:
    prefix = {"service": "services", "goods": "goods", "task": "tasks"}[biz_type]
    return f"/{prefix}/{content_id}"


def pending_contents_breakdown() -> dict:
    """待审核数量，按业务类型分。"""
    return {
        biz_type: db.session.query(model)
        .filter(model.status == "pending")
        .count()
        for biz_type, model in BIZ_MODELS.items()
    }
