"""业务异常。

所有异常都带 SRS 8.4 定义的业务码，由 app/__init__.py 注册的全局错误处理器
转换成统一 JSON（/api/*）或错误页面（页面路由）。
"""

from __future__ import annotations

from typing import Any


class BusinessError(Exception):
    """业务异常基类。"""

    code = 40001
    message = "操作失败"

    def __init__(
        self,
        message: str | None = None,
        code: int | None = None,
        data: Any = None,
    ) -> None:
        self.message = message or self.__class__.message
        self.code = code or self.__class__.code
        self.data = data
        super().__init__(self.message)


class ValidationError(BusinessError):
    """40001 参数错误。"""

    code = 40001
    message = "请检查填写内容"


class AuthRequired(BusinessError):
    """40101 未登录或会话过期。"""

    code = 40101
    message = "请先登录"


class PermissionDenied(BusinessError):
    """40301 无权限。"""

    code = 40301
    message = "你没有权限执行此操作"


class NotParticipant(PermissionDenied):
    """不是这笔订单/这条内容的参与方。

    单独分出来是因为它在表单 POST 里要直接返回 403，
    而不是像“只有发布者能确认”那样给个友好提示再跳回去。
    """

    code = 40301
    message = "你不是这笔订单的参与方"


class NotFound(BusinessError):
    """40401 资源不存在。"""

    code = 40401
    message = "内容不存在或已被删除"


class StateConflict(BusinessError):
    """40901 状态冲突。"""

    code = 40901
    message = "该内容状态已变化，请刷新后重试"


class RateLimited(BusinessError):
    """42901 请求过于频繁。"""

    code = 42901
    message = "操作太频繁，请稍后再试"


class ServerError(BusinessError):
    """50001 服务器错误。"""

    code = 50001
    message = "系统开小差了，请稍后再试"
