"""ORM 模型统一出口。

app/models/__init__.py 里 import 全部模型，保证：
  * db.create_all()（虽然本项目不用）能建出全部表；
  * Flask-SQLAlchemy 的 model_class 注册完整；
  * 各模块 `from app.models import User, Service` 即可。
"""

from app.models.base import (  # noqa: F401
    CreatedAtMixin,
    EnumText,
    LocalDateTime,
    TimestampMixin,
    UpdatedAtMixin,
    from_str,
    now,
    now_str,
    to_str,
)
from app.models.content import Goods, Image, Service, Task  # noqa: F401
from app.models.interaction import (  # noqa: F401
    CreditLog,
    Favorite,
    Message,
    Notification,
    Report,
    Review,
)
from app.models.order import Order, OrderLog  # noqa: F401
from app.models.system import Announcement, AuditLog, SystemSetting  # noqa: F401
from app.models.user import (  # noqa: F401
    Campus,
    Category,
    LoginAttempt,
    SensitiveWord,
    User,
    UserBlock,
)

__all__ = [
    "Announcement",
    "AuditLog",
    "Campus",
    "Category",
    "CreatedAtMixin",
    "CreditLog",
    "EnumText",
    "Favorite",
    "Goods",
    "Image",
    "LocalDateTime",
    "LoginAttempt",
    "Message",
    "Notification",
    "Order",
    "OrderLog",
    "Report",
    "Review",
    "SensitiveWord",
    "Service",
    "SystemSetting",
    "Task",
    "TimestampMixin",
    "UpdatedAtMixin",
    "User",
    "UserBlock",
    "from_str",
    "now",
    "now_str",
    "to_str",
]
