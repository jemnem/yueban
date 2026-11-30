# postgres-storage Specification

## Purpose
TBD - created by archiving change migrate-sqlite-to-postgres. Update Purpose after archive.
## Requirements
### Requirement: PostgreSQL 作为唯一生产存储
系统 SHALL 通过 `DATABASE_URL`（`postgresql+psycopg://`）连接 PostgreSQL 作为唯一开发/生产存储，并 MUST 提供 docker-compose 的 PG 实例定义；SQLite 文件 SHALL 退役为一次性迁出源。

#### Scenario: 切换连接串启动服务
- **WHEN** `backend/.env` 的 `DATABASE_URL` 指向 PostgreSQL 且执行 `ctl.sh start backend`
- **THEN** 服务正常启动并完成 Alembic 迁移检查，全部 API 可用

#### Scenario: 连接串缺省时给出明确指引
- **WHEN** 未配置可用的 `DATABASE_URL` 且启动服务
- **THEN** 启动失败并输出含 docker-compose 启动 PG 指引的错误，而非神秘堆栈

### Requirement: Alembic 管理 schema 演进
系统 SHALL 使用 Alembic 管理 schema（基线 = 目标模型全量建表），`init_db` MUST 收缩为"执行 Alembic upgrade + 数据修复"，并 MUST 删除手写 PRAGMA 缺列迁移分支。

#### Scenario: 空库一键建表
- **WHEN** 对一个空 PG 库执行 `alembic upgrade head`
- THEN 建出全部 11 张表及索引、约束，应用随后可用

#### Scenario: 新增列不再漂移
- **WHEN** 模型新增列并生成新的 Alembic revision 后在已存在的库上执行 `alembic upgrade head`
- **THEN** 列被添加，无需手写 PRAGMA/ALTER 分支

### Requirement: 时间列统一为带时区类型
全部业务时间列 SHALL 使用 `timestamptz`（UTC 语义），依赖 ISO 文本字典序比较的查询（stats 的 days/start/end 过滤、启动清理的 started_at 阈值）MUST 改为真实时间比较，行为与迁移前等价。

#### Scenario: 看板时间过滤行为不变
- **WHEN** 看板以 days=7/30 或自定义 start/end 查询
- **THEN** 返回的时间窗口聚合与迁移前 SQLite 行为等价（按 UTC 时刻过滤）

#### Scenario: 启动清理按阈值判残留
- **WHEN** 服务重启且存在 started_at 超过 30 分钟的 running 工序行
- **THEN** 仅这些残留行被标记 failed，新写入的 running 行不受影响

### Requirement: JSON 列升级为 JSONB
课件的 content/sandbox/inquiry/script/acquisition 及 PlaySession.decision_seq 等 JSON 列 SHALL 使用 JSONB 存储，读写契约与迁移前一致。

#### Scenario: JSON 产物读写往返
- **WHEN** 写入并读回任一 JSON 产物（如 script_json）
- **THEN** 数据结构等价（键序可差异），全部现有断言通过

### Requirement: 外键与级联由数据库保证
lesson 子表 SHALL 挂 `lesson_id` 外键并 `ON DELETE CASCADE`；应用层 `LESSON_CHILDREN` 清单保留为删除前置校验与孤儿防御，但级联本体 MUST NOT 依赖应用层循环删除。

#### Scenario: 删除课件级联清理
- **WHEN** 删除一个课件
- **THEN** 所有子表关联行（素材/工序/产物/用量/会话/探究卡）随数据库级联消失

#### Scenario: 建约束前孤儿清除
- **WHEN** 迁移脚本建 FK 前发现孤儿行
- **THEN** 先清除孤儿行再建约束，建约束成功

### Requirement: 业务唯一性由数据库约束保证
`UserIdentity(anon_uuid, zhihu_user_id)` 与 `Entitlement(user_key, lesson_id)` SHALL 有数据库唯一约束；关键状态列（lesson.status/script_status/sandbox_status/inquiry_status、GenerationTask.status、session_type/channel）SHALL 加 CHECK 白名单。

#### Scenario: 并发绑定不产生重复行
- **WHEN** 同一 (anon_uuid, zhihu_user_id) 并发绑定两次
- **THEN** 第二次触发唯一约束失败，应用层返回幂等成功，库中仅一行

### Requirement: 方言耦合收敛
`on_conflict` upsert MUST 通过按 engine 方言选择的工厂函数获取；业务代码 SHALL NOT 直接 import `dialects.sqlite`。

#### Scenario: 配额原子递增在 PG 上工作
- **WHEN** 深度分析配额与知乎 API 配额在 PG 上并发递增
- **THEN** 计数正确累加，无超卖

### Requirement: 数据迁移脚本
系统 SHALL 提供一次性幂等脚本将 SQLite 全表数据搬运至 PG（时间戳规范化为 UTC aware），行数 SHALL 可校验一致。

#### Scenario: 全表搬运与校验
- **WHEN** 在停写窗口执行迁移脚本
- **THEN** 各表行数与源一致，抽样行内容等价，脚本可重跑不产生重复

### Requirement: 多 worker 部署安全性
在 PG 下系统 SHALL 支持多 uvicorn worker 并存：并发上限用 DB 计数，启动清理仅按 started_at 阈值标记残留任务，进程间 SHALL NOT 通过内存状态协调关键互斥。

#### Scenario: 双 worker 并存互不误杀
- **WHEN** 两个 worker 同时运行且各自有在跑的生成任务
- **THEN** 任一 worker 重启不会将另一 worker 的 running 任务标记 failed

