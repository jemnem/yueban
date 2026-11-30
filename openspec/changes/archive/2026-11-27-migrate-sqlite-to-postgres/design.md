# 设计：SQLite → PostgreSQL 迁移

## Context

- 存储层：SQLite 单文件（`backend/data/app.db`，WAL，busy_timeout=5000），11 张表；SQLAlchemy 2.x ORM 为主，少量原生 SQL/方言耦合
- 迁移机制：`db.py init_db()` 用 `PRAGMA table_info` 手写"缺列即 ALTER"清单（已两次因漏列踩坑，lessons.description 即实例）
- 并发模型：单 uvicorn 进程 + BackgroundTasks 线程池；多 worker 明确不支持（启动清理会互杀）
- 数据量：2 课件、51 session、配置/会话/权益等少量行——在线窗口极小
- 方言耦合点：`tools/zhihu_client.py` 与 `api/play.py` 用 `sqlalchemy.dialects.sqlite.insert`（on_conflict_do_update/nothing）；`main.py` 启动清理用 `.returning()`；时间列全为 `String(32)` ISO 文本（字典序比较是 stats 日期过滤的基础）；`conftest.py` 以 `DATABASE_URL` 环境变量隔离测试库

## Goals / Non-Goals

**Goals:**
- PG 成为唯一生产/开发存储；SQLite 退役为一次性迁出源
- Alembic 接管 schema 演进，基线 = 迁移后的目标模型（含类型升级）
- 类型正规化：`timestamptz`、`JSONB`、FK + ON DELETE CASCADE、业务唯一约束、状态 CHECK
- 全部测试（220 个）在 PG 上通过
- 方言耦合代码收敛为可跨库写法（upsert 用 dialect 条件导入或统一 PG）

**Non-Goals:**
- 不改任何 API 契约、前端两端、埋点/看板行为
- 不做多 PG 实例/读写分离/连接池调优（psycopg 默认池够用）
- 不迁移历史 SQLite 文件之外的任何外部数据
- 不引入 ORM 重构之外的查询重写（stats 聚合维持现状，仅时间比较方式改变）

## Decisions

1. **Alembic 而非继续手写迁移**：`init_db` 的 PRAGMA 清单是列漂移事故的根源。基线采用"空库 → alembic upgrade head 直接建目标 schema"，SQLite 旧数据经脚本搬运而非由 Alembic 变换。备选（SQLAlchemy create_all + 手写 PG 清单）被否：等于把漂移问题换个方言重演。
2. **时间列统一 `timestamptz`（UTC）**：替代两套并存（ISO 文本 + AdminSession 的 naive DateTime）。`utcnow()` helper 改为 aware UTC；stats 的 `days`/`start`/`end` 过滤从字符串字典序改为真实时间比较（`>= cutoff`，参数直接传 datetime）。风险点是 PlaySession 决策时长等只用 ms 整数，不受影响。备选（全改 naive UTC DateTime）被否：门户跨时区部署（微局）迟早踩坑。
3. **JSONB + 保留通用 JSON 接口**：模型列声明改 `JSONB`，SQLAlchemy 读写契约不变；将来沙盘/剧本的查询可用 GIN 索引（本期不建）。
4. **FK + ON DELETE CASCADE 替代应用层清单**：`LESSON_CHILDREN` 常量保留为删除前置校验的防御性清单，但级联本体交给数据库。前提：连接层开启外键（PG 默认开启，无需 PRAGMA）。注意先清孤儿数据再建 FK。
5. **upsert 方言收敛**：新建 `backend/app/db.py` 导出 `upsert()` 工厂——按 `engine.dialect.name` 选择 `sqlite.insert` / `postgresql.insert`，调用方（zhihu_client、play 配额）零改动语义。备选（全部强制 PG 方言）被否：测试仍可能用 SQLite 内存库跑纯逻辑单测。
6. **PG 实例用 docker-compose**（`db:16-alpine`，卷持久化，端口 5432），`DATABASE_URL=postgresql+psycopg://...` 驱动选 psycopg 3（SQLAlchemy 2.x 官方推荐）。
7. **数据搬运用一次性 Python 脚本**（`backend/scripts/migrate_sqlite_to_pg.py`）：按表读 SQLite → 规范化时间戳 → 写 PG，幂等（先清空目标表）。不做在线双写——窗口期停服务 5 分钟即可。
8. **多 worker 解禁为"可选"而非默认**：本变更只保证 PG 下多 worker 安全（DB 计数配额 + 原子抢占 + 启动清理改为按 started_at 阈值已就绪），ctl.sh 仍单 worker。

## Risks / Trade-offs

- [时间类型迁移改语义] 字典序比较代码（stats dashboard、启动清理的 `started_at < cutoff`）若漏改 → 过滤失效 → 迁移后必须全量跑 stats 测试 + 冒烟看板
- [JSONB 与 JSON 的写行为差异] JSONB 会重排键/去重 → 对 `decision_seq` 等数组无影响；对以 dict 键序断言的测试需放宽
- [Alembic 基线与 init_db 并存] 双写迁移路径会再次漂移 → init_db 缩减为"仅跑 Alembic upgrade + 孤儿清理"，删除全部手写 PRAGMA 分支
- [测试基础设施依赖 PG] CI/本地必须先起 PG（docker-compose up db）→ conftest 检测 `DATABASE_URL` 缺省时给出明确报错指引，而非神秘失败
- [长事务在新自由度下被滥用] PG 允许跨 LLM 调用持有事务 → 本期不鼓励改写 runner 持会话模式（另行优化），仅解除硬阻塞
- [停机窗口] 搬运期间停止写入 → 当前无线上流量，窗口可忽略；脚本幂等支持重跑

## Migration Plan

1. docker-compose 起 PG → Alembic 建目标 schema（空库）
2. 停写（ctl.sh stop backend）→ 跑 `migrate_sqlite_to_pg.py` → 校验行数一致
3. `DATABASE_URL` 切 PG → 起服务 → 全量测试 + 两端冒烟（登录/课件/看板/门户四折/埋点上报）
4. SQLite 文件归档至 `backend/data/app.db.retired`（不删除）
5. 回滚策略：`DATABASE_URL` 切回 SQLite + `ctl.sh restart` 即回到旧存储（期间新写入会丢失，窗口内可接受）

## Open Questions

- PG 实例最终落在哪（本机 docker / 云托管 RDS）：开发期用 docker-compose，生产宿主待定——连接串进 `backend/.env`，不进代码
- 测试策略最终形态：全测试跑 PG（慢）还是纯逻辑单测留 SQLite 内存库——先全跑 PG 观察时长，>3 分钟再拆分
