"""系统设置读取（system_settings 表）。

运行时可调参数一律放这张表（见 seed.sql），不要散落在代码常量里：
page_size / min_credit / max_daily_posts / order_timeout_hours /
evaluation_window_days / audit_enabled / sensitive_filter_enabled 等。

缓存放在 ``flask.g``（即 app 上下文）里，一次请求只查一次库：
  * 一个请求内常常要读好几项设置（发布门槛、审核开关、敏感词开关……），
    按请求缓存足够省掉这些重复查询；
  * 不跨请求缓存，管理员改完设置下一个请求就生效，不会读到旧值；
  * 也不会像模块级缓存那样在多个应用/多个数据库之间串数据
    （测试里每个用例一个库，模块级缓存会直接串到别的用例去）。

后台改完设置调用 ``invalidate_settings_cache()`` 立即刷新当前请求内的缓存。
"""

from __future__ import annotations

from flask import g

from app.extensions import db
from app.models.system import SystemSetting

_CACHE_KEY = "_campus_settings_cache"


def _load() -> dict[str, str]:
    """读全部设置。一次请求只查一次库。"""
    cached = getattr(g, _CACHE_KEY, None)
    if cached is not None:
        return cached

    data = {row.key: row.value for row in db.session.query(SystemSetting).all()}

    try:
        setattr(g, _CACHE_KEY, data)
    except RuntimeError:  # pragma: no cover - 没有 app 上下文时（比如离线脚本）
        pass
    return data


def invalidate_settings_cache() -> None:
    """后台修改设置后调用。"""
    try:
        g.pop(_CACHE_KEY, None)
    except RuntimeError:  # pragma: no cover
        pass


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
