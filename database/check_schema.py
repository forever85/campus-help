"""
校园帮数据库自检脚本
用法：
    python check_schema.py

作用：
    1. 在内存数据库中执行 schema.sql 与 seed.sql；
    2. 检查表、视图、索引是否创建成功；
    3. 插入测试数据，验证外键、唯一约束、部分唯一索引、触发器；
    4. 不修改任何正式数据库文件。
"""

import sqlite3
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE_DIR = Path(__file__).resolve().parent


def read_sql(name: str) -> str:
    return (BASE_DIR / name).read_text(encoding="utf-8")


def main() -> None:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.executescript(read_sql("schema.sql"))
    conn.executescript(read_sql("seed.sql"))

    tables = {
        row["name"]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
    }
    views = {
        row["name"]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'view'")
    }
    expected_tables = {
        "users", "campuses", "categories", "services", "goods", "tasks", "orders",
        "order_logs", "reviews", "credit_logs", "messages", "notifications",
        "favorites", "reports", "announcements", "images", "audit_logs",
        "system_settings", "sensitive_words", "user_blocks", "login_attempts",
    }
    expected_views = {
        "v_pending_contents", "v_home_stats", "v_user_public", "v_order_detail",
    }
    assert expected_tables <= tables, f"缺少表：{expected_tables - tables}"
    assert expected_views <= views, f"缺少视图：{expected_views - views}"
    print(f"[OK] 表 {len(tables)} 张，视图 {len(views)} 个")

    # schema.sql 的 user_version 必须等于最新迁移的编号。
    # 对不上会有两种坏结果：
    #   * schema.sql 里的版本号偏小 -> 新建的库会被 migrate.py 当成"落后"，
    #     把已经包含在 schema.sql 里的迁移再跑一遍，撞 duplicate column name；
    #   * 版本号偏大 -> 真实的旧库永远等不到那一条迁移。
    schema_version = conn.execute("PRAGMA user_version").fetchone()[0]
    migration_nums = sorted(
        int(path.name.split("_", 1)[0])
        for path in (BASE_DIR / "migrations").glob("*.sql")
        if path.name.split("_", 1)[0].isdigit()
    )
    latest = max(migration_nums) if migration_nums else 0
    assert schema_version == latest, (
        f"schema.sql 的 user_version = {schema_version}，"
        f"但最新迁移是 {latest} 号（{BASE_DIR / 'migrations'}）——两者必须一致"
    )
    print(f"[OK] schema.sql 的 user_version = {schema_version}，与最新迁移编号一致")

    # 种子数据
    admin = conn.execute(
        "SELECT id, role, credit_score FROM users WHERE student_no = 'ADMIN00001'"
    ).fetchone()
    assert admin and admin["role"] == "admin", "管理员种子数据未创建"
    users_table_sql = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='users'"
    ).fetchone()["sql"]
    for role in ("user", "admin", "auditor", "support"):
        assert f"'{role}'" in users_table_sql, f"users.role 枚举缺少 {role}"
    category_count = conn.execute("SELECT COUNT(*) AS n FROM categories").fetchone()["n"]
    assert category_count == 18, f"分类数量应为 18，实际 {category_count}"
    print(f"[OK] 管理员 id={admin['id']}，分类 {category_count} 条")

    # 联系方式可见性（FR-B09）：枚举两值、默认 after_order、CHECK 兜底
    for value in ("private", "after_order"):
        assert f"'{value}'" in users_table_sql, f"users.contact_visibility 枚举缺少 {value}"
    visibility = conn.execute(
        "SELECT contact_visibility FROM users WHERE student_no = 'ADMIN00001'"
    ).fetchone()["contact_visibility"]
    assert visibility == "after_order", f"contact_visibility 默认应为 after_order，实际 {visibility}"
    try:
        conn.execute(
            "UPDATE users SET contact_visibility = 'bogus' WHERE student_no = 'ADMIN00001'"
        )
        raise AssertionError("contact_visibility 允许了非法取值")
    except sqlite3.IntegrityError:
        conn.rollback()
        print("[OK] contact_visibility 取值受 CHECK 约束（private / after_order）")

    # 校区、系统设置、敏感词种子
    campus_count = conn.execute("SELECT COUNT(*) AS n FROM campuses").fetchone()["n"]
    assert campus_count == 4, f"校区数量应为 4，实际 {campus_count}"
    setting_count = conn.execute("SELECT COUNT(*) AS n FROM system_settings").fetchone()["n"]
    assert setting_count == 15, f"系统设置数量应为 15，实际 {setting_count}"
    for key in ("sensitive_filter_enabled", "order_timeout_hours", "evaluation_window_days"):
        row = conn.execute("SELECT value FROM system_settings WHERE key = ?", (key,)).fetchone()
        assert row is not None, f"系统设置缺少 {key}"
    word_count = conn.execute("SELECT COUNT(*) AS n FROM sensitive_words").fetchone()["n"]
    assert word_count == 19, f"敏感词种子应为 19 条，实际 {word_count}（INSERT OR IGNORE 会静默丢弃不合法的行）"
    print(f"[OK] 校区 {campus_count} 个，系统设置 {setting_count} 项，敏感词 {word_count} 条")

    # 测试用户
    conn.executemany(
        "INSERT INTO users (student_no, nickname, password_hash) VALUES (?, ?, ?)",
        [
            ("20240001", "阿林", "test-hash"),
            ("20240002", "小周", "test-hash"),
            ("20240003", "小王", "test-hash"),
        ],
    )
    alice, bob, carol = [
        conn.execute("SELECT id FROM users WHERE student_no = ?", (no,)).fetchone()["id"]
        for no in ("20240001", "20240002", "20240003")
    ]

    service_cat = conn.execute(
        "SELECT id FROM categories WHERE biz_type = 'service' AND name = '系统安装'"
    ).fetchone()["id"]
    goods_cat = conn.execute(
        "SELECT id FROM categories WHERE biz_type = 'goods' AND name = '数码电子'"
    ).fetchone()["id"]
    task_cat = conn.execute(
        "SELECT id FROM categories WHERE biz_type = 'task' AND name = '跑腿代办'"
    ).fetchone()["id"]

    # 发布内容
    conn.execute(
        "INSERT INTO services (user_id, category_id, title, description, price_type, price_cents, service_mode, location, status) "
        "VALUES (?, ?, 'Windows 11 重装与软件安装', '提供系统重装、驱动安装、常用软件配置服务。', 'fixed', 3000, 'offline', '东区宿舍', 'online')",
        (alice, service_cat),
    )
    service_id = conn.execute("SELECT last_insert_rowid() AS id").fetchone()["id"]

    conn.execute(
        "INSERT INTO goods (user_id, category_id, trade_type, title, description, price_cents, condition, trade_method, location, status) "
        "VALUES (?, ?, 'sell', '27 寸 2K 显示器', '九成新，校内自提，可现场验货。', 48000, 'like_new', 'pickup', '东区', 'on_sale')",
        (alice, goods_cat),
    )
    goods_id = conn.execute("SELECT last_insert_rowid() AS id").fetchone()["id"]

    conn.execute(
        "INSERT INTO tasks (publisher_id, category_id, title, description, finish_standard, reward_type, reward_cents, deadline, location, status) "
        "VALUES (?, ?, '代取快递', '帮忙到菜鸟驿站取两个快递。', '送到宿舍楼下并拍照确认。', 'cash', 500, datetime('now', 'localtime', '+1 day'), '西区', 'open')",
        (alice, task_cat),
    )
    task_id = conn.execute("SELECT last_insert_rowid() AS id").fetchone()["id"]

    # 商品订单互斥
    conn.execute(
        "INSERT INTO orders (order_no, biz_type, biz_id, initiator_id, owner_id, title_snapshot, amount_cents, status) "
        "VALUES ('20261105-000001', 'goods', ?, ?, ?, '27 寸 2K 显示器', 48000, 'pending')",
        (goods_id, bob, alice),
    )
    try:
        conn.execute(
            "INSERT INTO orders (order_no, biz_type, biz_id, initiator_id, owner_id, title_snapshot, amount_cents, status) "
            "VALUES ('20261105-000002', 'goods', ?, ?, ?, '27 寸 2K 显示器', 48000, 'pending')",
            (goods_id, carol, alice),
        )
        raise AssertionError("同一商品出现两个有效订单，部分唯一索引未生效")
    except sqlite3.IntegrityError:
        print("[OK] 同一商品只允许一个有效订单")

    # 任务订单互斥
    conn.execute(
        "INSERT INTO orders (order_no, biz_type, biz_id, initiator_id, owner_id, title_snapshot, amount_cents, status) "
        "VALUES ('20261105-000003', 'task', ?, ?, ?, '代取快递', 500, 'active')",
        (task_id, bob, alice),
    )
    try:
        conn.execute(
            "INSERT INTO orders (order_no, biz_type, biz_id, initiator_id, owner_id, title_snapshot, amount_cents, status) "
            "VALUES ('20261105-000004', 'task', ?, ?, ?, '代取快递', 500, 'active')",
            (task_id, carol, alice),
        )
        raise AssertionError("同一任务出现两个有效订单，部分唯一索引未生效")
    except sqlite3.IntegrityError:
        print("[OK] 同一任务只允许一个有效订单")

    # 服务预约：同一用户不能重复，不同用户可以
    conn.execute(
        "INSERT INTO orders (order_no, biz_type, biz_id, initiator_id, owner_id, title_snapshot, amount_cents, status, appointment_at) "
        "VALUES ('20261105-000005', 'service', ?, ?, ?, 'Windows 11 重装与软件安装', 3000, 'pending', datetime('now', 'localtime', '+1 day'))",
        (service_id, bob, alice),
    )
    try:
        conn.execute(
            "INSERT INTO orders (order_no, biz_type, biz_id, initiator_id, owner_id, title_snapshot, amount_cents, status) "
            "VALUES ('20261105-000006', 'service', ?, ?, ?, 'Windows 11 重装与软件安装', 3000, 'pending')",
            (service_id, bob, alice),
        )
        raise AssertionError("同一用户对同一服务出现两个有效预约")
    except sqlite3.IntegrityError:
        print("[OK] 同一用户对同一服务只允许一个有效预约")

    conn.execute(
        "INSERT INTO orders (order_no, biz_type, biz_id, initiator_id, owner_id, title_snapshot, amount_cents, status) "
        "VALUES ('20261105-000007', 'service', ?, ?, ?, 'Windows 11 重装与软件安装', 3000, 'pending')",
        (service_id, carol, alice),
    )
    print("[OK] 不同用户可预约同一服务")

    # 自己不能给自己下单
    try:
        conn.execute(
            "INSERT INTO orders (order_no, biz_type, biz_id, initiator_id, owner_id, title_snapshot) "
            "VALUES ('20261105-000008', 'service', ?, ?, ?, '自测')",
            (service_id, alice, alice),
        )
        raise AssertionError("自下单未被 CHECK 约束拦截")
    except sqlite3.IntegrityError:
        print("[OK] 禁止自己给自己下单")

    # 评价唯一
    order_id = conn.execute(
        "SELECT id FROM orders WHERE order_no = '20261105-000001'"
    ).fetchone()["id"]
    conn.execute(
        "INSERT INTO reviews (order_id, reviewer_id, reviewee_id, rating, content) "
        "VALUES (?, ?, ?, 5, '沟通顺畅，成色与描述一致。')",
        (order_id, bob, alice),
    )
    try:
        conn.execute(
            "INSERT INTO reviews (order_id, reviewer_id, reviewee_id, rating, content) "
            "VALUES (?, ?, ?, 4, '重复评价')",
            (order_id, bob, alice),
        )
        raise AssertionError("同一订单同一评价人可重复评价")
    except sqlite3.IntegrityError:
        print("[OK] 同一订单每人只能评价一次")

    # 外键
    try:
        conn.execute(
            "INSERT INTO services (user_id, category_id, title, description, status) "
            "VALUES (99999, ?, '非法用户服务', '测试外键', 'pending')",
            (service_cat,),
        )
        raise AssertionError("外键未生效")
    except sqlite3.IntegrityError:
        print("[OK] 外键约束生效")

    # updated_at 触发器
    conn.execute("UPDATE users SET updated_at = '2000-01-01 00:00:00' WHERE id = ?", (alice,))
    conn.execute("UPDATE users SET nickname = '阿林（已修改）' WHERE id = ?", (alice,))
    updated = conn.execute("SELECT updated_at FROM users WHERE id = ?", (alice,)).fetchone()["updated_at"]
    assert updated != "2000-01-01 00:00:00", "updated_at 触发器未生效"
    print(f"[OK] updated_at 触发器生效：{updated}")

    # 拉黑：同一对不可重复，不能拉黑自己
    conn.execute(
        "INSERT INTO user_blocks (user_id, blocked_user_id, reason) VALUES (?, ?, '骚扰')",
        (alice, carol),
    )
    try:
        conn.execute(
            "INSERT INTO user_blocks (user_id, blocked_user_id) VALUES (?, ?)", (alice, carol)
        )
        raise AssertionError("同一对用户可重复拉黑")
    except sqlite3.IntegrityError:
        print("[OK] 同一拉黑关系不可重复")
    try:
        conn.execute(
            "INSERT INTO user_blocks (user_id, blocked_user_id) VALUES (?, ?)", (alice, alice)
        )
        raise AssertionError("可以拉黑自己")
    except sqlite3.IntegrityError:
        print("[OK] 禁止拉黑自己")

    # 敏感词：词条不可重复
    try:
        conn.execute(
            "INSERT INTO sensitive_words (word, level, category) VALUES ('代考', 'block', 'prohibited')"
        )
        raise AssertionError("敏感词可重复添加")
    except sqlite3.IntegrityError:
        print("[OK] 敏感词不可重复")

    # 校区外键
    try:
        conn.execute(
            "INSERT INTO goods (user_id, category_id, title, description, campus_id, status) "
            "VALUES (?, ?, '非法校区商品', '测试外键', 99999, 'pending')",
            (alice, goods_cat),
        )
        raise AssertionError("campus_id 外键未生效")
    except sqlite3.IntegrityError:
        print("[OK] campus_id 外键约束生效")

    # 登录尝试记录
    conn.execute(
        "INSERT INTO login_attempts (identifier, ip, success, user_agent) VALUES (?, ?, 0, 'pytest')",
        ("20240001", "127.0.0.1"),
    )
    attempt = conn.execute(
        "SELECT identifier, ip, success FROM login_attempts WHERE identifier = ?", ("20240001",)
    ).fetchone()
    assert attempt and attempt["success"] == 0, "登录尝试记录写入失败"
    print("[OK] 登录尝试记录可写入（FR-A08 锁定与限流的依据）")

    # 数据库约束必须是需求文档范围的超集（DB 不得比需求更严）
    # 需求：标题 5—40 字；描述 20—2000 字；评价正文 0—300 字
    max_title = "标" * 40
    conn.execute(
        "INSERT INTO services (user_id, category_id, title, description, price_type, price_cents, "
        "service_mode, location, status) VALUES (?, ?, ?, ?, 'free', 0, 'online', NULL, 'online')",
        (alice, service_cat, max_title, "描" * 2000),
    )
    other_order_id = conn.execute(
        "SELECT id FROM orders WHERE order_no = '20261105-000007'"
    ).fetchone()["id"]
    conn.execute(
        "INSERT INTO reviews (order_id, reviewer_id, reviewee_id, rating, content) "
        "VALUES (?, ?, ?, 5, ?)",
        (other_order_id, carol, alice, "评" * 300),
    )
    print("[OK] 数据库约束不严于需求文档规定的字段范围")

    # 视图
    stats = conn.execute("SELECT * FROM v_home_stats").fetchone()
    pending = conn.execute("SELECT COUNT(*) AS n FROM v_pending_contents").fetchone()["n"]
    print(f"[OK] 首页统计视图：{dict(stats)}")
    print(f"[OK] 待审核视图：{pending} 条")

    conn.close()
    print("\n数据库自检全部通过。")


if __name__ == "__main__":
    main()
