-- 003_add_images_user_id.sql
-- 变更人：服务与商品组
-- 日期：2026-12-16
-- 原因：需求规格说明书 8.3 要求提供
--         DELETE /api/uploads/images/<id>   删除已上传但未提交的图片
--         POST  /api/uploads/images/reorder 调整图片顺序
--       这两个接口都必须校验“这张图是不是当前用户上传的”（10.2 越权要求）。
--       但原 images 表只有 target_type + target_id 两个多态字段，
--       内容尚未提交时 target_id 无从取值（没有可绑定的内容行），
--       因此服务端无法判断图片归属，只能跳过校验——那是越权漏洞。
--       补一个 user_id 记录上传者，问题即可闭合：
--         * 上传时写入 user_id，target_id 记 0 表示“尚未绑定到内容”；
--         * 内容提交后由业务层把 target_id 更新成内容主键；
--         * 删除/排序接口按 user_id 校验归属。
--       注：images 表本来就没有对外的创建时间以外的归属信息，
--       本次新增列可空，老数据不受影响。
-- 影响：images 表新增 user_id 列与 idx_images_user 索引。

BEGIN TRANSACTION;

ALTER TABLE images ADD COLUMN user_id INTEGER
    REFERENCES users (id) ON UPDATE CASCADE ON DELETE CASCADE;

CREATE INDEX idx_images_user ON images (user_id, target_type, target_id);

COMMIT;

-- migrate.py 会在提交后把 user_version 更新为 3
