# 提案：SQLite → PostgreSQL 迁移

## Why

当前存储为单文件 SQLite（`backend/data/app.db`，WAL + busy_timeout）。近期修复的并发竞态（生成触发原子抢占、采集哨兵、多 worker 互杀）本质都在绕 SQLite 单写者限制，pipeline 跨 LLM 调用持有写会话的"database is locked"风险随玩家量上升会暴露；数据模型评审欠账（时间戳两套类型、无外键/无 CHECK、手写 PRAGMA 迁移）在 SQLite 上只能继续打补丁。门户放量前是迁移成本最低的窗口（当前仅 51 条 session、2 个课件），且产品规划（百万玩家 schema、L2/L4 数据资产）迟早要分叉。

## What Changes

- **引入 Alembic** 作为 schema 迁移机制，以当前模型为基线（替代 `db.py` 中手写 PRAGMA 迁移清单）
- **新增 PostgreSQL 依赖与配置**：`DATABASE_URL` 支持postgres 连接（psycopg 驱动），docker-compose 提供 PG 实例
- **BREAKING：时间列类型升级** `String(32) ISO 文本` → `timestamptz`（models.py 全部 `created_at/updated_at/started_at/...`）；依赖字典序比较的 stats 日期过滤改为真实时间比较
- **BREAKING：JSON 列升级** `JSON` → `JSONB`
- **补外键与级联**：`lesson_id` 类子表挂 FK + `ON DELETE CASCADE`，替代应用层 `LESSON_CHILDREN` 手写清单（清单保留为防御）
- **业务唯一性落库**：`UserIdentity(anon_uuid, zhihu_user_id)`、`Entitlement(user_key, lesson_id)` 唯一约束；状态列加 CHECK
- **方言耦合点替换**：`sqlite.insert` on_conflict → `postgresql.insert`；WAL pragma 移除
- **数据迁移脚本**：SQLite → PG 一次性搬运（51 条 session、2 课件、配置、会话等全表）
- **单 worker 约定解除**：并发上限改 DB 计数（QuotaCounter 已是 DB 计数，补文档与配置说明）

## Capabilities

### New Capabilities
- `postgres-storage`: PostgreSQL 存储层——连接/驱动/Alembic 迁移基线/数据搬运/类型升级（timestamptz、JSONB、FK/CHECK/唯一约束）与方言解耦

### Modified Capabilities
<!-- 现有 specs 目录无已归档能力规格（openspec/specs/ 为空）；本变更不改变对外 API 行为，仅替换存储层，故无 modified -->

## Impact

- **代码**：`backend/app/db.py`（引擎与迁移重写）、`backend/app/models.py`（列类型）、`backend/app/api/stats.py`（日期过滤）、`backend/app/tools/zhihu_client.py` 与 `backend/app/api/play.py`（upsert 方言）、`backend/main.py` 启动清理（`.returning()` 兼容 OK）、`backend/tests/conftest.py`（测试库指 PG）
- **部署**：`docker-compose.yml`（PG 实例）、`backend/requirements.txt`（+psycopg/binary、+alembic）、`ctl.sh`/README（PG 依赖说明）
- **运维**：PG 备份策略成为新责任；SQLite 文件退役为归档
- **不变**：全部 API 契约、前端两端、埋点/看板行为
