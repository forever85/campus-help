-- 005_fix_timezone.sql
-- 变更人：校园帮开发组
-- 日期：2026-12-29
-- 原因：托管平台（Altare）跑在境外，容器预设 TZ=UTC，而应用里只有
--       app/models/base.py 的 now() 是写死的 +08，SQLite 的
--       datetime('now','localtime') 用的是**宿主机**时区——两套时钟差 8 小时。
--       后果：FR-A08 账号锁定与 IP 限流完全失效（线上实测：连错 5 次密码
--       也不锁，本地对照组第 6 次就锁了），订单超时会提前 8 小时关闭，
--       页面上所有"发布于"都早 8 小时。
--       根因已在代码侧修掉（app/utils/timezone.py：强制 TZ + 校验实际偏移 +
--       无 tzdata 时退回 POSIX TZ 串），这个迁移负责把**已经写进去的**
--       历史数据拨回 +08。
-- 影响：21 张表的 created_at / updated_at、公告的 published_at
--
-- 【为什么迁移要自己算偏移，而不是写死 +8 小时】
--   同一份迁移文件会跑在不同机器上：线上容器是 UTC，本地开发机是 +08。
--   写死 +8 小时的话，本地库（本来就是 +08）会被多拨 8 小时。
--   所以这里按"宿主机当前时区相对 UTC 的偏移"算出该拨多少：
--     * 宿主机 UTC -> 拨 +8 小时（线上）
--     * 宿主机 +08 -> 拨 0 小时（本地开发库，数据本来就是对的）
--   前提是宿主机时区自数据写入以来没变过——线上库自 12-22 建库起就是 UTC。
--
-- 【前提：迁移必须在应用把进程时区钉成 +08 之前跑】
--   app/__init__.py 里 ensure_shanghai_tz() 的调用位置在启动迁移**之后**，
--   就是为了这一点：迁移要看到宿主机真实时区，钉死之后就看不到了。
--
-- 【为什么要先 DROP 掉 updated_at 触发器】
--   schema.sql 里那 10 个触发器是"本次更新没改 updated_at 时补写"的兜底。
--   迁移要改 created_at，于是每一行都会被触发器顺手把 updated_at 覆盖成
--   **迁移执行时刻**（还是宿主机时区）——原来那条 updated_at 就没了，
--   而且混进了新的时区偏差。所以迁移期间先把触发器摘掉，改完再按
--   schema.sql 的原文装回去。下面的 CREATE 语句是照抄 schema.sql 的，
--   以后 schema.sql 改了触发器，这里要跟着改。
--
-- 【怎么区分"该拨的行"和"不该拨的行"】
--   * created_at：一律由 SQLite 的列默认值写入（ORM 从不显式赋值），
--     所以它整个表都是宿主机本地时区，统一拨。
--   * updated_at：两个来源——插入时的默认值（宿主机时区）和 ORM 的 onupdate
--     （应用层 +08）。schema.sql 里的触发器只在"本次更新没改 updated_at"时
--     才补写，所以两类的值不在同一个时区上。
--     区分办法：created_at 拨正之后，真正由宿主机时区写的 updated_at 会
--     **早于**同行的 created_at（正常情况下 updated_at >= created_at），
--     照这个特征挑出来再拨一次即可；ORM 写的那批本来就是 +08，不动。
--   * announcements.published_at：种子数据由 seed.sql 的裸 SQL 写（宿主机
--     时区），后台发布的由应用写（+08）。用同一个特征挑：拨正之前
--     published_at 与 created_at 相同的那几条就是种子写的。
--
-- 幂等性：迁移按编号执行一次，user_version 会推进到 5，不会重复跑。

BEGIN TRANSACTION;

-- ------------------------------------------------------------
-- 一、算出该拨多少：+08 减去宿主机本地时区相对 UTC 的偏移
--    （偏移取"本地钟 - UTC 钟"，同一句 SQL 内 SQLite 的 'now' 是一致的，
--      不会因为两次求值差出一两秒）
-- ------------------------------------------------------------
CREATE TEMP TABLE _tz_shift AS
SELECT CASE
         WHEN (8 * 3600 - (CAST(strftime('%s', datetime('now', 'localtime')) AS INTEGER)
                           - CAST(strftime('%s', datetime('now')) AS INTEGER))) >= 0
           THEN '+'
         ELSE '-'
       END
       || ROUND(ABS(8 * 3600 - (CAST(strftime('%s', datetime('now', 'localtime')) AS INTEGER)
                                 - CAST(strftime('%s', datetime('now')) AS INTEGER))) / 60.0)
       || ' minutes' AS modifier;

-- ------------------------------------------------------------
-- 二、摘掉 updated_at 触发器（改完装回去，见文末）
-- ------------------------------------------------------------
DROP TRIGGER IF EXISTS trg_users_updated_at;
DROP TRIGGER IF EXISTS trg_categories_updated_at;
DROP TRIGGER IF EXISTS trg_services_updated_at;
DROP TRIGGER IF EXISTS trg_goods_updated_at;
DROP TRIGGER IF EXISTS trg_tasks_updated_at;
DROP TRIGGER IF EXISTS trg_orders_updated_at;
DROP TRIGGER IF EXISTS trg_announcements_updated_at;
DROP TRIGGER IF EXISTS trg_system_settings_updated_at;
DROP TRIGGER IF EXISTS trg_campuses_updated_at;
DROP TRIGGER IF EXISTS trg_sensitive_words_updated_at;

-- ------------------------------------------------------------
-- 三、公告的 published_at：只拨"宿主机时区写的"那几条
--    （此时 created_at 还没拨，published_at 与 created_at 相同的就是种子那几条）
-- ------------------------------------------------------------
UPDATE announcements
   SET published_at = datetime(published_at, (SELECT modifier FROM _tz_shift))
 WHERE published_at IS NOT NULL
   AND published_at = created_at;

-- ------------------------------------------------------------
-- 四、created_at：全部由 SQLite 默认值写入，统一拨
-- ------------------------------------------------------------
UPDATE users           SET created_at = datetime(created_at, (SELECT modifier FROM _tz_shift));
UPDATE campuses        SET created_at = datetime(created_at, (SELECT modifier FROM _tz_shift));
UPDATE categories      SET created_at = datetime(created_at, (SELECT modifier FROM _tz_shift));
UPDATE sensitive_words SET created_at = datetime(created_at, (SELECT modifier FROM _tz_shift));
UPDATE announcements   SET created_at = datetime(created_at, (SELECT modifier FROM _tz_shift));
UPDATE services        SET created_at = datetime(created_at, (SELECT modifier FROM _tz_shift));
UPDATE goods           SET created_at = datetime(created_at, (SELECT modifier FROM _tz_shift));
UPDATE tasks           SET created_at = datetime(created_at, (SELECT modifier FROM _tz_shift));
UPDATE orders          SET created_at = datetime(created_at, (SELECT modifier FROM _tz_shift));
UPDATE order_logs      SET created_at = datetime(created_at, (SELECT modifier FROM _tz_shift));
UPDATE favorites       SET created_at = datetime(created_at, (SELECT modifier FROM _tz_shift));
UPDATE reviews         SET created_at = datetime(created_at, (SELECT modifier FROM _tz_shift));
UPDATE reports         SET created_at = datetime(created_at, (SELECT modifier FROM _tz_shift));
UPDATE messages        SET created_at = datetime(created_at, (SELECT modifier FROM _tz_shift));
UPDATE notifications   SET created_at = datetime(created_at, (SELECT modifier FROM _tz_shift));
UPDATE credit_logs     SET created_at = datetime(created_at, (SELECT modifier FROM _tz_shift));
UPDATE images          SET created_at = datetime(created_at, (SELECT modifier FROM _tz_shift));
UPDATE audit_logs      SET created_at = datetime(created_at, (SELECT modifier FROM _tz_shift));
UPDATE user_blocks     SET created_at = datetime(created_at, (SELECT modifier FROM _tz_shift));
UPDATE login_attempts  SET created_at = datetime(created_at, (SELECT modifier FROM _tz_shift));

-- ------------------------------------------------------------
-- 五、updated_at：挑出"宿主机时区写的"那些（早于同行的 created_at）再拨一次
--    system_settings 没有 created_at，挑不出来，而它从不出现在任何页面上、
--    也不参与任何逻辑判断，就不动它了（动了反而可能把"后台改过的那几行"
--    拨成 +16）。
-- ------------------------------------------------------------
UPDATE users           SET updated_at = datetime(updated_at, (SELECT modifier FROM _tz_shift)) WHERE updated_at < created_at;
UPDATE campuses        SET updated_at = datetime(updated_at, (SELECT modifier FROM _tz_shift)) WHERE updated_at < created_at;
UPDATE categories      SET updated_at = datetime(updated_at, (SELECT modifier FROM _tz_shift)) WHERE updated_at < created_at;
UPDATE sensitive_words SET updated_at = datetime(updated_at, (SELECT modifier FROM _tz_shift)) WHERE updated_at < created_at;
UPDATE announcements   SET updated_at = datetime(updated_at, (SELECT modifier FROM _tz_shift)) WHERE updated_at < created_at;
UPDATE services        SET updated_at = datetime(updated_at, (SELECT modifier FROM _tz_shift)) WHERE updated_at < created_at;
UPDATE goods           SET updated_at = datetime(updated_at, (SELECT modifier FROM _tz_shift)) WHERE updated_at < created_at;
UPDATE tasks           SET updated_at = datetime(updated_at, (SELECT modifier FROM _tz_shift)) WHERE updated_at < created_at;
UPDATE orders          SET updated_at = datetime(updated_at, (SELECT modifier FROM _tz_shift)) WHERE updated_at < created_at;

-- ------------------------------------------------------------
-- 六、把 updated_at 触发器装回去（与 schema.sql 保持一致）
-- ------------------------------------------------------------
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

DROP TABLE _tz_shift;

COMMIT;

-- migrate.py 会在提交后把 user_version 更新为 5
