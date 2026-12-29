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
import os
import shutil
import sqlite3
import sys
import time
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent


def in_altare_stage(project_root: Path) -> bool:
    """判断当前是不是在 Altare 的构建暂存目录里。

    Altare 每次部署都先把新代码解到 <应用目录>/.altare/stage/，在里面跑
    build command，再把 stage 里 **git 没跟踪的顶层目录**（instance/ 正好
    被 .gitignore 了）整份替换到线上目录：

        rm -rf "$H/instance"; mv stage/instance "$H/instance"

    所以在 stage 里建库，这个刚建好的空库会被换到线上，真实数据当场被清空。
    """
    parent = project_root.parent
    return parent.name == ".altare" and (parent / "run.sh").exists()


def altare_live_root(project_root: Path) -> Path:
    """stage 目录对应的线上应用目录。

    stage 位于 <线上目录>/.altare/stage/，往上两层就是线上目录。
    """
    return project_root.parent.parent


def run_sql_file(conn: sqlite3.Connection, path: Path) -> None:
    sql = path.read_text(encoding="utf-8")
    conn.executescript(sql)


def pin_shanghai_tz() -> None:
    """把进程时区钉成 Asia/Shanghai（+08）。

    种子数据里的时间戳是 SQLite 的 ``datetime('now','localtime')`` 写的，
    用的是**宿主机**时区。在境外托管平台（容器 TZ=UTC）上跑本脚本，
    写出来的时间戳就比北京时间慢 8 小时。

    逻辑复用 ``app/utils/timezone.py``，但用文件路径直接加载——
    本脚本只用标准库，不想把 Flask 拖进来（``app.utils`` 包的 __init__
    会 import Flask）。
    """
    import importlib.util

    helper = PROJECT_ROOT / "app" / "utils" / "timezone.py"
    if helper.is_file():
        spec = importlib.util.spec_from_file_location("_campus_timezone", helper)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.ensure_shanghai_tz()
        return

    # 脚本被单独拷到别处执行时（旁边没有 app/ 目录），退回最朴素的做法。
    # 完整逻辑（校验实际偏移、无 tzdata 时退回 POSIX 时区串）在 app/utils/timezone.py 里。
    os.environ["TZ"] = "Asia/Shanghai"
    if hasattr(time, "tzset"):
        time.tzset()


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
    parser.add_argument(
        "--if-missing",
        action="store_true",
        help="库已存在就当没事发生（退出码 0），不存在才建。"
             "部署脚本用这个，避免每次部署都因为'库已存在'而失败。",
    )
    args = parser.parse_args()

    # 时区先钉死：种子数据里的时间戳走 SQLite 的 localtime，用的是宿主机时区
    pin_shanghai_tz()

    db_path = Path(args.db)
    default_path = PROJECT_ROOT / "instance" / "campus.db"

    # ---- Altare 构建暂存目录：把库建到线上真实位置，不要留在 stage 里 ----
    #
    # stage 里的 instance/ 会在部署切换时被整份替换到线上，
    # 留在 stage 等于把线上真实数据换成刚建好的空库。
    if db_path == default_path and in_altare_stage(PROJECT_ROOT):
        live_root = altare_live_root(PROJECT_ROOT)
        live_db = live_root / "instance" / "campus.db"

        # stage 里这个目录一旦存在就会被换到线上，必须清掉
        shutil.rmtree(default_path.parent, ignore_errors=True)

        if live_db.exists():
            print(f"检测到 Altare 构建暂存目录，线上数据库已存在（{live_db}），跳过建库。")
            print("（库留在 stage 里会在部署切换时被换到线上，把真实数据清空）")
            sys.exit(0)

        # 全新部署：线上还没有库，直接建在线上位置
        print(f"检测到 Altare 构建暂存目录，改为在线上位置建库：{live_db}")
        db_path = live_db

    db_path.parent.mkdir(parents=True, exist_ok=True)

    if db_path.exists():
        if not args.reset:
            if args.if_missing:
                print(f"数据库已存在，跳过：{db_path}")
                sys.exit(0)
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
