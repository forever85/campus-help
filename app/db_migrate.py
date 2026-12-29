"""应用启动时自动补跑待执行的数据库迁移。

背景：Altare 这类托管平台没有 shell，Build command 必须留空
（见 README「服务器部署」与 database/migrations/README.md），
所以 ``database/migrate.py`` 没人跑得了。2026-12-29 第 4 批就撞上了这个：
代码已经上线、线上库还停在 v3，``users.contact_visibility`` 不存在，
首页和内容页整片 500（``no such column``），只有 ``/health`` 还能返回 200。

这里做的事和 ``database/migrate.py`` **完全一致**（共用 database/migrations_runner.py），
只是触发时机不同：进程启动时自动跑，而不是等人手动敲命令。

三条硬约束：

  * **不建表**：只执行 database/migrations/ 下编号大于 ``PRAGMA user_version``
    的迁移文件。建表仍然是 ``init_db.py`` 的活，这条规矩不变。
  * **不建库文件**：库文件不存在就直接跳过，绝不新建空库——
    建库要走 ``init_db.py``，而且托管平台上随手建个空库会顶掉真库。
  * **失败不吞**：迁移失败只记日志，应用照常启动。这样 ``/health`` 还能用，
    日志里也能直接看到失败原因；此时页面会 500，但那是真故障，
    不该被启动异常盖住。
"""

from __future__ import annotations

import sys
from pathlib import Path

# app/ 就在项目根目录下，import app 能成功就说明根目录在 sys.path 里。
# 还是显式加一遍，免得从别的工作目录启动时找不到 database.migrations_runner。
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from database.migrations_runner import MigrationError, apply_pending  # noqa: E402

MIGRATIONS_DIR = _PROJECT_ROOT / "database" / "migrations"


def run_startup_migrations(app) -> list[str]:
    """补跑待执行的迁移，返回执行了的文件名。

    不是 SQLite 文件库（将来换 MySQL/PostgreSQL）时什么都不做——
    那套的迁移该由专门的工具管。
    """
    from app.config import sqlite_db_path

    uri = app.config.get("SQLALCHEMY_DATABASE_URI", "")
    db_path = sqlite_db_path(uri)
    if db_path is None:
        return []

    try:
        applied = apply_pending(db_path, MIGRATIONS_DIR)
    except MigrationError as exc:
        app.logger.error(
            "自动迁移失败：%s；页面会 500（多半是 no such column）。"
            "请在服务器上手动执行 python database/migrate.py，或检查迁移文件。",
            exc,
        )
        return []

    for name in applied:
        app.logger.warning("已自动执行数据库迁移：%s", name)
    return applied
