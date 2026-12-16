"""
校园帮数据库初始化脚本
用法：
    python database/init_db.py                 # 创建 instance/campus.db
    python database/init_db.py --reset         # 删除旧库并重建（谨慎）
    python database/init_db.py --db data/app.db

执行内容：
    1. 执行 schema.sql 建表、建索引、建视图、建触发器；
    2. 执行 seed.sql 写入管理员、分类、系统设置和公告；
    3. 输出管理员初始账号。
"""

import argparse
import sqlite3
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent


def run_sql_file(conn: sqlite3.Connection, path: Path) -> None:
    sql = path.read_text(encoding="utf-8")
    conn.executescript(sql)


def main() -> None:
    parser = argparse.ArgumentParser(description="初始化校园帮 SQLite 数据库")
    parser.add_argument(
        "--db",
        default=str(PROJECT_ROOT / "instance" / "campus.db"),
        help="数据库文件路径，默认 instance/campus.db",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="如果数据库已存在，先删除再重建",
    )
    args = parser.parse_args()

    db_path = Path(args.db)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    if db_path.exists():
        if not args.reset:
            print(f"数据库已存在：{db_path}")
            print("如需重建，请加 --reset（会删除现有数据）。")
            sys.exit(1)
        for suffix in ("", "-wal", "-shm"):
            part = Path(str(db_path) + suffix)
            if part.exists():
                part.unlink()
        print(f"已删除旧数据库：{db_path}")

    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        run_sql_file(conn, BASE_DIR / "schema.sql")
        run_sql_file(conn, BASE_DIR / "seed.sql")
        conn.commit()

        tables = conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchone()[0]
        categories = conn.execute("SELECT COUNT(*) FROM categories").fetchone()[0]
    finally:
        conn.close()

    print(f"数据库创建成功：{db_path}")
    print(f"表数量：{tables}，分类数量：{categories}")
    print("管理员账号：ADMIN00001")
    print("管理员初始密码：Admin@123456")
    print("首次登录后请立即修改密码。")


if __name__ == "__main__":
    main()
