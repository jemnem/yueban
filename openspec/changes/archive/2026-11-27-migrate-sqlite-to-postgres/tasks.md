# 任务：SQLite → PostgreSQL 迁移

## 1. 基础设施准备

- [x] 1.1 requirements.txt 增加 `psycopg[binary]` 与 `alembic`，验证安装
- [x] 1.2 编写 `docker-compose.yml`（PG 16-alpine，卷持久化，5432 端口，健康检查），本地起库验证
- [x] 1.3 `backend/.env` 增加 PG `DATABASE_URL`（保留 SQLite 值注释备查）；config.py 校验缺省时的报错文案附 docker-compose 指引

## 2. 模型与类型升级

- [x] 2.1 `models.py` 时间列改 `timestamptz`（DateTime(timezone=True)），`utcnow()` 改 aware UTC，梳理所有 `_now()`/ISO 字符串写入点
- [x] 2.2 JSON 列改 `JSONB`（新增 `from sqlalchemy.dialects.postgresql import JSONB`，SQLite 测试兼容处理）
- [x] 2.3 声明 FK + `ON DELETE CASCADE`（全部 lesson 子表）、`UserIdentity`/`Entitlement` 唯一约束、状态列 CHECK 白名单
- [x] 2.4 Alembic 初始化：`alembic init` + env.py 接 SQLAlchemy metadata；生成基线 revision（空库全量建表）
- [x] 2.5 `db.py init_db` 收缩为"alembic upgrade head + 孤儿防御"，删除手写 PRAGMA 清单；迁移期内保留唯一索引等价物由基线 revision 承载

## 3. 方言耦合点替换

- [x] 3.1 `db.py` 导出 `upsert(table)` 工厂（按 dialect.name 选 sqlite/postgresql insert），替换 `zhihu_client._consume` 与 `play._check_analyze_quota` 的直接 import
- [x] 3.2 `stats.py` dashboard 的 days/start/end 过滤改 datetime 比较；`start/end` 参数由前端 ISO 字符串改为可解析时间戳
- [x] 3.3 `main.py` 启动清理的 `started_at` 阈值比较改时间类型
- [x] 3.4 全局 grep 复查残留的 ISO 字符串比较/格式化点（created_at 展示、CSV、时间格式化 helper）

## 4. 数据迁移脚本

- [x] 4.1 编写 `backend/scripts/migrate_sqlite_to_pg.py`：逐表搬运 + 时间戳规范化 + 幂等（先清空目标表）
- [x] 4.2 行数与抽样校验输出（每表 count 对账 + 2 课件/51 session 抽查）
- [x] 4.3 孤儿行清除逻辑（FK 建立前置条件），迁移流程文档化到脚本 docstring

## 5. 测试与配置切换

- [x] 5.1 `conftest.py` 测试库指 PG（独立 test 库 + 每会话清表策略），缺省无 PG 时报错附指引
- [x] 5.2 修复因 JSONB 键序/timestamptz 断言失败的测试；全量 220+ 用例在 PG 上通过
- [x] 5.3 新增用例：并发绑定幂等、PG 配额递增、时间过滤等价、双 worker 启动清理互不误杀（模拟两条 running 不同 started_at）
- [x] 5.4 ctl.sh/README 更新：启动前置条件（docker-compose up db）、迁移脚本用法、回滚步骤

## 6. 切换上线与验证

- [x] 6.1 停写窗口执行数据迁移脚本，行数对账通过
- [x] 6.2 `DATABASE_URL` 切 PG 起服务，两端浏览器冒烟：登录/课件库/创作触发/看板两层钻取/门户四折/埋点上报/深度探究配额
- [x] 6.3 SQLite 文件归档为 `backend/data/app.db.retired`，写入回滚说明（切回连接串 + restart）
- [x] 6.4 提交 Alembic revisions + 迁移脚本 + compose 文件，变更归档
