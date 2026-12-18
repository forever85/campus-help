"""数据库可用性自检。

服务器部署最常见的一种翻车：页面全 500，日志里只有一句
``sqlite3.OperationalError: unable to open database file``。

这句话在 SQLite 里有三种**完全不同**的成因，报错文字一模一样，光看日志分不出来：

  1. 库文件不存在——``instance/`` 在 .gitignore 里，clone/pull 不会带过去；
  2. 路径不对——``DATABASE_URL`` 写的是相对路径，按进程工作目录解析，
     而 systemd / gunicorn 的工作目录通常不是项目目录；
  3. 权限不对——文件属主是 root，服务跑在普通用户下，SQLite 打不开。

所以要逐项排查，不能靠猜。这个模块把三项检查和对应的修复命令打包，
``flask check-db`` 命令直接用它。
"""

from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

# 用来判断"这个库文件到底是不是校园帮的库"的关键表。
# 只要这几张在，就说明 schema 至少建过一次。
REQUIRED_TABLES = ("users", "categories", "orders", "announcements")


@dataclass
class DbHealth:
    """自检结果。

    items 是逐项的 (是否通过, 说明)，用于打印给人看。
    """

    db_path: str
    items: list[tuple[bool, str]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(ok for ok, _ in self.items)

    def render(self) -> str:
        lines = [f"数据库文件：{self.db_path}"]
        for ok, text in self.items:
            lines.append(f"  [{'OK' if ok else '!!'}] {text}")
        lines.append("结论：" + ("一切正常" if self.ok else "有问题，见上面标 !! 的条目"))
        return "\n".join(lines)


def check_sqlite_health(db_path: Path, project_root: Path | None = None) -> DbHealth:
    """逐项检查 SQLite 库文件是否在位、是否可写、能不能真的连上。"""
    root = project_root or Path(__file__).resolve().parent.parent.parent
    health = DbHealth(db_path=str(db_path))
    parent = db_path.parent

    # ---- 1. 目录 ----
    if not parent.is_dir():
        health.items.append((False, f"数据库目录不存在：{parent}"))
        health.items.append(
            (False, f"修复：mkdir -p {parent} && python database/init_db.py")
        )
        return health
    health.items.append((True, f"数据库目录存在：{parent}"))

    # SQLite 要在目录里建 -wal / -shm，目录不可写就会失败
    dir_writable = os.access(parent, os.W_OK | os.X_OK)
    health.items.append((dir_writable, f"数据库目录可写：{'是' if dir_writable else '否'}"))
    if not dir_writable:
        health.items.append(
            (False, f"修复：sudo chown -R $(whoami) {parent} && sudo chmod 750 {parent}")
        )

    # ---- 2. 库文件 ----
    if not db_path.is_file():
        health.items.append((False, f"数据库文件不存在：{db_path}"))
        health.items.append((False, "修复：在项目根目录执行 python database/init_db.py"))
        return health
    health.items.append((True, f"数据库文件存在：{db_path}"))

    file_rw = os.access(db_path, os.R_OK | os.W_OK)
    health.items.append((file_rw, f"数据库文件可读写：{'是' if file_rw else '否'}"))
    if not file_rw:
        health.items.append(
            (False, f"修复：sudo chown -R $(whoami) {parent} && sudo chmod 640 {db_path}")
        )

    # ---- 3. 真连一次 ----
    try:
        # mode=rw：文件不存在时直接报错，而不是悄悄新建一个空库
        conn = sqlite3.connect(f"file:{db_path}?mode=rw", uri=True)
        try:
            conn.execute("PRAGMA quick_check;").fetchone()
            rows = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        finally:
            conn.close()
        tables = {r[0] for r in rows}
        health.items.append((True, "连接成功，完整性检查通过"))

        # SQLite 在库文件缺失但目录存在时会**自动建一个空库**，
        # 于是后面每个请求都报 "no such table"，很容易被误判成"库坏了"。
        # 这里显式认出来。
        if not tables:
            health.items.append(
                (False, "库文件是空的（SQLite 自动新建的空库），没有建过表")
            )
            health.items.append(
                (False, f"修复：rm {db_path} && python database/init_db.py")
            )
        else:
            missing = [t for t in REQUIRED_TABLES if t not in tables]
            if missing:
                health.items.append(
                    (False, f"库结构不完整，缺表：{', '.join(missing)}")
                )
                health.items.append(
                    (False, "修复：python database/init_db.py --reset（会清空数据）")
                )
            else:
                health.items.append((True, f"关键表齐全（共 {len(tables)} 张表）"))
    except sqlite3.Error as exc:
        health.items.append((False, f"连接失败：{exc}"))

    # ---- 4. 顺带看一眼路径是从哪来的 ----
    health.items.append(
        (True, f"项目根目录：{root}（相对路径按它解析，不按进程工作目录）")
    )
    return health
