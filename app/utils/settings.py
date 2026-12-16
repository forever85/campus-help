"""系统设置读取（system_settings 表）。

运行时可调参数一律放这张表（见 seed.sql），不要散落在代码常量里：
page_size / min_credit / max_daily_posts / order_timeout_hours /
evaluation_window_days / audit_enabled / sensitive_filter_enabled 等。

读取带 5 秒缓存，避免每个列表页都查一次库；后台改完设置调用
``invalidate_settings_cache()`` 立即生效。
"""

from __future__ import annotations

import time
from typing import Any

from app.extensions import db
from app.models.system import SystemSetting

_CACHE_TTL = 5.0

_cache: dict[str, Any] = {"data": None, "expires_at": 0.0}


def _load() -> dict[str, str]:
    now = time.monotonic()
    if _cache["data"] is not None and now < _cache["expires_at"]:
        return _cache["data"]
    data = {
        row.key: row.value
        for row in db.session.query(SystemSetting).all()
    }
    _cache["data"] = data
    _cache["expires_at"] = now + _CACHE_TTL
    return data


def invalidate_settings_cache() -> None:
    """后台修改设置后调用。"""
    _cache["data"] = None
    _cache["expires_at"] = 0.0


def all_settings() -> dict[str, str]:
    return dict(_load())


def get_setting(key: str, default: str | None = None) -> str | None:
    value = _load().get(key)
    if value is None or value == "":
        return default
    return value


def get_int_setting(key: str, default: int) -> int:
    value = get_setting(key)
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def get_bool_setting(key: str, default: bool = False) -> bool:
    value = get_setting(key)
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "on"}
