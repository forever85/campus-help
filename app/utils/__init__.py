"""通用工具。

分层约定：
  * errors      —— 业务异常
  * response    —— 统一 JSON 结构与错误码
  * money       —— 金额分转元
  * pagination  —— 分页
  * permissions —— 登录/角色/账号状态校验
  * state_machine —— 状态机规则定义
  * urls          —— 登录后跳回当前页的地址
  * validators  —— 字段校验
  * settings    —— 系统设置读取
"""

from app.utils.errors import (  # noqa: F401
    AuthRequired,
    BusinessError,
    NotFound,
    NotParticipant,
    PermissionDenied,
    RateLimited,
    ServerError,
    StateConflict,
    ValidationError,
)
from app.utils.money import cents_to_yuan, parse_price_input, yuan_to_cents  # noqa: F401
from app.utils.pagination import Page, paginate, read_page_args  # noqa: F401
from app.utils.response import build, fail, ok  # noqa: F401
from app.utils.settings import (  # noqa: F401
    get_bool_setting,
    get_int_setting,
    get_setting,
    invalidate_settings_cache,
)
from app.utils.state_machine import (  # noqa: F401
    ANNOUNCEMENT_MACHINE,
    CONTENT_MACHINE,
    GOODS_MACHINE,
    ORDER_MACHINE,
    REPORT_MACHINE,
    TASK_MACHINE,
    StateMachine,
)
from app.utils.validators import (  # noqa: F401
    require_bool,
    require_choice,
    require_int,
    require_text,
    validate_email,
    validate_nickname,
    validate_password,
    validate_phone,
    validate_qq,
    validate_student_no,
)
