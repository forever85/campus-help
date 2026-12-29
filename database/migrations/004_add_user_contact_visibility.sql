-- 004_add_user_contact_visibility.sql
-- 变更人：校园帮开发组
-- 日期：2026-12-29
-- 原因：FR-B09「联系方式与可见性」——原先 users 表只有 contact_wechat/qq/phone
--       三个联系方式列，没有"可见性"开关；系统级策略（system_settings.contact_visibility，
--       FR-K08）只能决定平台口径，用户自己无法选择"仅自己可见"。
-- 影响：users 表
--
-- 取值：
--   private     仅自己可见（谁都不给）
--   after_order 订单建立后对交易对手可见（= 原来的行为）
--
-- 默认值取 after_order：与迁移前的行为一致，线上已有用户的联系方式
-- 不会因为加这一列突然对交易对手不可见。

BEGIN TRANSACTION;

ALTER TABLE users ADD COLUMN contact_visibility TEXT NOT NULL DEFAULT 'after_order'
CHECK (contact_visibility IN ('private', 'after_order'));

COMMIT;

-- migrate.py 会在提交后把 user_version 更新为 4
