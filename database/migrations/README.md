# 数据库迁移目录

本目录存放结构变更脚本。`schema.sql` 是当前完整结构，迁移脚本记录“从旧版本到新版本”的变化。

命名规则：

```text
002_add_governance_tables.sql       # 已有：校区、敏感词库、拉黑、登录尝试（= user_version 2）
003_add_images_user_id.sql          # 已有：图片记上传者（= user_version 3）
004_add_user_contact_visibility.sql # 已有：联系方式可见性（= user_version 4）
005_fix_timezone.sql                # 已有：把宿主机 UTC 写歪的历史时间戳拨回 +08（= user_version 5）
006_变更说明.sql                    # 下一个新迁移从 006 开始，编号不能与已有文件重复
```

> 编号即迁移后的 `PRAGMA user_version`。`001` 未使用——空库由 `init_db.py` 直接执行最新的
> `schema.sql` 建立，`user_version` 一上来就是 `schema.sql` 里写的值；迁移脚本只服务
> “已有库、结构落后”的场景。新增迁移前先跑 `python database/migrate.py --status` 确认待用编号。

每个迁移脚本要求：

1. 顶部写明变更人、日期、原因、影响表。
2. 只做向前迁移，不写“回滚删库”语句。
3. **文件内必须用 `BEGIN TRANSACTION;` … `COMMIT;` 包住全部语句**。`migrate.py` 无法代劳：
   `sqlite3.executescript()` 执行前会隐式提交，中途失败时失败点之前的语句已经落库。
   需要临时关外键（重建表）时，`PRAGMA foreign_keys = OFF` 要写在 `BEGIN` **之前**，
   写法参考 `002_add_governance_tables.sql`。
4. 涉及数据回填时，先备份，再执行。
5. 同步修改 `schema.sql`、`seed.sql`（如需要）、`check_schema.py`、`数据字典.md` 和
   `database/数据库设计说明.md`；`PRAGMA user_version` 由 `migrate.py` 按文件名编号更新，
   文件里的写法只作说明。
6. **`schema.sql` 里的 `PRAGMA user_version` 要改成同一个值**。`check_schema.py` 会核对：
   偏小会让新建的库被当成"落后于最新迁移"，把已经包含在 `schema.sql` 里的迁移再跑一遍，
   撞 `duplicate column name`；偏大会让真实的旧库永远等不到那一条迁移。

> 迁移由谁执行：`database/migrate.py` 是手动路径（自建服务器用）；
> 托管平台（Altare）没有 shell，应用启动时会自动补跑同一批待执行的迁移
> （`app/db_migrate.py`，共用 `database/migrations_runner.py`）。
> 两条路径的规则完全一样：只跑编号大于 `user_version` 的、只认文件自带的
> `BEGIN/COMMIT`、库文件不存在就跳过（绝不新建空库）。

示例（下一个可用编号是 006）：

```sql
-- 006_add_goods_negotiable.sql
-- 变更人：服务与商品组
-- 日期：2026-11-12
-- 原因：商品支持“价格可议”标记
-- 影响：goods 表、商品发布页、商品详情页

BEGIN TRANSACTION;

ALTER TABLE goods ADD COLUMN is_negotiable INTEGER NOT NULL DEFAULT 0
CHECK (is_negotiable IN (0, 1));

COMMIT;

-- migrate.py 会在提交后把 user_version 更新为 6
```
