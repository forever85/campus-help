-- 002_add_governance_tables.sql
-- 变更人：架构与账号组
-- 日期：2026-11-05
-- 原因：需求规格说明书 V1.1 补齐“需求空白”——以下 4 项在文档中被引用，
--       但此前没有数据载体，导致对应功能无法实现：
--         1. 校区：FR-C04 / FR-D03 / FR-E02 要求按校区筛选，但 location 是自由文本，
--            没有可筛选的枚举来源。
--         2. 敏感词库：FR-J08 / FR-I07 / FR-B01 依赖可维护的词库。
--         3. 拉黑名单：FR-G03 要求“被对方拉黑后不能发送”。
--         4. 登录尝试记录：FR-A08 要求账号锁定与 IP 限流，需要可查询的失败记录。
--       同时 reviews 增加 dimension_scores，承载 FR-H02 的评分维度。
-- 影响：campuses / sensitive_words / user_blocks / login_attempts 四张新表；
--       services、goods、tasks 增加 campus_id；reviews 增加 dimension_scores；
--       users.role 扩展出 P2 分权角色 auditor / support；
--       后台增加“敏感词管理”“校区管理”两个页面。

-- 说明：重建 users 表时必须临时关闭外键检查，而 PRAGMA foreign_keys 在事务内是
-- 空操作，因此这里先关外键、再开事务，提交后再打开。
PRAGMA foreign_keys = OFF;

BEGIN TRANSACTION;

-- ------------------------------------------------------------
-- 1. 校区
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS campuses (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL,
    sort_order  INTEGER NOT NULL DEFAULT 0,
    is_enabled  INTEGER NOT NULL DEFAULT 1 CHECK (is_enabled IN (0, 1)),
    created_at  TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at  TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_campuses_name ON campuses (name);
CREATE INDEX IF NOT EXISTS idx_campuses_list ON campuses (is_enabled, sort_order);

-- ------------------------------------------------------------
-- 2. 敏感词库
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS sensitive_words (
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

CREATE UNIQUE INDEX IF NOT EXISTS uq_sensitive_words_word ON sensitive_words (word);
CREATE INDEX IF NOT EXISTS idx_sensitive_words_level ON sensitive_words (level, is_enabled);

-- ------------------------------------------------------------
-- 3. 拉黑名单
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS user_blocks (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL,
    blocked_user_id INTEGER NOT NULL,
    reason          TEXT,
    created_at      TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),

    FOREIGN KEY (user_id) REFERENCES users (id) ON UPDATE CASCADE ON DELETE CASCADE,
    FOREIGN KEY (blocked_user_id) REFERENCES users (id) ON UPDATE CASCADE ON DELETE CASCADE,

    CHECK (user_id <> blocked_user_id)
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_user_blocks_pair ON user_blocks (user_id, blocked_user_id);
CREATE INDEX IF NOT EXISTS idx_user_blocks_blocked ON user_blocks (blocked_user_id);

-- ------------------------------------------------------------
-- 4. 登录尝试记录
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS login_attempts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    identifier  TEXT    NOT NULL,
    ip          TEXT    NOT NULL,
    success     INTEGER NOT NULL DEFAULT 0 CHECK (success IN (0, 1)),
    user_agent  TEXT,
    created_at  TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE INDEX IF NOT EXISTS idx_login_attempts_identifier ON login_attempts (identifier, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_login_attempts_ip ON login_attempts (ip, created_at DESC);

-- ------------------------------------------------------------
-- 5. 业务表增加 campus_id
--    说明：SQLite 无法用 ALTER TABLE 修改既有 CHECK 约束，
--    因此“线下服务/商品/任务必须选择校区”由应用层校验（见数据库设计说明 7.2）。
--    列可空，便于旧数据平滑迁移。
-- ------------------------------------------------------------
ALTER TABLE services ADD COLUMN campus_id INTEGER
    REFERENCES campuses (id) ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE goods ADD COLUMN campus_id INTEGER
    REFERENCES campuses (id) ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE tasks ADD COLUMN campus_id INTEGER
    REFERENCES campuses (id) ON UPDATE CASCADE ON DELETE RESTRICT;

-- ------------------------------------------------------------
-- 6. 评价维度
-- ------------------------------------------------------------
ALTER TABLE reviews ADD COLUMN dimension_scores TEXT;

-- ------------------------------------------------------------
-- 7. 扩展 users.role：加入 P2 分权角色
--    说明：SQLite 不能用 ALTER TABLE 修改 CHECK 约束，需要重建 users 表。
--    本步骤重建表并原样拷贝数据，结构与 schema.sql V1.1 保持一致。
--    本期不启用这两个角色（见需求说明书 Q15），只是先把取值固定下来，
--    避免将来实现 P2 角色时再次改表。
--
--    重建期间必须做两件事，否则会报错：
--      1. PRAGMA foreign_keys = OFF —— 重建时外键暂时指向不存在的表；
--         注意该 PRAGMA 在事务内是空操作，所以要在 BEGIN 之前执行。
--      2. PRAGMA legacy_alter_table = ON —— 避免 SQLite 在 DROP/RENAME 时
--         去重写视图与触发器中对 users 的引用（v_home_stats 等视图会因此
--         报 "no such table: main.users"）。事务结束后恢复为 OFF。
-- ------------------------------------------------------------
PRAGMA legacy_alter_table = ON;

CREATE TABLE users_new (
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

INSERT INTO users_new
    (id, student_no, nickname, email, password_hash, avatar_url, college, major,
     grade, bio, contact_wechat, contact_qq, contact_phone, role, status,
     credit_score, last_login_at, created_at, updated_at, deleted_at)
SELECT
    id, student_no, nickname, email, password_hash, avatar_url, college, major,
    grade, bio, contact_wechat, contact_qq, contact_phone, role, status,
    credit_score, last_login_at, created_at, updated_at, deleted_at
FROM users;

DROP TABLE users;
ALTER TABLE users_new RENAME TO users;

CREATE UNIQUE INDEX uq_users_student_no ON users (student_no);
CREATE UNIQUE INDEX uq_users_email ON users (email) WHERE email IS NOT NULL;
CREATE INDEX idx_users_status ON users (status);
CREATE INDEX idx_users_credit ON users (credit_score DESC);

DROP TRIGGER IF EXISTS trg_users_updated_at;
CREATE TRIGGER trg_users_updated_at
AFTER UPDATE ON users FOR EACH ROW
WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE users SET updated_at = datetime('now', 'localtime') WHERE id = NEW.id;
END;

PRAGMA legacy_alter_table = OFF;

-- ------------------------------------------------------------
-- 8. updated_at 触发器
-- ------------------------------------------------------------
CREATE TRIGGER IF NOT EXISTS trg_campuses_updated_at
AFTER UPDATE ON campuses FOR EACH ROW
WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE campuses SET updated_at = datetime('now', 'localtime') WHERE id = NEW.id;
END;

CREATE TRIGGER IF NOT EXISTS trg_sensitive_words_updated_at
AFTER UPDATE ON sensitive_words FOR EACH ROW
WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE sensitive_words SET updated_at = datetime('now', 'localtime') WHERE id = NEW.id;
END;

-- ------------------------------------------------------------
-- 9. 种子数据：校区与系统设置
-- ------------------------------------------------------------
INSERT OR IGNORE INTO campuses (name, sort_order) VALUES
    ('东区', 10), ('西区', 20), ('南区', 30), ('北区', 40);

INSERT OR IGNORE INTO system_settings (key, value, description) VALUES
    ('sensitive_filter_enabled', '1',  '敏感词过滤总开关：1 开启，0 关闭'),
    ('order_timeout_hours',     '24', '待确认订单自动过期小时数'),
    ('evaluation_window_days',   '7',  '评价开放天数');

COMMIT;

PRAGMA foreign_keys = ON;
PRAGMA user_version = 2;
