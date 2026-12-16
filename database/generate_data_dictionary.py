"""
根据 schema.sql 生成数据字典 Markdown。
用法：
    python database/generate_data_dictionary.py

输出：
    database/数据字典.md
"""

import sqlite3
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE_DIR = Path(__file__).resolve().parent
OUTPUT = BASE_DIR / "数据字典.md"

TABLE_PURPOSE = {
    "users": "用户账号、资料、信用与联系方式",
    "campuses": "校区枚举（服务/商品/任务筛选用）",
    "categories": "服务、商品、任务共用的分类",
    "services": "技能服务发布信息",
    "goods": "二手商品出售/求购信息",
    "tasks": "悬赏任务发布与接单信息",
    "orders": "服务预约、商品交易、任务接单的统一订单",
    "order_logs": "订单状态流转日志",
    "reviews": "订单完成后的双向评价",
    "credit_logs": "信用分变动明细",
    "messages": "站内私信",
    "notifications": "系统与业务通知",
    "favorites": "服务、商品、任务收藏",
    "reports": "用户举报与处理记录",
    "announcements": "平台公告",
    "images": "内容图片附件（多态）",
    "audit_logs": "后台管理员操作日志",
    "system_settings": "系统配置键值对",
    "sensitive_words": "敏感词/违禁词库（后台可维护）",
    "user_blocks": "用户拉黑名单",
    "login_attempts": "登录尝试记录（账号锁定与 IP 限流依据）",
}

TABLE_ORDER = list(TABLE_PURPOSE.keys())


def q(value):
    if value is None:
        return ""
    return str(value).replace("|", "\\|")


def main():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript((BASE_DIR / "schema.sql").read_text(encoding="utf-8"))

    lines = [
        "# 校园帮 · SQLite 数据字典",
        "",
        "> 本文件由 `database/generate_data_dictionary.py` 根据 `schema.sql` 自动生成。",
        "> 修改表结构后请重新执行脚本，不要手工维护本文件。",
        "",
        "---",
        "",
    ]

    for table in TABLE_ORDER:
        lines.append(f"## {table}")
        lines.append("")
        lines.append(f"**用途**：{TABLE_PURPOSE[table]}")
        lines.append("")

        columns = conn.execute(f"PRAGMA table_info({table})").fetchall()
        lines.append("| 序号 | 字段 | 类型 | 非空 | 默认值 | 主键 |")
        lines.append("|---:|---|---|:---:|---|---|")
        for col in columns:
            lines.append(
                "| {cid} | `{name}` | {type} | {notnull} | {default} | {pk} |".format(
                    cid=col["cid"] + 1,
                    name=col["name"],
                    type=q(col["type"]) or "-",
                    notnull="是" if (col["notnull"] or col["pk"]) else "否",
                    default=f"`{q(col['dflt_value'])}`" if col["dflt_value"] is not None else "-",
                    pk="是" if col["pk"] else "",
                )
            )
        lines.append("")

        fks = conn.execute(f"PRAGMA foreign_key_list({table})").fetchall()
        if fks:
            lines.append("**外键**")
            lines.append("")
            lines.append("| 字段 | 引用表 | 引用字段 | 更新策略 | 删除策略 |")
            lines.append("|---|---|---|---|---|")
            for fk in fks:
                lines.append(
                    f"| `{fk['from']}` | `{fk['table']}` | `{fk['to']}` | {fk['on_update']} | {fk['on_delete']} |"
                )
            lines.append("")

        indexes = conn.execute(f"PRAGMA index_list({table})").fetchall()
        if indexes:
            lines.append("**索引**")
            lines.append("")
            lines.append("| 索引名 | 唯一 | 部分索引 | 字段 | 条件 |")
            lines.append("|---|:---:|:---:|---|---|")
            for idx in indexes:
                cols = [
                    row["name"]
                    for row in conn.execute(f"PRAGMA index_info({idx['name']})").fetchall()
                ]
                sql_row = conn.execute(
                    "SELECT sql FROM sqlite_master WHERE type='index' AND name=?",
                    (idx["name"],),
                ).fetchone()
                sql = sql_row["sql"] if sql_row and sql_row["sql"] else ""
                condition = ""
                if " WHERE " in sql.upper():
                    condition = sql[sql.upper().index(" WHERE ") + 7 :].strip()
                lines.append(
                    "| `{}` | {} | {} | {} | {} |".format(
                        idx["name"],
                        "是" if idx["unique"] else "否",
                        "是" if idx["partial"] else "否",
                        ", ".join(f"`{c}`" for c in cols),
                        f"`{q(condition)}`" if condition else "-",
                    )
                )
            lines.append("")

    lines.append("## 视图")
    lines.append("")
    views = conn.execute(
        "SELECT name, sql FROM sqlite_master WHERE type='view' ORDER BY name"
    ).fetchall()
    for view in views:
        lines.append(f"### {view['name']}")
        lines.append("")
        lines.append("```sql")
        lines.append(view["sql"])
        lines.append("```")
        lines.append("")

    conn.close()
    OUTPUT.write_text("\n".join(lines), encoding="utf-8")
    print(f"已生成：{OUTPUT}")
    print(f"表：{len(TABLE_ORDER)} 个，视图：{len(views)} 个")


if __name__ == "__main__":
    main()
