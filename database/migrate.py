"""
校园帮数据库迁移脚本
用法：
    python database/migrate.py                  # 对 instance/campus.db 应用待执行的迁移
    python database/migrate.py --db data/app.db
    python database/migrate.py --status         # 只查看当前版本与待执行迁移

执行逻辑在 database/migrations_runner.py（应用启动时的自动补跑也用它），
规则：
    1. 迁移文件按文件名前缀的数字顺序执行，例如 001_xxx.sql、002_xxx.sql；
    2. 只执行编号大于数据库当前 PRAGMA user_version 的迁移；
    3. 每个迁移文件在**自己的文件内**需要用 BEGIN TRANSACTION / COMMIT 包住所有 DDL
       与 DML——脚本无法代劳：sqlite3.executescript() 在执行前会隐式提交当前事务，
       因此脚本中途失败时，失败点之前的语句已经落库，外层 rollback() 收不回来。
       迁移文件必须自带事务，才能保证要么整份生效、要么整份不生效；
    4. 迁移成功后由脚本统一更新 PRAGMA user_version（迁移文件内的写法仅作说明）。
       注意：因为第 3 条，user_version 的更新在文件自带事务提交之后单独执行，
       所以"迁移成功但进程被强杀"这种极端情况下可能漏更新，重跑即可（脚本按编号去重）。

新建空库请直接使用 init_db.py（会直接执行最新的 schema.sql），不需要再跑迁移。
托管平台（Altare）没有 shell 时，应用启动时会自动补跑待执行的迁移，
见 app/db_migrate.py。
"""

import argparse
import os
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent
MIGRATIONS_DIR = BASE_DIR / "migrations"

# migrations_runner 只依赖标准库，可以直接按路径导入（不依赖项目根在 sys.path 里）
sys.path.insert(0, str(BASE_DIR))
from migrations_runner import (  # noqa: E402
    MigrationError,
    apply_migration,
    current_version,
    pending_migrations,
)


def default_db_path() -> Path:
    """默认迁移哪个库。

    优先看 DATABASE_URL，口径与 app/config.py 的 resolve_db_url 一致：
      * sqlite:///<相对路径>  -> 相对路径按**项目根**解析
      * sqlite:////<绝对路径> -> 原样使用
      * 裸路径                 -> 当 SQLite 文件处理
    没配就退回 instance/campus.db。
    """
    raw = (os.environ.get("DATABASE_URL") or "").strip()
    if raw:
        value = raw if "://" in raw else f"sqlite:///{raw}"
        if not value.startswith("sqlite:///"):
            print(f"DATABASE_URL 不是 SQLite 文件库（{raw}），本脚本不适用。")
            sys.exit(0)
        path_text = value[len("sqlite:///"):]
        candidate = Path(path_text)
        if not candidate.is_absolute():
            candidate = PROJECT_ROOT / candidate
        return candidate
    return PROJECT_ROOT / "instance" / "campus.db"


def main() -> None:
    parser = argparse.ArgumentParser(description="应用校园帮数据库迁移")
    parser.add_argument(
        "--db",
        default=str(default_db_path()),
        help="数据库文件路径，默认取 DATABASE_URL，没有则用 instance/campus.db",
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="只显示当前版本与待执行迁移，不实际执行",
    )
    args = parser.parse_args()

    db_path = Path(args.db)
    if not db_path.exists():
        print(f"数据库不存在：{db_path}")
        print("新建数据库请执行：python database/init_db.py")
        sys.exit(1)

    import sqlite3

    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        version = current_version(conn)
        pending = pending_migrations(conn, MIGRATIONS_DIR)

        print(f"数据库：{db_path}")
        print(
            f"当前版本：{version}，迁移文件 {len(list(MIGRATIONS_DIR.glob('*.sql')))} 个，"
            f"待执行 {len(pending)} 个"
        )
        for num, path in pending:
            print(f"  - {path.name}")
        if not pending:
            print("没有待执行的迁移。")
            return
        if args.status:
            return

        for num, path in pending:
            print(f"\n执行迁移 {path.name} ...")
            try:
                apply_migration(conn, num, path)
            except MigrationError as exc:
                print(f"[失败] {exc}")
                print("已回滚该文件事务内未提交的改动；请确认数据库状态后再重试。")
                sys.exit(1)
            print(f"[OK] {path.name} 执行完成，user_version = {num}")

        print("\n全部迁移执行完毕。")
        print("请同步更新 schema.sql、seed.sql、check_schema.py 与数据字典.md。")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
