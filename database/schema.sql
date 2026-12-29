-- ============================================================
-- 校园帮 · SQLite 数据库结构（V1.3）
-- 适用：全班共建一套系统 / 10 周课程项目
-- 说明：
--   1. 本文件是数据库结构的唯一来源（Single Source of Truth）。
--   2. 所有时间字段使用 TEXT，格式 YYYY-MM-DD HH:MM:SS，默认取本地时间。
--   3. SQLite 没有 DECIMAL，金额统一以“分”为单位存 INTEGER，展示时除以 100。
--   4. 外键默认不生效，应用每次连接数据库后必须执行 PRAGMA foreign_keys = ON;
--   5. 建议开启 WAL 模式，提升读写并发体验。
--   6. V1.1 变更：新增 campuses / sensitive_words / user_blocks / login_attempts
--      四张表，services/goods/tasks 增加 campus_id，reviews 增加 dimension_scores。
--      迁移脚本见 database/migrations/002_add_governance_tables.sql。
--   7. V1.2 变更：images 增加 user_id，用于上传归属校验（删除/排序未提交图片）。
--      迁移脚本见 database/migrations/003_add_images_user_id.sql。
--   8. V1.3 变更：users 增加 contact_visibility，记用户自己的联系方式可见性选择
--      （private / after_order，默认 after_order 与迁移前行为一致）。
--      迁移脚本见 database/migrations/004_add_user_contact_visibility.sql。
--   9. V1.4 变更：把宿主机跑在 UTC（境外托管平台）时写歪的历史时间戳拨回 +08。
--      结构本身没变，只是数据；迁移脚本见 database/migrations/005_fix_timezone.sql。
--      根因在代码侧已修（app/utils/timezone.py 强制进程时区为 +08）。
--      上面的 PRAGMA user_version = 5 必须与本文件包含的迁移一一对应：
--      少了它，新建的库会被 migrate.py 当成"落后于 v5"再跑一遍 005。
-- ============================================================

PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;
PRAGMA busy_timeout = 5000;
PRAGMA user_version = 5;

BEGIN TRANSACTION;

-- ------------------------------------------------------------
-- 1. 用户
-- ------------------------------------------------------------
CREATE TABLE users (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    student_no      TEXT    NOT NULL COLLATE NOCASE,
    nickname        TEXT    NOT NULL,
    email           TEXT    COLLATE NOCASE,
    password_hash   TEXT    NOT NULL,
    avatar_url      TEXT,
    college         TEXT,
    major           TEXT,
    grade           INTEGER,
    bio             TEXT,
    contact_wechat  TEXT,
    contact_qq      TEXT,
    contact_phone   TEXT,
    -- FR-B09：联系方式可见性。private 仅自己可见；after_order 订单建立后对交易对手可见
    contact_visibility TEXT    NOT NULL DEFAULT 'after_order'
                    CHECK (contact_visibility IN ('private', 'after_order')),
    role            TEXT    NOT NULL DEFAULT 'user'
                    CHECK (role IN ('user', 'admin', 'auditor', 'support')),
    status          TEXT    NOT NULL DEFAULT 'active'
                    CHECK (status IN ('active', 'muted', 'banned', 'inactive')),
    credit_score    INTEGER NOT NULL DEFAULT 100
                    CHECK (credit_score BETWEEN 0 AND 150),
    last_login_at   TEXT,
    created_at      TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at      TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    deleted_at      TEXT,

    CHECK (length(trim(student_no)) BETWEEN 6 AND 20),
    CHECK (length(trim(nickname)) BETWEEN 2 AND 20),
    CHECK (email IS NULL OR length(trim(email)) > 0),
    CHECK (grade IS NULL OR grade BETWEEN 1 AND 8),
    CHECK (bio IS NULL OR length(bio) <= 200)
);

CREATE UNIQUE INDEX uq_users_student_no ON users (student_no);
CREATE UNIQUE INDEX uq_users_email ON users (email) WHERE email IS NOT NULL;
CREATE INDEX idx_users_status ON users (status);
CREATE INDEX idx_users_credit ON users (credit_score DESC);

-- ------------------------------------------------------------
-- 2. 校区（服务 / 商品 / 任务筛选用的固定枚举）
-- ------------------------------------------------------------
CREATE TABLE campuses (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL,
    sort_order  INTEGER NOT NULL DEFAULT 0,
    is_enabled  INTEGER NOT NULL DEFAULT 1 CHECK (is_enabled IN (0, 1)),
    created_at  TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at  TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE UNIQUE INDEX uq_campuses_name ON campuses (name);
CREATE INDEX idx_campuses_list ON campuses (is_enabled, sort_order);

-- ------------------------------------------------------------
-- 3. 分类（服务 / 商品 / 任务共用一张表）
-- ------------------------------------------------------------
CREATE TABLE categories (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL,
    biz_type    TEXT    NOT NULL
                CHECK (biz_type IN ('service', 'goods', 'task')),
    icon        TEXT,
    sort_order  INTEGER NOT NULL DEFAULT 0,
    is_enabled  INTEGER NOT NULL DEFAULT 1
                CHECK (is_enabled IN (0, 1)),
    created_at  TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at  TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE UNIQUE INDEX uq_categories_type_name ON categories (biz_type, name);
CREATE INDEX idx_categories_list ON categories (biz_type, is_enabled, sort_order);

-- ------------------------------------------------------------
-- 4. 技能服务
-- ------------------------------------------------------------
CREATE TABLE services (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL,
    category_id     INTEGER NOT NULL,
    title           TEXT    NOT NULL,
    description     TEXT    NOT NULL,
    cover_url       TEXT,
    price_type      TEXT    NOT NULL DEFAULT 'fixed'
                    CHECK (price_type IN ('free', 'fixed', 'negotiable')),
    price_cents     INTEGER NOT NULL DEFAULT 0
                    CHECK (price_cents >= 0),
    service_mode    TEXT    NOT NULL DEFAULT 'offline'
                    CHECK (service_mode IN ('online', 'offline', 'both')),
    campus_id       INTEGER,
    location        TEXT,
    available_time  TEXT,
    tags            TEXT,                       -- 逗号分隔，如：Windows,重装,软件
    status          TEXT    NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'online', 'offline', 'rejected', 'deleted')),
    reject_reason   TEXT,
    view_count      INTEGER NOT NULL DEFAULT 0 CHECK (view_count >= 0),
    favorite_count  INTEGER NOT NULL DEFAULT 0 CHECK (favorite_count >= 0),
    created_at      TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at      TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    deleted_at      TEXT,

    FOREIGN KEY (user_id) REFERENCES users (id) ON UPDATE CASCADE ON DELETE RESTRICT,
    FOREIGN KEY (category_id) REFERENCES categories (id) ON UPDATE CASCADE ON DELETE RESTRICT,
    FOREIGN KEY (campus_id) REFERENCES campuses (id) ON UPDATE CASCADE ON DELETE RESTRICT,

    CHECK (length(trim(title)) BETWEEN 2 AND 80),
    CHECK (length(description) <= 5000),
    CHECK (price_type <> 'free' OR price_cents = 0),
    CHECK (price_type <> 'fixed' OR price_cents > 0),
    CHECK (service_mode = 'online' OR (location IS NOT NULL AND length(trim(location)) > 0))
);

CREATE INDEX idx_services_feed ON services (status, created_at DESC);
CREATE INDEX idx_services_category ON services (category_id, status);
CREATE INDEX idx_services_user ON services (user_id, created_at DESC);
CREATE INDEX idx_services_price ON services (status, price_cents);

-- ------------------------------------------------------------
-- 5. 二手商品（出售 / 求购）
-- ------------------------------------------------------------
CREATE TABLE goods (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id             INTEGER NOT NULL,       -- 出售时为卖家，求购时为求购者
    category_id         INTEGER NOT NULL,
    trade_type          TEXT    NOT NULL DEFAULT 'sell'
                        CHECK (trade_type IN ('sell', 'buy')),
    title               TEXT    NOT NULL,
    description         TEXT    NOT NULL,
    price_cents         INTEGER NOT NULL DEFAULT 0
                        CHECK (price_cents >= 0),
    original_price_cents INTEGER
                        CHECK (original_price_cents IS NULL OR original_price_cents >= 0),
    condition           TEXT    NOT NULL DEFAULT 'good'
                        CHECK (condition IN ('new', 'like_new', 'good', 'fair')),
    trade_method        TEXT    NOT NULL DEFAULT 'meetup'
                        CHECK (trade_method IN ('meetup', 'pickup', 'express')),
    campus_id           INTEGER,
    location            TEXT,
    status              TEXT    NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending', 'on_sale', 'reserved', 'sold', 'offline', 'rejected', 'deleted')),
    reject_reason       TEXT,
    view_count          INTEGER NOT NULL DEFAULT 0 CHECK (view_count >= 0),
    favorite_count      INTEGER NOT NULL DEFAULT 0 CHECK (favorite_count >= 0),
    created_at          TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at          TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    deleted_at          TEXT,

    FOREIGN KEY (user_id) REFERENCES users (id) ON UPDATE CASCADE ON DELETE RESTRICT,
    FOREIGN KEY (category_id) REFERENCES categories (id) ON UPDATE CASCADE ON DELETE RESTRICT,
    FOREIGN KEY (campus_id) REFERENCES campuses (id) ON UPDATE CASCADE ON DELETE RESTRICT,

    CHECK (length(trim(title)) BETWEEN 2 AND 80),
    CHECK (length(description) <= 5000)
);

CREATE INDEX idx_goods_feed ON goods (status, created_at DESC);
CREATE INDEX idx_goods_category ON goods (category_id, status);
CREATE INDEX idx_goods_user ON goods (user_id, created_at DESC);
CREATE INDEX idx_goods_trade_type ON goods (trade_type, status);

-- ------------------------------------------------------------
-- 6. 悬赏任务
-- ------------------------------------------------------------
CREATE TABLE tasks (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    publisher_id    INTEGER NOT NULL,
    category_id     INTEGER NOT NULL,
    title           TEXT    NOT NULL,
    description     TEXT    NOT NULL,
    finish_standard TEXT,                       -- 完成标准，减少纠纷
    reward_type     TEXT    NOT NULL DEFAULT 'cash'
                    CHECK (reward_type IN ('cash', 'points', 'free')),
    reward_cents    INTEGER NOT NULL DEFAULT 0
                    CHECK (reward_cents >= 0),
    deadline        TEXT    NOT NULL,
    campus_id       INTEGER,
    location        TEXT,
    status          TEXT    NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'open', 'taken', 'submitted', 'completed', 'cancelled', 'expired', 'rejected')),
    assignee_id     INTEGER,
    reject_reason   TEXT,
    view_count      INTEGER NOT NULL DEFAULT 0 CHECK (view_count >= 0),
    created_at      TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at      TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    completed_at    TEXT,
    deleted_at      TEXT,

    FOREIGN KEY (publisher_id) REFERENCES users (id) ON UPDATE CASCADE ON DELETE RESTRICT,
    FOREIGN KEY (category_id) REFERENCES categories (id) ON UPDATE CASCADE ON DELETE RESTRICT,
    FOREIGN KEY (campus_id) REFERENCES campuses (id) ON UPDATE CASCADE ON DELETE RESTRICT,
    FOREIGN KEY (assignee_id) REFERENCES users (id) ON UPDATE CASCADE ON DELETE SET NULL,

    CHECK (length(trim(title)) BETWEEN 2 AND 80),
    CHECK (length(description) <= 5000),
    CHECK (assignee_id IS NULL OR assignee_id <> publisher_id),
    CHECK (reward_type <> 'free' OR reward_cents = 0),
    CHECK (reward_type <> 'cash' OR reward_cents > 0),
    CHECK (reward_type <> 'points' OR reward_cents > 0)
);

CREATE INDEX idx_tasks_feed ON tasks (status, deadline);
CREATE INDEX idx_tasks_category ON tasks (category_id, status);
CREATE INDEX idx_tasks_publisher ON tasks (publisher_id, created_at DESC);
CREATE INDEX idx_tasks_assignee ON tasks (assignee_id, created_at DESC);

-- ------------------------------------------------------------
-- 7. 订单（服务预约 / 商品交易 / 任务接单 统一表）
--    initiator_id = 发起订单的人（买家/需求方/接单者）
--    owner_id     = 内容发布者（卖家/服务者/任务发布者）
-- ------------------------------------------------------------
CREATE TABLE orders (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    order_no        TEXT    NOT NULL,
    biz_type        TEXT    NOT NULL
                    CHECK (biz_type IN ('service', 'goods', 'task')),
    biz_id          INTEGER NOT NULL,           -- 多态关联，不建外键
    initiator_id    INTEGER NOT NULL,
    owner_id        INTEGER NOT NULL,
    title_snapshot  TEXT    NOT NULL,
    amount_cents    INTEGER NOT NULL DEFAULT 0
                    CHECK (amount_cents >= 0),
    amount_type     TEXT    NOT NULL DEFAULT 'cash'
                    CHECK (amount_type IN ('cash', 'points', 'free', 'negotiable')),
    status          TEXT    NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'active', 'confirming', 'completed', 'cancelled', 'expired')),
    appointment_at  TEXT,
    cancel_reason   TEXT,
    completed_at    TEXT,
    created_at      TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at      TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),

    FOREIGN KEY (initiator_id) REFERENCES users (id) ON UPDATE CASCADE ON DELETE RESTRICT,
    FOREIGN KEY (owner_id) REFERENCES users (id) ON UPDATE CASCADE ON DELETE RESTRICT,

    CHECK (initiator_id <> owner_id),
    CHECK (amount_type <> 'free' OR amount_cents = 0),
    CHECK (length(trim(title_snapshot)) > 0)
);

CREATE UNIQUE INDEX uq_orders_order_no ON orders (order_no);
CREATE INDEX idx_orders_initiator ON orders (initiator_id, status, created_at DESC);
CREATE INDEX idx_orders_owner ON orders (owner_id, status, created_at DESC);
CREATE INDEX idx_orders_biz ON orders (biz_type, biz_id);
CREATE INDEX idx_orders_status ON orders (status, created_at DESC);

-- 同一商品同一时间只能有一个有效订单
CREATE UNIQUE INDEX uq_orders_active_goods
ON orders (biz_type, biz_id)
WHERE biz_type = 'goods' AND status IN ('pending', 'active', 'confirming');

-- 同一任务同一时间只能有一个有效订单
CREATE UNIQUE INDEX uq_orders_active_task
ON orders (biz_type, biz_id)
WHERE biz_type = 'task' AND status IN ('pending', 'active', 'confirming');

-- 同一用户对同一服务只能有一个有效预约
CREATE UNIQUE INDEX uq_orders_active_service
ON orders (biz_type, biz_id, initiator_id)
WHERE biz_type = 'service' AND status IN ('pending', 'active', 'confirming');

-- ------------------------------------------------------------
-- 8. 订单状态日志
-- ------------------------------------------------------------
CREATE TABLE order_logs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id    INTEGER NOT NULL,
    from_status TEXT,
    to_status   TEXT    NOT NULL,
    operator_id INTEGER,
    action      TEXT    NOT NULL,
    note        TEXT,
    created_at  TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),

    FOREIGN KEY (order_id) REFERENCES orders (id) ON UPDATE CASCADE ON DELETE CASCADE,
    FOREIGN KEY (operator_id) REFERENCES users (id) ON UPDATE CASCADE ON DELETE SET NULL
);

CREATE INDEX idx_order_logs_order ON order_logs (order_id, created_at);

-- ------------------------------------------------------------
-- 9. 评价
-- ------------------------------------------------------------
CREATE TABLE reviews (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id    INTEGER NOT NULL,
    reviewer_id INTEGER NOT NULL,
    reviewee_id INTEGER NOT NULL,
    rating      INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
    content     TEXT,
    tags        TEXT,
    dimension_scores TEXT,                   -- 评分维度 JSON，如 {"描述相符":5,"服务态度":4}
    is_anonymous INTEGER NOT NULL DEFAULT 0 CHECK (is_anonymous IN (0, 1)),
    status      TEXT    NOT NULL DEFAULT 'visible'
                CHECK (status IN ('visible', 'hidden')),
    created_at  TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),

    FOREIGN KEY (order_id) REFERENCES orders (id) ON UPDATE CASCADE ON DELETE CASCADE,
    FOREIGN KEY (reviewer_id) REFERENCES users (id) ON UPDATE CASCADE ON DELETE RESTRICT,
    FOREIGN KEY (reviewee_id) REFERENCES users (id) ON UPDATE CASCADE ON DELETE RESTRICT,

    CHECK (reviewer_id <> reviewee_id),
    CHECK (content IS NULL OR length(content) <= 500)
);

CREATE UNIQUE INDEX uq_reviews_order_reviewer ON reviews (order_id, reviewer_id);
CREATE INDEX idx_reviews_reviewee ON reviews (reviewee_id, status, created_at DESC);
CREATE INDEX idx_reviews_order ON reviews (order_id);

-- ------------------------------------------------------------
-- 10. 信用分变动明细
-- ------------------------------------------------------------
CREATE TABLE credit_logs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL,
    change        INTEGER NOT NULL,
    balance_after INTEGER NOT NULL CHECK (balance_after BETWEEN 0 AND 150),
    reason_type   TEXT    NOT NULL
                  CHECK (reason_type IN ('order', 'review', 'report', 'task_abandon', 'admin', 'other')),
    reason        TEXT,
    order_id      INTEGER,
    operator_id   INTEGER,
    created_at    TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),

    FOREIGN KEY (user_id) REFERENCES users (id) ON UPDATE CASCADE ON DELETE RESTRICT,
    FOREIGN KEY (order_id) REFERENCES orders (id) ON UPDATE CASCADE ON DELETE SET NULL,
    FOREIGN KEY (operator_id) REFERENCES users (id) ON UPDATE CASCADE ON DELETE SET NULL
);

CREATE INDEX idx_credit_logs_user ON credit_logs (user_id, created_at DESC);

-- ------------------------------------------------------------
-- 11. 站内私信
-- ------------------------------------------------------------
CREATE TABLE messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    sender_id   INTEGER NOT NULL,
    receiver_id INTEGER NOT NULL,
    content     TEXT    NOT NULL,
    is_read     INTEGER NOT NULL DEFAULT 0 CHECK (is_read IN (0, 1)),
    read_at     TEXT,
    created_at  TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),

    FOREIGN KEY (sender_id) REFERENCES users (id) ON UPDATE CASCADE ON DELETE CASCADE,
    FOREIGN KEY (receiver_id) REFERENCES users (id) ON UPDATE CASCADE ON DELETE CASCADE,

    CHECK (sender_id <> receiver_id),
    CHECK (length(trim(content)) BETWEEN 1 AND 500)
);

CREATE INDEX idx_messages_receiver_read ON messages (receiver_id, is_read);
CREATE INDEX idx_messages_sender_peer ON messages (sender_id, receiver_id, created_at DESC);
CREATE INDEX idx_messages_receiver_peer ON messages (receiver_id, sender_id, created_at DESC);

-- ------------------------------------------------------------
-- 12. 系统通知
-- ------------------------------------------------------------
CREATE TABLE notifications (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    type        TEXT    NOT NULL
                CHECK (type IN ('audit', 'order', 'report', 'system', 'task', 'review')),
    title       TEXT    NOT NULL,
    content     TEXT,
    link        TEXT,
    is_read     INTEGER NOT NULL DEFAULT 0 CHECK (is_read IN (0, 1)),
    read_at     TEXT,
    created_at  TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),

    FOREIGN KEY (user_id) REFERENCES users (id) ON UPDATE CASCADE ON DELETE CASCADE
);

CREATE INDEX idx_notifications_user ON notifications (user_id, is_read, created_at DESC);

-- ------------------------------------------------------------
-- 13. 收藏（多态）
-- ------------------------------------------------------------
CREATE TABLE favorites (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    target_type TEXT    NOT NULL
                CHECK (target_type IN ('service', 'goods', 'task')),
    target_id   INTEGER NOT NULL,
    created_at  TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),

    FOREIGN KEY (user_id) REFERENCES users (id) ON UPDATE CASCADE ON DELETE CASCADE
);

CREATE UNIQUE INDEX uq_favorites_user_target ON favorites (user_id, target_type, target_id);
CREATE INDEX idx_favorites_target ON favorites (target_type, target_id);

-- ------------------------------------------------------------
-- 14. 举报
-- ------------------------------------------------------------
CREATE TABLE reports (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    reporter_id  INTEGER NOT NULL,
    target_type  TEXT    NOT NULL
                 CHECK (target_type IN ('service', 'goods', 'task', 'user', 'message', 'order')),
    target_id    INTEGER NOT NULL,
    reason_type  TEXT    NOT NULL
                 CHECK (reason_type IN ('fake', 'fraud', 'prohibited', 'copyright', 'harassment', 'privacy', 'other')),
    description  TEXT    NOT NULL,
    status       TEXT    NOT NULL DEFAULT 'pending'
                 CHECK (status IN ('pending', 'processing', 'resolved', 'rejected')),
    handler_id   INTEGER,
    handle_note  TEXT,
    created_at   TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    handled_at   TEXT,

    FOREIGN KEY (reporter_id) REFERENCES users (id) ON UPDATE CASCADE ON DELETE RESTRICT,
    FOREIGN KEY (handler_id) REFERENCES users (id) ON UPDATE CASCADE ON DELETE SET NULL,

    CHECK (length(trim(description)) BETWEEN 10 AND 1000)
);

CREATE INDEX idx_reports_status ON reports (status, created_at DESC);
CREATE INDEX idx_reports_target ON reports (target_type, target_id);
CREATE INDEX idx_reports_reporter ON reports (reporter_id, created_at DESC);

-- ------------------------------------------------------------
-- 15. 公告
-- ------------------------------------------------------------
CREATE TABLE announcements (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    admin_id    INTEGER,
    title       TEXT    NOT NULL,
    content     TEXT    NOT NULL,
    is_top      INTEGER NOT NULL DEFAULT 0 CHECK (is_top IN (0, 1)),
    status      TEXT    NOT NULL DEFAULT 'draft'
                CHECK (status IN ('draft', 'published', 'offline')),
    published_at TEXT,
    created_at  TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at  TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),

    FOREIGN KEY (admin_id) REFERENCES users (id) ON UPDATE CASCADE ON DELETE SET NULL
);

CREATE INDEX idx_announcements_public ON announcements (status, is_top DESC, published_at DESC);

-- ------------------------------------------------------------
-- 16. 图片附件（多态）
--    target_type + target_id 定位所属对象；
--    target_id = 0 表示“已上传但尚未绑定到内容”；
--    user_id 记录上传者，用于删除/排序接口的归属校验（迁移 003）。
-- ------------------------------------------------------------
CREATE TABLE images (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    target_type TEXT    NOT NULL
                CHECK (target_type IN ('service', 'goods', 'task', 'report', 'message', 'user')),
    target_id   INTEGER NOT NULL,
    url         TEXT    NOT NULL,
    sort_order  INTEGER NOT NULL DEFAULT 0,
    user_id     INTEGER,
    created_at  TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),

    FOREIGN KEY (user_id) REFERENCES users (id) ON UPDATE CASCADE ON DELETE CASCADE
);

CREATE INDEX idx_images_target ON images (target_type, target_id, sort_order);
CREATE INDEX idx_images_user ON images (user_id, target_type, target_id);

-- ------------------------------------------------------------
-- 17. 后台操作日志
-- ------------------------------------------------------------
CREATE TABLE audit_logs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    admin_id    INTEGER,
    action      TEXT    NOT NULL,
    target_type TEXT,
    target_id   INTEGER,
    detail      TEXT,
    ip          TEXT,
    created_at  TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),

    FOREIGN KEY (admin_id) REFERENCES users (id) ON UPDATE CASCADE ON DELETE SET NULL
);

CREATE INDEX idx_audit_logs_admin ON audit_logs (admin_id, created_at DESC);
CREATE INDEX idx_audit_logs_target ON audit_logs (target_type, target_id);
CREATE INDEX idx_audit_logs_action ON audit_logs (action, created_at DESC);

-- ------------------------------------------------------------
-- 18. 系统设置（键值对）
-- ------------------------------------------------------------
CREATE TABLE system_settings (
    key         TEXT PRIMARY KEY,
    value       TEXT,
    description TEXT,
    updated_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

-- ------------------------------------------------------------
-- 19. 敏感词库（违禁词 / 骚扰词，后台可维护）
-- ------------------------------------------------------------
CREATE TABLE sensitive_words (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    word        TEXT    NOT NULL COLLATE NOCASE,
    level       TEXT    NOT NULL DEFAULT 'review'
                CHECK (level IN ('block', 'review')),
    category    TEXT    NOT NULL DEFAULT 'other'
                CHECK (category IN ('fraud', 'prohibited', 'copyright', 'harassment', 'privacy', 'porn', 'other')),
    is_enabled  INTEGER NOT NULL DEFAULT 1 CHECK (is_enabled IN (0, 1)),
    created_by  INTEGER,
    created_at  TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at  TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),

    FOREIGN KEY (created_by) REFERENCES users (id) ON UPDATE CASCADE ON DELETE SET NULL
);

CREATE UNIQUE INDEX uq_sensitive_words_word ON sensitive_words (word);
CREATE INDEX idx_sensitive_words_level ON sensitive_words (level, is_enabled);

-- ------------------------------------------------------------
-- 20. 拉黑名单（私信与下单互斥）
-- ------------------------------------------------------------
CREATE TABLE user_blocks (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL,
    blocked_user_id INTEGER NOT NULL,
    reason          TEXT,
    created_at      TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),

    FOREIGN KEY (user_id) REFERENCES users (id) ON UPDATE CASCADE ON DELETE CASCADE,
    FOREIGN KEY (blocked_user_id) REFERENCES users (id) ON UPDATE CASCADE ON DELETE CASCADE,

    CHECK (user_id <> blocked_user_id)
);

CREATE UNIQUE INDEX uq_user_blocks_pair ON user_blocks (user_id, blocked_user_id);
CREATE INDEX idx_user_blocks_blocked ON user_blocks (blocked_user_id);

-- ------------------------------------------------------------
-- 21. 登录尝试记录（账号锁定与 IP 限流的依据）
-- ------------------------------------------------------------
CREATE TABLE login_attempts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    identifier  TEXT    NOT NULL,          -- 学号或邮箱
    ip          TEXT    NOT NULL,
    success     INTEGER NOT NULL DEFAULT 0 CHECK (success IN (0, 1)),
    user_agent  TEXT,
    created_at  TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE INDEX idx_login_attempts_identifier ON login_attempts (identifier, created_at DESC);
CREATE INDEX idx_login_attempts_ip ON login_attempts (ip, created_at DESC);

-- ============================================================
-- 视图
-- ============================================================

-- 后台待审核内容统一队列
CREATE VIEW v_pending_contents AS
SELECT 'service' AS biz_type, id, user_id AS owner_id, title, status, created_at
FROM services WHERE status = 'pending'
UNION ALL
SELECT 'goods', id, user_id, title, status, created_at
FROM goods WHERE status = 'pending'
UNION ALL
SELECT 'task', id, publisher_id, title, status, created_at
FROM tasks WHERE status = 'pending';

-- 首页统计数据
CREATE VIEW v_home_stats AS
SELECT
    (SELECT COUNT(*) FROM users WHERE status = 'active') AS user_count,
    (SELECT COUNT(*) FROM services WHERE status = 'online') AS service_count,
    (SELECT COUNT(*) FROM goods WHERE status = 'on_sale') AS goods_count,
    (SELECT COUNT(*) FROM tasks WHERE status = 'open') AS task_count,
    (SELECT COUNT(*) FROM orders WHERE status = 'completed') AS completed_order_count;

-- 用户公开信息（不包含学号与联系方式）
CREATE VIEW v_user_public AS
SELECT
    u.id,
    u.nickname,
    u.avatar_url,
    u.college,
    u.major,
    u.grade,
    u.bio,
    u.credit_score,
    u.created_at,
    (SELECT COUNT(*) FROM orders o
      WHERE o.status = 'completed'
        AND (o.initiator_id = u.id OR o.owner_id = u.id)) AS completed_order_count
FROM users u
WHERE u.status = 'active';

-- 订单详情（带双方昵称）
CREATE VIEW v_order_detail AS
SELECT
    o.*,
    ui.nickname AS initiator_nickname,
    uo.nickname AS owner_nickname
FROM orders o
JOIN users ui ON ui.id = o.initiator_id
JOIN users uo ON uo.id = o.owner_id;

-- ============================================================
-- updated_at 自动维护触发器
-- ============================================================
CREATE TRIGGER trg_users_updated_at
AFTER UPDATE ON users FOR EACH ROW
WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE users SET updated_at = datetime('now', 'localtime') WHERE id = NEW.id;
END;

CREATE TRIGGER trg_categories_updated_at
AFTER UPDATE ON categories FOR EACH ROW
WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE categories SET updated_at = datetime('now', 'localtime') WHERE id = NEW.id;
END;

CREATE TRIGGER trg_services_updated_at
AFTER UPDATE ON services FOR EACH ROW
WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE services SET updated_at = datetime('now', 'localtime') WHERE id = NEW.id;
END;

CREATE TRIGGER trg_goods_updated_at
AFTER UPDATE ON goods FOR EACH ROW
WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE goods SET updated_at = datetime('now', 'localtime') WHERE id = NEW.id;
END;

CREATE TRIGGER trg_tasks_updated_at
AFTER UPDATE ON tasks FOR EACH ROW
WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE tasks SET updated_at = datetime('now', 'localtime') WHERE id = NEW.id;
END;

CREATE TRIGGER trg_orders_updated_at
AFTER UPDATE ON orders FOR EACH ROW
WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE orders SET updated_at = datetime('now', 'localtime') WHERE id = NEW.id;
END;

CREATE TRIGGER trg_announcements_updated_at
AFTER UPDATE ON announcements FOR EACH ROW
WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE announcements SET updated_at = datetime('now', 'localtime') WHERE id = NEW.id;
END;

CREATE TRIGGER trg_system_settings_updated_at
AFTER UPDATE ON system_settings FOR EACH ROW
WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE system_settings SET updated_at = datetime('now', 'localtime') WHERE key = NEW.key;
END;

CREATE TRIGGER trg_campuses_updated_at
AFTER UPDATE ON campuses FOR EACH ROW
WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE campuses SET updated_at = datetime('now', 'localtime') WHERE id = NEW.id;
END;

CREATE TRIGGER trg_sensitive_words_updated_at
AFTER UPDATE ON sensitive_words FOR EACH ROW
WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE sensitive_words SET updated_at = datetime('now', 'localtime') WHERE id = NEW.id;
END;

COMMIT;
