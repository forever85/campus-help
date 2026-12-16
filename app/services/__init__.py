"""服务层。

放“跨模块复用 + 有业务语义”的逻辑：状态机入口、信用分、通知、敏感词等。
路由层（blueprints）只负责解析请求、调用服务层、渲染模板。
"""

from app.services import audit_service, state_service  # noqa: F401
