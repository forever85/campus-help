# 校园帮 · 校园互助与二手流转平台

需求规格说明书见 [`校园帮-需求规格说明书.md`](校园帮-需求规格说明书.md)（SRS V1.9）。
本仓库是按 SRS 分步实现的代码库。

---

## 快速开始

```bash
# 1. 环境
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# 2. 配置（可选，.env.example 是模板）
cp .env.example .env

# 3. 建库（执行 database/schema.sql + seed.sql）
python database/init_db.py

# 4. 跑起来
python run.py                       # http://127.0.0.1:5000
```

管理员初始账号：`ADMIN00001` / `Admin@123456`（首次登录后请立即修改）。

---

## 服务器部署

以 Ubuntu + systemd + Nginx 为例，假设装在 `/home/caoyisheng/campus-help`，
服务用户 `caoyisheng`（**别用 root 跑应用**）。

```bash
FLASK=".venv/bin/flask --app run:app"     # 下面反复用到
```

### 1. 拉代码、建虚拟环境

```bash
cd /home/caoyisheng
git clone <仓库地址> campus-help
cd campus-help
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

> `instance/` 和 `uploads/` 在 `.gitignore` 里，**不跟着代码走**。
> 每次换服务器或重新 clone，数据库都要重新建一次（见第 3 步）——这是
> `unable to open database file` 最常见的成因。

### 2. 配 .env

```bash
cp .env.example .env
python -c "import secrets; print(secrets.token_hex(32))"   # 生成 SECRET_KEY
vi .env
```

```ini
FLASK_ENV=production
SECRET_KEY=把刚生成的那串填这里
DATABASE_URL=sqlite:////home/caoyisheng/campus-help/instance/campus.db
UPLOAD_FOLDER=/home/caoyisheng/campus-help/uploads
```

三个要点：

- `FLASK_ENV=production` 会强制要求 `SECRET_KEY` 不是默认值，否则**启动即失败**；
- `DATABASE_URL` 写绝对路径最省心。`sqlite:///` 三个斜杠 = 相对路径
  （按**项目根目录**解析，不受进程工作目录影响），四个斜杠 = 绝对路径；
- `UPLOAD_FOLDER` 同理，图片按日期分目录存在下面。

### 3. 建库 + 自检

```bash
$FLASK init-db          # 建库（schema.sql + seed.sql），等价于 python database/init_db.py
$FLASK check-db         # 自检：目录在不在、文件在不在、权限对不对、能不能连上
```

`check-db` 全绿才输出「一切正常」。**这一步不能省**：库文件不在，
SQLite 就会报 `unable to open database file`。

### 4. 权限

```bash
sudo chown -R caoyisheng:caoyisheng /home/caoyisheng/campus-help
chmod 750 /home/caoyisheng/campus-help/instance
chmod 640 /home/caoyisheng/campus-help/instance/campus.db
```

SQLite 还要在 `instance/` 里建 `campus.db-wal` / `campus.db-shm`，
所以**目录**必须对服务用户可写。

### 5. 启动

`/etc/systemd/system/campus-help.service`：

```ini
[Unit]
Description=校园帮
After=network.target

[Service]
User=caoyisheng
WorkingDirectory=/home/caoyisheng/campus-help
ExecStart=/home/caoyisheng/campus-help/.venv/bin/gunicorn -c gunicorn.conf.py "app:create_app()"
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now campus-help
sudo systemctl status campus-help
sudo journalctl -u campus-help -f     # 看日志
```

`gunicorn.conf.py` 里 `bind` 默认 `127.0.0.1:8000`，前面挂 Nginx 反代；
要直接对外暴露就设 `GUNICORN_BIND=0.0.0.0:8000` 并配防火墙。

### 6. Nginx

```nginx
server {
    listen 80;
    server_name campus.example.com;

    location /static/ {
        alias /home/caoyisheng/campus-help/app/static/;
    }

    location /uploads/ {
        alias /home/caoyisheng/campus-help/uploads/;
    }

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

### 排错：`unable to open database file`

这句报错有三种成因，报错文字一模一样，所以别猜，跑自检：

```bash
$FLASK check-db
```

| 自检输出 | 成因 | 修复 |
|---|---|---|
| 数据库目录不存在 | `instance/` 没建（clone 不会带过去） | `mkdir -p instance && $FLASK init-db` |
| 数据库文件不存在 | 库没初始化 | `$FLASK init-db` |
| 文件不可读写 | 属主不对（多半是 root 复制的） | `sudo chown -R caoyisheng instance` |
| 库文件是空的 | 目录在、文件不在，SQLite 自动建了个空库 | `rm instance/campus.db && $FLASK init-db` |

页面本身不会再甩堆栈：库不可用时返回一句「数据库暂时不可用」，
完整原因和排查步骤写进服务日志（`journalctl -u campus-help`）。

### 7. 更新已上线的代码（**这次动了表结构就必须做这步**）

```bash
cd /home/caoyisheng/campus-help
git pull
python database/migrate.py --status     # 先看有没有待执行的迁移
python database/migrate.py              # 有待执行的迁移就执行
sudo systemctl restart campus-help
```

`migrate.py` 按 `PRAGMA user_version` 判断哪些迁移还没跑，跑过的按编号跳过；
但**同一个 .sql 手动重跑两次会报 `duplicate column name`**，所以统一走这个脚本。

**顺序很重要**：新代码一上线，ORM 就会 SELECT 新增的列——表还没改的话页面直接报
`no such column: xxx`，首页和内容页整片 500（只有 `/health` 还活着）。
所以是"先跑迁移，再重启服务"，表结构变更和代码上线别拆成两天做。

> **托管平台（Altare）没有 shell，跑不了上面的命令怎么办？**
> 应用启动时会自动补跑待执行的迁移（见 `app/db_migrate.py`），所以在 Altare 上
> 只要 push + 手动点部署就行，不用手动跑 `migrate.py`。
> 前提是 **Build command 留空**——一旦那里有命令在 stage 目录里建出 `instance/`，
> 部署时会把线上的真库整份换掉（2026-12-22 出过这事）。

---

## 自检命令

每次提交前跑一遍，全绿再推：

```bash
python database/check_schema.py          # 数据库结构与约束自检
python tools/check_spec_consistency.py   # 需求文档 ↔ 数据库结构交叉校验
python tools/check_models.py             # ORM 模型 ↔ 数据库结构逐列核对
python -m pytest -q                      # 接口与业务测试（196 个用例）
```

端到端冒烟（需要先起服务，覆盖真实 HTTP + Cookie + CSRF + 模板渲染）：

```bash
python run.py &                          # 另开一个终端跑更清楚
python tools/smoke_e2e.py                # 按 SRS 12.2 的演示路径走一遍
```

> 冒烟脚本会写入演示数据，跑完用 `python database/init_db.py --reset` 重置。

后三个是本项目自建的护栏：**需求文档、schema.sql、ORM 模型三者必须严格对齐**，
任何一层漂移都会在合并前被拦下。

---

## 目录结构

```text
campus-help/
├─ app/
│  ├─ __init__.py          # 应用工厂、错误处理、模板全局函数
│  ├─ config.py            # 三套配置（development / testing / production）
│  ├─ extensions.py        # db / login / csrf
│  ├─ models/              # 21 张表的 ORM 模型
│  ├─ services/            # 服务层：状态机入口、后台审计
│  ├─ blueprints/          # 按模块分的蓝图（路由）
│  ├─ templates/           # Jinja2 模板
│  ├─ static/              # css / js
│  └─ utils/               # 金额、分页、校验、权限、状态机规则、响应
├─ database/               # schema.sql（结构唯一来源）+ 迁移脚本 + 自检
├─ tests/                  # pytest
├─ tools/                  # 文档与一致性脚本
├─ instance/               # SQLite 数据库（不进 Git）
├─ uploads/                # 上传图片（不进 Git）
├─ requirements.txt
├─ .env.example
└─ run.py
```

---

## 实现进度

按 SRS 的 R1（最小闭环）→ R2（完整版）→ R3（加分项）分步推进，每步一个可演示的垂直切片。

| 步 | 交付内容 | 对应 FR | 状态 |
|---|---|---|---|
| 0 | 基座：应用工厂、配置、21 表 ORM 模型、统一响应/分页/权限/状态机/校验、模板布局 | — | ✅ |
| 1 | 账号与认证：注册、登录、登出、会话与记住我、登录安全、账号状态、注销账号 | FR-A01—A04、A07—A09、A10、A11 | ✅ |
| 2 | 公共底座：图片上传、敏感词、分类/校区、分页组件、协议与规则页 | FR-L01—L03、L05、L06、TC-10 | ✅ |
| 3 | 首页聚合、列表页骨架、搜索、三类内容详情页 | FR-I01—I04 | ✅ |
| 4 | 技能服务：发布门槛、编辑/下架/删除、预约下单 | FR-C02、C03、C06 | ✅ |
| 5 | 管理后台：审核、用户管理、公告、分类/校区/敏感词、设置、日志 | FR-K01—K09、FR-J08 | ✅ |
| 6 | 订单中心：详情、我的订单、确认/完成/取消/申诉、超时关闭 | FR-F01—F06、FR-B05 | ✅ |
| 7 | 二手集市：发布/编辑/下架/删除、我想要下单、求购 | FR-D01—D05、D10、FR-B04 | ✅ |
| 8 | 悬赏任务：发布/编辑/取消/删除、接单、提交与确认 | FR-E01—E07 | ✅ |
| 9 | 个人中心：资料、我的发布、我的订单、联系方式 | FR-B | ✅ |
| 10 | R2 补齐：评价信用、消息通知、举报审核、违禁词 | FR-G/H/J | ⬜ |
| 11 | R3：定时任务、数据看板、部署、测试补齐 | P2 | ⬜ |

### 测试文件与需求的对应

SRS 12.4 的 TC-01—TC-20 是设计期的用例清单，代码里的实现在 `tests/` 下，
按 SRS 12.4.1 的覆盖矩阵逐条对齐：

| 测试文件 | 覆盖 | 说明 |
|---|---|---|
| `tests/test_smoke.py` | — | 应用能起来、页面能开、种子数据在位 |
| `tests/test_utils.py` | — | 金额、分页、校验、状态机、响应结构 |
| `tests/test_csrf.py` | — | CSRF 防护（单独开一个启用 CSRF 的应用） |
| `tests/test_auth.py` | TC-01、TC-02、TC-13 | 注册登录、锁定限流、会话与记住我 |
| `tests/test_upload.py` | TC-10 | 上传白名单、魔数校验、大小限制、UUID 命名、归属校验 |
| `tests/test_pages.py` | TC-15 | 协议与规则页、错误页不泄露堆栈、接口结构、客户端隔离 |
| `tests/test_search.py` | TC-09、TC-11 | 首页聚合、列表筛选与排序、分页、关键词搜索与转义、XSS 与 SQL 注入 |
| `tests/test_service_publish.py` | TC-03、TC-04 | 发布门槛、敏感词拦截、编辑下架删除、归属校验、预约下单 |
| `tests/test_admin.py` | TC-04、TC-12、TC-13 | 后台权限、审核、用户封禁与信用分、分类校区敏感词、公告、设置、日志 |
| `tests/test_orders.py` | TC-05、TC-06、TC-07、TC-08、TC-20 | 三类订单全链路、取消与超时、并发互斥、越权 403、快照 |
| `tests/test_goods.py` | TC-06、TC-16、TC-18 | 商品发布、求购、原价校验、违禁词、编辑下架删除、我的发布 |
| `tests/test_tasks.py` | TC-07 | 任务发布、报酬口径、截止时间、取消与删除、详情可见性 |
| `tests/test_batch1_fixes.py`—`test_batch4_fixes.py` | — | 四批 bug 修复的回归测试：流程阻断、文案与校验、体验项、资料与联系方式可见性 |
| `tests/test_deactivate_account.py` | — | 注销账号（FR-A11）：进行中订单拦截、二次确认、个人信息脱敏、内容下架、审计留痕 |
| `tests/test_timezone.py` | — | 时区：强制 +08（不依赖部署环境）、SQLite 与应用层两套时钟对齐、迁移 005 把历史时间戳拨正 |
| `tests/test_list_filter.py` | — | 列表页筛选条：下拉框一改就筛选、窄屏折叠成「筛选」按钮（前端脚本行为 + 服务端筛选口径） |
| `tests/test_content_images.py` | — | 内容图片：编辑页显示已有图片、去掉的图提交时删除、详情页图片区、卡片封面 |
| `tests/test_auto_migrate.py` | — | 启动时自动补跑迁移：不建表、不建库文件、只跑待执行的 |

---

## 开发约定

这几条是第 0 步定下的模式，后续所有模块都照抄，不要另起炉灶。

### 结构与数据

- **`database/schema.sql` 是数据库结构的唯一来源。** 不使用 `db.create_all()`、不使用
  Alembic、不用 ORM 改表。结构变更走 `database/migrations/`，并同步改 schema.sql、
  数据字典与 SRS。
  （应用启动时会补跑编号大于 `user_version` 的迁移文件——托管平台没有 shell，
  没人跑得了 `migrate.py`；补跑的是已有迁移文件，建表仍然只走 `init_db.py`。
  详见 `app/db_migrate.py`。）
- **金额一律用整数「分」存库**，字段名以 `_cents` 结尾；JSON 接口返回「元」的字符串
  （`"30.00"`），前端不做浮点运算。
- **时间统一 `YYYY-MM-DD HH:MM:SS`，时区 Asia/Shanghai。** ORM 里用 `LocalDateTime`
  类型，存读都是这个格式；`created_at` 由 SQLite 的 `datetime('now','localtime')` 生成，
  `updated_at` 由 ORM 的 `onupdate` 写入（schema.sql 里的触发器是裸 SQL 更新的兜底）。
  **时区由应用自己保证**：启动时强制把进程时区设为 Asia/Shanghai（并校验实际偏移，
  没有 tzdata 的精简镜像上退回等效的 POSIX 时区串），见 `app/utils/timezone.py`。
  境外托管平台的容器通常预设 `TZ=UTC`，而 `setdefault` 不会覆盖已存在的环境变量——
  不强制设置的话，数据库写的时间戳会比应用层慢 8 小时，账号锁定、IP 限流、
  订单超时这些"拿库里时间戳跟当前时间比"的判断会整个失灵（2026-12-29 线上实测）。
- **状态字段存短英文枚举**，前端显示中文文案。枚举取值以 `app/models/base.py` 为准，
  `tools/check_models.py` 会逐项核对它与 schema 的 CHECK 约束是否一致。

### 接口

- 所有 `/api/*` 返回统一结构：`{"code": 0, "message": "ok", "data": {}}`，
  业务码与 HTTP 状态码一一对应（SRS 8.4）。用 `app/utils/response.py` 的 `ok()` / `fail()`。
- 分页参数统一 `page` / `page_size`，默认 12，最大 50，用 `app/utils/pagination.py`。
- 所有写操作都要校验：登录态、角色、CSRF、数据归属、状态。校验不全就返回 403/409。

### 业务规则

- **BR-15：状态变更只有一个入口。** 业务代码不直接写 `obj.status`，一律调用
  `app/services/state_service.py` 的 `transition_order()` / `transition_content()`。
  非法流转抛 `StateConflict`（409）。
- **状态机按业务类型分台，别混用状态词。** 三类内容的“在架”状态不一样：
  服务 `online`、商品 `on_sale`、任务 `open`（商品还多 `reserved` / `sold`，
  由订单驱动）。`transition_content()` 按对象的 `biz_type` 自动选机器，
  但新增状态词时要改对应那台，不能拿服务那套去校验商品——
  否则 `pending → on_sale` 会被判成非法流转（409）。对照表见 SRS 6.2。
- **SRS 6.9：订单状态与业务表状态必须在同一事务内一起改。**
  `transition_order()` 已经封装好，别绕开它。
- **BR-13：审核、封禁、扣分、配置修改必须写 `audit_logs`。**
  用 `app/services/audit_service.py` 的 `log_admin_action()`。
- **BR-18：业务校验在前，数据库约束兜底。** 校验函数统一放 `app/utils/validators.py`，
  数据库约束不得比 SRS 更严。

### 页面

- 标题格式统一「页面名 · 校园帮」；主色蓝绿；状态标签必须带文字，不能只靠颜色区分。
- 删除、下架、封禁、扣分等操作加 `data-confirm="..."` 做二次确认。
- 列表页三态齐全：正常、空状态、错误。

---

## 数据库结构变更

`database/schema.sql` 是结构的唯一来源。改结构走这条链路：

1. 在 `database/migrations/` 新增 `NNN_xxx.sql`（编号 = 迁移后的 `PRAGMA user_version`，
   先跑 `python database/migrate.py --status` 确认下一个可用编号）。
2. 迁移文件里用 `BEGIN TRANSACTION;` … `COMMIT;` 包住全部语句——
   `sqlite3.executescript()` 执行前会隐式提交，`migrate.py` 代劳不了。
3. 同步修改 `database/schema.sql`、ORM 模型、`database/数据字典.md`
   （`python database/generate_data_dictionary.py` 重新生成）、`database/数据库设计说明.md`。
4. 需求文档若受影响，走修订记录更新版本号与受影响章节。
5. 跑完四条自检命令。

### 变更记录

| 版本 | 迁移 | 说明 |
|---|---|---|
| V1.1 | `002_add_governance_tables.sql` | 校区、敏感词库、拉黑、登录尝试四张表；services/goods/tasks 增加 campus_id；reviews 增加 dimension_scores；users.role 扩展 auditor / support |
| V1.2 | `003_add_images_user_id.sql` | images 增加 user_id 记录上传者，`target_id = 0` 表示尚未绑定到内容——否则 8.3 的“删除已上传但未提交的图片”无法校验归属（10.2 越权要求）。需求文档同步升到 V1.3 |
| V1.3 | `004_add_user_contact_visibility.sql` | users 增加 contact_visibility 记用户自己的联系方式可见性选择（`private` / `after_order`），默认 `after_order` 与迁移前行为一致。需求文档同步升到 V1.4 |

---

## 提交规范

- 分支：`feature/step-N-xxx`，不直接推 `main`。
- 每个 PR 至少 1 人评审。
- 提交前跑完上面四条自检命令。
- 一次提交只做一件事（一个步骤或一个模块）。
