"""
ORM 模型与数据库结构的一致性自检
用法：
    python tools/check_models.py

检查内容：
    1. schema.sql 里的每张表在 ORM 中都有对应模型，反之亦然；
    2. 每张表的列名集合一致；
    3. 列的可空性（NOT NULL）一致；
    4. 主键一致；
    5. 模型里声明的枚举取值，全部出现在 schema.sql 的 CHECK 约束里；
    6. 外键的目标表一致。

任何一项不通过即退出码 1。schema.sql 是结构的唯一来源，
ORM 只是它的映射，两者必须严格对齐——否则后面 12 个模块会各写各的。
"""

from __future__ import annotations

import re
import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = PROJECT_ROOT / "database" / "schema.sql"

sys.path.insert(0, str(PROJECT_ROOT))

errors: list[str] = []
notes: list[str] = []


def load_schema_sql() -> str:
    return SCHEMA_PATH.read_text(encoding="utf-8")


def read_tables(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    return {row[0] for row in rows}


def check() -> int:
    # ---- 载入真实结构 ----
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.executescript(load_schema_sql())

    schema_tables = read_tables(conn)

    # ---- 载入 ORM 模型 ----
    from app.models import base as model_base  # noqa: F401
    from app.extensions import db
    import app.models  # noqa: F401  触发全部模型注册

    orm_tables = {
        name for name in db.metadata.tables.keys() if not name.startswith("sqlite_")
    }

    # 1. 表集合
    missing_in_orm = schema_tables - orm_tables
    extra_in_orm = orm_tables - schema_tables
    for name in sorted(missing_in_orm):
        errors.append(f"[表] schema 里有 {name}，ORM 里没有对应模型")
    for name in sorted(extra_in_orm):
        errors.append(f"[表] ORM 里有 {name}，schema.sql 里没有这张表")

    # 2—6. 逐表逐列比对
    for table_name in sorted(schema_tables & orm_tables):
        _check_table(conn, db.metadata.tables[table_name])

    conn.close()
    return 1 if errors else 0


def _check_table(conn: sqlite3.Connection, table) -> None:
    name = table.name

    schema_columns = {
        row[1]: {"notnull": bool(row[3]), "pk": row[5]}
        for row in conn.execute(f'PRAGMA table_info("{name}")')
    }
    orm_columns = {col.name: col for col in table.columns}

    # 2. 列集合
    for missing in sorted(set(schema_columns) - set(orm_columns)):
        errors.append(f"[列] {name}.{missing} 在 schema 里有，ORM 里没有")
    for extra in sorted(set(orm_columns) - set(schema_columns)):
        errors.append(f"[列] {name}.{extra} 在 ORM 里有，schema 里没有")
    if set(schema_columns) != set(orm_columns):
        return

    # 3. 可空性
    #    注：SQLite 的 INTEGER PRIMARY KEY 是 rowid 别名，PRAGMA table_info 报 notnull=0，
    #    但插入 NULL 会被自动分配，实际语义就是 NOT NULL；ORM 写 NOT NULL 是对的，跳过比对。
    schema_pk_names = {c for c, info in schema_columns.items() if info["pk"]}
    for col_name, info in schema_columns.items():
        if col_name in schema_pk_names:
            continue
        col = orm_columns[col_name]
        if bool(col.nullable) == info["notnull"]:
            errors.append(
                f"[可空] {name}.{col_name} 不一致："
                f"schema {'NOT NULL' if info['notnull'] else '可空'}，"
                f"ORM {'NOT NULL' if not col.nullable else '可空'}"
            )

    # 4. 主键
    schema_pk = [c for c, info in schema_columns.items() if info["pk"]]
    orm_pk = [c.name for c in table.primary_key.columns]
    if schema_pk != orm_pk:
        errors.append(f"[主键] {name} 不一致：schema {schema_pk}，ORM {orm_pk}")

    # 5. 枚举取值
    schema_sql = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()[0]
    for col_name, col in orm_columns.items():
        values = getattr(col.type, "values", None)
        if not values:
            continue
        for value in values:
            if f"'{value}'" not in schema_sql:
                errors.append(
                    f"[枚举] {name}.{col_name} 的取值 '{value}' 没有出现在 schema 的 CHECK 约束里"
                )

    # 6. 外键
    #    PRAGMA foreign_key_list 的列序：id, seq, table(目标表), from(源列), to(目标列), ...
    schema_fks = {
        (row[2], row[4] or "id") for row in conn.execute(f'PRAGMA foreign_key_list("{name}")')
    }
    orm_fks = set()
    for col in table.columns:
        for fk in col.foreign_keys:
            target_table, target_col = fk.target_fullname.rsplit(".", 1)
            orm_fks.add((target_table, target_col))
    if schema_fks != orm_fks:
        errors.append(
            f"[外键] {name} 不一致：schema {sorted(schema_fks)}，ORM {sorted(orm_fks)}"
        )


def main() -> None:
    code = check()
    for note in notes:
        print(note)
    if errors:
        print("\n模型与结构不一致：")
        for error in errors:
            print(f"  - {error}")
        print(f"\n共 {len(errors)} 处不一致。")
        sys.exit(1)
    print("[OK] ORM 模型与 database/schema.sql 完全一致。")


if __name__ == "__main__":
    main()
