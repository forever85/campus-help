"""
需求文档与数据库结构的一致性自检
用法：
    python tools/check_spec_consistency.py

检查内容：
    1. SRS 7.3 的数据表清单与 database/schema.sql 实际建表一致；
    2. SRS 7.5 的枚举字典与数据库 CHECK 约束逐项一致；
    3. SRS 5.14 的需求规模表（P0/P1/P2/小计）与各 FR 条目的实际标注一致；
    4. SRS 5.14 的 R1 纳入清单与“未纳入”清单互补且完整；
    5. SRS 引用的关键表名在 schema.sql 中都真实存在。

任何一项不通过即退出码 1，用于合并前自检。
"""

import re
import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SPEC_PATH = PROJECT_ROOT / "校园帮-需求规格说明书.md"
SCHEMA_PATH = PROJECT_ROOT / "database" / "schema.sql"

# SRS 7.5 的枚举名 -> (表, 列)
ENUM_MAP = {
    "用户状态": ("users", "status"),
    "用户角色": ("users", "role"),
    "内容状态": ("services", "status"),
    "商品状态": ("goods", "status"),
    "任务状态": ("tasks", "status"),
    "订单状态": ("orders", "status"),
    "举报状态": ("reports", "status"),
    "评价状态": ("reviews", "status"),
    "公告状态": ("announcements", "status"),
    "价格类型": ("services", "price_type"),
    "服务方式": ("services", "service_mode"),
    "报酬类型": ("tasks", "reward_type"),
    "订单金额类型": ("orders", "amount_type"),
    "交易方式": ("goods", "trade_method"),
    "商品成色": ("goods", "condition"),
    "出售类型": ("goods", "trade_type"),
    "通知类型": ("notifications", "type"),
    "信用分变动原因": ("credit_logs", "reason_type"),
    "举报原因": ("reports", "reason_type"),
    "敏感词级别": ("sensitive_words", "level"),
    "敏感词分类": ("sensitive_words", "category"),
}

MODULES = {
    "A": "账号与认证", "B": "个人中心", "C": "技能服务", "D": "二手集市",
    "E": "悬赏任务", "F": "订单中心", "G": "消息与通知", "H": "评价与信用",
    "I": "搜索与发现", "J": "举报与审核", "K": "管理后台", "L": "平台治理与系统",
}

errors: list[str] = []


def expand(fragment: str) -> list[str]:
    """把 'FR-G01—FR-G05' 这样的区间展开成具体编号。"""
    result = []
    for token in re.findall(r"FR-[A-L]\d{2}(?:—FR-[A-L]\d{2})?", fragment):
        if "—" in token:
            start, end = token.split("—")
            prefix, low, high = start[:4], int(start[4:]), int(end[4:])
            result += [f"{prefix}{i:02d}" for i in range(low, high + 1)]
        else:
            result.append(token)
    return result


def check_tables(spec: str, conn: sqlite3.Connection) -> None:
    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )
    }
    block = re.search(r"### 7\.3 数据表清单(.*?)### 7\.4", spec, re.S).group(1)
    listed = set(re.findall(r"^\| (\w+) \| ", block, re.M)) - {"表名"}
    missing = listed - tables
    extra = tables - listed
    if missing:
        errors.append(f"7.3 列出的表在 schema 中不存在：{sorted(missing)}")
    if extra:
        errors.append(f"schema 中存在但 7.3 未列出：{sorted(extra)}")
    if not missing and not extra:
        print(f"[OK] 数据表清单一致（{len(tables)} 张表）")


def check_enums(spec: str, conn: sqlite3.Connection) -> None:
    block = re.search(r"### 7\.5 状态与枚举字典(.*?)### 7\.6", spec, re.S).group(1)
    rows = re.findall(r"^\| ([^|]+?) \| ([^|]+?) \| ([^|]+?) \|$", block, re.M)
    checked = 0
    for name, values, _cn in rows:
        if name not in ENUM_MAP:
            continue
        table, column = ENUM_MAP[name]
        ddl = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()[0]
        match = re.search(rf"CHECK \(\s*{column} IN \(([^)]*)\)", ddl)
        if not match:
            errors.append(f"{name}：数据库中找不到 {table}.{column} 的 CHECK 约束")
            continue
        db_values = {v.strip().strip("'") for v in match.group(1).split(",")}
        doc_values = {v.strip() for v in values.split("/") if v.strip()}
        if doc_values - db_values:
            errors.append(f"{name}：文档多出取值 {sorted(doc_values - db_values)}")
        if db_values - doc_values:
            errors.append(f"{name}：数据库多出取值 {sorted(db_values - doc_values)}")
        checked += 1
    if not errors:
        print(f"[OK] 枚举字典一致（校验 {checked} 项）")


def check_scale(spec: str) -> None:
    rows = re.findall(r"^\| (FR-[A-L]\d{2}) \| ([^|]+) \| (P[012]) \|", spec, re.M)
    actual: dict[str, dict[str, int]] = {name: {} for name in MODULES.values()}
    for fid, _name, priority in rows:
        module = MODULES[fid[3]]
        actual[module][priority] = actual[module].get(priority, 0) + 1
        actual[module]["total"] = actual[module].get("total", 0) + 1

    block = re.search(r"### 5\.14 需求规模与版本范围(.*?)\*\*版本建议\*\*", spec, re.S).group(1)
    for name, p0, p1, p2, subtotal in re.findall(
        r"^\| (\S+?) \| (\d+) \| (\d+) \| (\d+) \| (\d+) \|", block, re.M
    ):
        if name.startswith("**"):
            continue
        got = actual[name]
        want = {"P0": int(p0), "P1": int(p1), "P2": int(p2), "total": int(subtotal)}
        for key, value in want.items():
            if got.get(key, 0) != value:
                errors.append(
                    f"5.14 规模表 {name} 的 {key} 写作 {value}，实际为 {got.get(key, 0)}"
                )
    print("[OK] 需求规模表与 FR 条目一致" if not errors else "")


def check_releases(spec: str) -> None:
    p0 = {
        fid
        for fid, _name, priority in re.findall(
            r"^\| (FR-[A-L]\d{2}) \| ([^|]+) \| (P[012]) \|", spec, re.M
        )
        if priority == "P0"
    }
    table = re.search(
        r"\| 模块 \| R1 纳入的 FR 编号 \|\n\s*\|---\|---\|\n(.*?)\n\n", spec, re.S
    )
    if not table:
        errors.append("找不到 R1 纳入清单表")
        return
    r1 = set(expand(table.group(1)))
    declared = re.search(r"R1 未纳入的 (\d+) 项 P0（顺延至 R2）：(.+?)。", spec)
    if not declared:
        errors.append("找不到 R1 未纳入清单")
        return
    rest = set(expand(declared.group(2)))

    if r1 - p0:
        errors.append(f"R1 清单里混入了非 P0 需求：{sorted(r1 - p0)}")
    if (p0 - r1) != rest:
        errors.append(f"R1 未纳入清单与实际不符，差集：{sorted((p0 - r1) ^ rest)}")
    if int(declared.group(1)) != len(rest):
        errors.append(f"R1 未纳入声明 {declared.group(1)} 项，实际 {len(rest)} 项")
    if not errors:
        print(f"[OK] R1 纳入 {len(r1)} 项 / 未纳入 {len(rest)} 项，互补且完整")


def check_referenced_tables(spec: str, conn: sqlite3.Connection) -> None:
    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )
    }
    referenced = set(
        re.findall(r"`(users|campuses|categories|services|goods|tasks|orders|order_logs|"
                   r"reviews|credit_logs|messages|notifications|favorites|user_blocks|"
                   r"reports|announcements|images|audit_logs|sensitive_words|"
                   r"login_attempts|system_settings)`", spec)
    )
    missing = referenced - tables
    if missing:
        errors.append(f"文档引用了不存在的表：{sorted(missing)}")
    else:
        print(f"[OK] 文档引用的 {len(referenced)} 个表名都真实存在")


def main() -> None:
    if not SPEC_PATH.exists() or not SCHEMA_PATH.exists():
        sys.exit("找不到需求文档或 schema.sql")

    spec = SPEC_PATH.read_text(encoding="utf-8")
    conn = sqlite3.connect(":memory:")
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))

    check_tables(spec, conn)
    check_enums(spec, conn)
    check_scale(spec)
    check_releases(spec)
    check_referenced_tables(spec, conn)

    conn.close()
    if errors:
        print("\n发现不一致：")
        for item in errors:
            print(f"  - {item}")
        sys.exit(1)
    print("\n需求文档与数据库结构完全一致。")


if __name__ == "__main__":
    main()
