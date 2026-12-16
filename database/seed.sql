-- ============================================================
-- 校园帮 · 初始化数据（V1.0）
-- 执行顺序：先 schema.sql，再 seed.sql
-- 说明：
--   1. 仅用于首次初始化，不要在生产数据上重复执行。
--   2. 管理员初始账号：ADMIN00001 / Admin@123456
--      首次登录必须修改密码（应用层强制）。
--   3. 分类可按学校实际情况调整，但 biz_type 不要随意改。
-- ============================================================

PRAGMA foreign_keys = ON;

BEGIN TRANSACTION;

-- ------------------------------------------------------------
-- 管理员账号
-- 密码哈希由 Werkzeug generate_password_hash('Admin@123456') 生成
-- ------------------------------------------------------------
INSERT OR IGNORE INTO users
    (student_no, nickname, email, password_hash, role, status, credit_score, college, major, bio)
VALUES
    ('ADMIN00001',
     '平台管理员',
     'admin@campus.local',
     'pbkdf2:sha256:1000000$Etvf3NIPu4UnK7AF$4cf5cef076118005ae0907877d73a39e33cdc6e46a60ed620fd31fa13cc2d391',
     'admin',
     'active',
     150,
     '平台运营',
     NULL,
     '负责内容审核、用户管理与平台维护');

-- ------------------------------------------------------------
-- 校区（服务 / 商品 / 任务筛选用，可按学校实际情况调整）
-- ------------------------------------------------------------
INSERT OR IGNORE INTO campuses (name, sort_order) VALUES
    ('东区', 10),
    ('西区', 20),
    ('南区', 30),
    ('北区', 40);

-- ------------------------------------------------------------
-- 分类：技能服务
-- ------------------------------------------------------------
INSERT OR IGNORE INTO categories (name, biz_type, icon, sort_order) VALUES
    ('系统安装', 'service', 'bi-pc-display', 10),
    ('软件安装', 'service', 'bi-app-indicator', 20),
    ('电脑维修', 'service', 'bi-tools', 30),
    ('网络调试', 'service', 'bi-wifi', 40),
    ('设计剪辑', 'service', 'bi-camera-video', 50),
    ('学习辅导', 'service', 'bi-book', 60),
    ('其他',     'service', 'bi-grid', 99);

-- ------------------------------------------------------------
-- 分类：二手商品
-- ------------------------------------------------------------
INSERT OR IGNORE INTO categories (name, biz_type, icon, sort_order) VALUES
    ('教材书籍', 'goods', 'bi-book', 10),
    ('数码电子', 'goods', 'bi-phone', 20),
    ('生活用品', 'goods', 'bi-house', 30),
    ('服饰鞋包', 'goods', 'bi-bag', 40),
    ('运动器材', 'goods', 'bi-bicycle', 50),
    ('其他',     'goods', 'bi-grid', 99);

-- ------------------------------------------------------------
-- 分类：悬赏任务
-- ------------------------------------------------------------
INSERT OR IGNORE INTO categories (name, biz_type, icon, sort_order) VALUES
    ('跑腿代办', 'task', 'bi-box-seam', 10),
    ('学习互助', 'task', 'bi-people', 20),
    ('技术服务', 'task', 'bi-tools', 30),
    ('资源借用', 'task', 'bi-arrow-left-right', 40),
    ('其他',     'task', 'bi-grid', 99);

-- ------------------------------------------------------------
-- 系统设置
-- ------------------------------------------------------------
INSERT OR IGNORE INTO system_settings (key, value, description) VALUES
    ('site_name',            '校园帮',        '站点名称'),
    ('audit_enabled',        '1',             '新内容是否先审后发：1 开启，0 关闭'),
    ('page_size',            '12',            '列表默认每页条数'),
    ('max_daily_posts',      '10',            '每用户每日发布上限（三类合计）'),
    ('min_credit',           '60',            '允许发布与接单的最低信用分'),
    ('contact_visibility',   'after_order',   '联系方式可见策略：after_order 订单后可见'),
    ('allow_register',       '1',             '是否开放注册'),
    ('announcement_enabled', '1',             '首页是否显示公告'),
    ('max_images_service',   '5',             '服务最多图片数'),
    ('max_images_goods',     '6',             '商品最多图片数'),
    ('max_images_task',      '3',             '任务最多凭证图片数'),
    ('upload_max_mb',        '5',             '单张图片最大 MB'),
    ('sensitive_filter_enabled', '1',         '敏感词过滤总开关：1 开启，0 关闭'),
    ('order_timeout_hours',  '24',            '待确认订单自动过期小时数'),
    ('evaluation_window_days', '7',           '评价开放天数');

-- ------------------------------------------------------------
-- 敏感词库初始条目
-- level = block 直接拦截；review 转人工审核。管理员可在后台增删改查。
-- 内容与需求说明书附录 A《违禁内容与敏感信息清单》保持一致。
-- ------------------------------------------------------------
INSERT OR IGNORE INTO sensitive_words (word, level, category) VALUES
    ('代考',        'block',  'prohibited'),
    ('代写',        'block',  'prohibited'),
    ('论文代写',    'block',  'prohibited'),
    ('枪支',        'block',  'prohibited'),
    ('管制刀具',    'block',  'prohibited'),
    ('校园贷',      'block',  'fraud'),
    ('博彩',        'block',  'fraud'),
    ('刷单',        'block',  'fraud'),
    ('破解',        'block',  'copyright'),
    ('激活工具',    'block',  'copyright'),
    ('证件买卖',    'block',  'prohibited'),
    ('出售个人信息','block',  'privacy'),
    ('身份证',      'review', 'privacy'),
    ('处方药',      'review', 'prohibited'),
    ('电子烟',      'review', 'prohibited'),
    ('走私',        'review', 'prohibited'),
    ('代练',        'review', 'other'),
    ('加微信转账',  'review', 'fraud'),
    ('先转账',      'review', 'fraud');

-- ------------------------------------------------------------
-- 公告
-- ------------------------------------------------------------
INSERT INTO announcements (admin_id, title, content, is_top, status, published_at)
SELECT
    (SELECT id FROM users WHERE student_no = 'ADMIN00001'),
    '欢迎使用校园帮',
    '校园帮是面向本校学生的互助平台，提供技能服务、二手集市和悬赏任务。请优先使用站内私信沟通，不要提前转账；交易请选择校内公共场所，先验货后付款。',
    1,
    'published',
    datetime('now', 'localtime')
WHERE NOT EXISTS (SELECT 1 FROM announcements WHERE title = '欢迎使用校园帮');

INSERT INTO announcements (admin_id, title, content, is_top, status, published_at)
SELECT
    (SELECT id FROM users WHERE student_no = 'ADMIN00001'),
    '交易安全提示',
    '请遵守以下规则：1. 不提前转账、不扫陌生二维码；2. 校内面交、先验货后付款；3. 不脱离平台沟通；4. 发现欺诈或违禁内容请立即举报；5. 平台不提供资金担保。',
    0,
    'published',
    datetime('now', 'localtime')
WHERE NOT EXISTS (SELECT 1 FROM announcements WHERE title = '交易安全提示');

INSERT INTO announcements (admin_id, title, content, is_top, status, published_at)
SELECT
    (SELECT id FROM users WHERE student_no = 'ADMIN00001'),
    '违禁物品与内容规则',
    '禁止发布：管制刀具、易燃易爆、毒品、药品、烟酒、代考代写、证件账号买卖、盗版软件与激活工具、个人信息、校园贷、过期食品、学校禁用电器等。违规内容将被下架，账号视情节禁言或封禁。',
    0,
    'published',
    datetime('now', 'localtime')
WHERE NOT EXISTS (SELECT 1 FROM announcements WHERE title = '违禁物品与内容规则');

COMMIT;
