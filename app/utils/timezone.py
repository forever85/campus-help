"""进程时区：钉死 Asia/Shanghai。

为什么单独一个模块：
    项目里其实有**两套时钟**，它们必须指向同一个时区，否则会出硬伤——

      * ``app/models/base.py`` 的 ``now()``：写死 ``+08``，与宿主机时区无关；
      * SQLite 的 ``datetime('now', 'localtime')``：用的是**宿主机**时区。
        ``database/schema.sql`` 里 39 个列默认值和 11 个 ``updated_at``
        触发器都靠它写时间戳。

    宿主机不在 +08 时，两套时钟差几个小时。差出来的不是"显示难看"，
    是逻辑直接失灵：

      * ``login_attempts.created_at``（UTC）跟 ``now()``（+08）比，
        FR-A08 的账号锁定和 IP 限流**永远判不出来**；
      * ``orders.created_at``（UTC）比超时线（+08），订单会**提前 8 小时**
        被判超时关闭；
      * 每日发布上限、"今日新增用户"这些按天统计的口径也跟着错。

    2026-12-29 线上实测就是这个毛病：Altare 的容器预设了 ``TZ=UTC``，
    而当时代码写的是 ``os.environ.setdefault("TZ", "Asia/Shanghai")``——
    ``setdefault`` 不会覆盖已经存在的环境变量，于是设了个寂寞，
    进程一直跑在 UTC。连错 5 次密码也不锁号（本地对照组第 6 次就锁了）。

所以这里做三件事：
    1. **强制**覆盖 TZ（不是 setdefault）；
    2. 验证偏移真的生效了——没有 tzdata 的精简镜像里，
       ``"Asia/Shanghai"`` 会静默退化成 UTC；
    3. 真不行就退回 POSIX TZ 串 ``"CST-8"``（UTC+8，不需要 tzdata，
       中国自 1991 年起没有夏令时，全年恒定 +08）。
"""

from __future__ import annotations

import os
import time
from datetime import datetime, timedelta

# 应用内部统一使用的偏移（+08）
EXPECTED_OFFSET = timedelta(hours=8)

# 候选时区：先试带名字的（可读性好），再试 POSIX 串（不依赖 tzdata）
CANDIDATES = ("Asia/Shanghai", "CST-8")


def current_offset() -> timedelta | None:
    """当前进程的本地时区偏移。取不到就返回 None。"""
    try:
        return datetime.now().astimezone().utcoffset()
    except (OSError, ValueError):  # pragma: no cover - 极端环境
        return None


def ensure_shanghai_tz() -> str:
    """把进程时区固定成 +08，返回实际生效的 TZ 值。

    幂等：已经在 +08 就什么都不动。
    """
    if current_offset() == EXPECTED_OFFSET:
        return os.environ.get("TZ", "")

    for candidate in CANDIDATES:
        os.environ["TZ"] = candidate
        if hasattr(time, "tzset"):
            time.tzset()
        if current_offset() == EXPECTED_OFFSET:
            return candidate

    # 两个候选都没生效：保持最后一个尝试值，让上层去记录日志。
    return os.environ.get("TZ", "")
