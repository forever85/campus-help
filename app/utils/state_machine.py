"""通用状态机（BR-15）。

BR-15：内容与订单的所有状态变更只能通过服务端服务层的状态机函数完成，
客户端不得传入目标状态；非法流转返回 409 并记录日志。

本模块只提供“流转规则”的数据结构与判定，真正的落库入口在
app/services/state_service.py —— 业务代码一律调它，不要自己 set status。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.utils.errors import StateConflict


@dataclass(frozen=True)
class StateMachine:
    """一个状态机定义。

    transitions: {当前状态: {允许到达的状态, ...}}
    terminal: 终态集合（不可再流转）
    """

    name: str
    transitions: dict[str, set[str]]
    terminal: set[str] = field(default_factory=set)

    def allowed(self, from_status: str) -> set[str]:
        """当前状态可以流转到哪些状态。"""
        return set(self.transitions.get(from_status, set()))

    def can(self, from_status: str, to_status: str) -> bool:
        return to_status in self.transitions.get(from_status, set())

    def assert_can(self, from_status: str, to_status: str) -> None:
        """非法流转抛 409（StateConflict）。"""
        if not self.can(from_status, to_status):
            allowed = ", ".join(sorted(self.allowed(from_status))) or "（终态）"
            raise StateConflict(
                f"当前状态「{from_status}」不能变更为「{to_status}」，允许的目标状态：{allowed}"
            )

    def is_terminal(self, status: str) -> bool:
        return status in self.terminal


# ------------------------------------------------------------
# 三类业务内容的审核状态机（SRS 6.2）
# ------------------------------------------------------------
CONTENT_MACHINE = StateMachine(
    name="content",
    transitions={
        "pending": {"online", "rejected", "deleted"},
        "rejected": {"pending", "deleted"},
        "online": {"offline", "deleted"},
        "offline": {"pending", "deleted"},
        "deleted": set(),
    },
    terminal={"deleted"},
)

# ------------------------------------------------------------
# 二手商品状态机（SRS 6.2 + 6.9、FR-D09）
#
# 技能的“在架”状态叫 online，商品的叫 on_sale，状态名不一样；
# 商品还多出 reserved（已被下单锁定）和 sold（已售出）两个与订单联动的状态。
# 状态名对不上时不能共用一台机器，否则 assert_can 会把合法流转判成非法（409）。
# ------------------------------------------------------------
GOODS_MACHINE = StateMachine(
    name="goods",
    transitions={
        "pending": {"on_sale", "rejected", "deleted"},
        "rejected": {"pending", "deleted"},
        "on_sale": {"reserved", "sold", "offline", "deleted"},
        "reserved": {"on_sale", "sold", "deleted"},
        "sold": {"deleted"},
        "offline": {"pending", "deleted"},
        "deleted": set(),
    },
    terminal={"deleted"},
)

# ------------------------------------------------------------
# 订单状态机（SRS 6.9，三类业务共用一套订单状态）
# ------------------------------------------------------------
ORDER_MACHINE = StateMachine(
    name="order",
    transitions={
        "pending": {"active", "cancelled", "expired"},
        "active": {"confirming", "cancelled"},
        "confirming": {"completed", "active"},
        "completed": set(),
        "cancelled": set(),
        "expired": set(),
    },
    terminal={"completed", "cancelled", "expired"},
)

# ------------------------------------------------------------
# 任务状态机（SRS 6.5）
# ------------------------------------------------------------
TASK_MACHINE = StateMachine(
    name="task",
    transitions={
        "pending": {"open", "cancelled", "rejected"},
        "rejected": {"pending", "cancelled"},
        "open": {"taken", "cancelled", "expired"},
        "taken": {"submitted", "open", "cancelled", "expired"},
        "submitted": {"completed", "taken", "expired"},
        "completed": set(),
        "cancelled": set(),
        "expired": set(),
    },
    terminal={"completed", "cancelled", "expired"},
)

# ------------------------------------------------------------
# 举报状态机（FR-J）
# ------------------------------------------------------------
REPORT_MACHINE = StateMachine(
    name="report",
    transitions={
        "pending": {"processing", "rejected"},
        "processing": {"resolved", "rejected"},
        "resolved": set(),
        "rejected": set(),
    },
    terminal={"resolved", "rejected"},
)

# ------------------------------------------------------------
# 公告状态机
# ------------------------------------------------------------
ANNOUNCEMENT_MACHINE = StateMachine(
    name="announcement",
    transitions={
        "draft": {"published", "offline"},
        "published": {"offline"},
        "offline": {"published"},
    },
    terminal=set(),
)

MACHINES: dict[str, StateMachine] = {
    "content": CONTENT_MACHINE,
    "goods": GOODS_MACHINE,
    "order": ORDER_MACHINE,
    "task": TASK_MACHINE,
    "report": REPORT_MACHINE,
    "announcement": ANNOUNCEMENT_MACHINE,
}


def get_machine(name: str) -> StateMachine:
    return MACHINES[name]
