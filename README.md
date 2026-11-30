# 知乎学伴（zhihu-xueban）

面向历史教学的 AI 课件生成与学习平台：教师端一键生成「剧本杀 + 课前导读 + 沙盘演练 + 深度探究」四折课件，学生在门户侧游玩与复盘。

- **管理端**：课题创建、流水线进度、产物审核、配置中心、统计
- **玩家门户**：移动优先，剧本杀游玩 → 完局解锁导读 / 沙盘 / 深度探究
- **后端**：纯 API，FastAPI + PostgreSQL，LLM 生成全部 fail-closed + 人工审核闸门

## 技术栈

| 层 | 技术 |
|---|---|
| 后端 | Python 3.13、FastAPI、SQLAlchemy 2、Alembic、PostgreSQL 17 |
| 管理端 | Vue 3、TypeScript、Vite 7、Element Plus |
| 门户 | Vue 3、TypeScript、Vite 7 |
| 外部 | OpenAI 兼容 LLM、知乎开放平台（搜索 / 直答 / OAuth） |

## 目录结构

```
backend/            FastAPI 服务、流水线（pipeline/）、AI 角色（agents/）、Alembic 迁移
frontend/           管理端 SPA（教师侧）
portal/             玩家门户 SPA（学生侧，移动优先）
docker-compose.yml  本地 PostgreSQL
ctl.sh              一键启停脚本
docs/               产品与设计文档
openspec/           OpenSpec 变更规格
scripts/            运维/调试脚本
```

## 快速开始

前置：Docker、Python 3.13、Node.js 20+。

```bash
# 1. 数据库
docker compose up -d db

# 2. 后端配置
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env      # 按注释填写 DATABASE_URL / LLM / ADMIN_PASSWORD_* / SETTINGS_SECRET
cd ..

# 3. 一键启动（启动前自动执行 alembic upgrade head）
./ctl.sh start
```

常用命令：

```bash
./ctl.sh status            # 查看三个服务状态
./ctl.sh restart backend   # 只重启后端
./ctl.sh stop              # 全部停止
```

## 端口

| 服务 | 地址 | 说明 |
|---|---|---|
| 后端 API | http://localhost:8001 | Swagger: `/docs` |
| 管理端 | http://localhost:5173 | `/api` 代理到 8001 |
| 玩家门户 | http://localhost:5174 | `/api` 代理到 8001 |

## 环境变量

后端全部配置位于 `backend/.env`（模板见 [backend/.env.example](backend/.env.example)），启动时缺失必填项会直接拒绝启动。

| 变量 | 必填 | 说明 |
|---|---|---|
| `DATABASE_URL` | 是 | PostgreSQL 连接串，`postgresql+psycopg://...` |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD_SALT` / `ADMIN_PASSWORD_HASH` | 是 | 管理端登录；hash 生成命令见 `.env.example` |
| `SETTINGS_SECRET` | 是 | Fernet key，用于加密落库的密钥类配置 |
| `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL` | 是 | OpenAI 兼容端点；也可在管理端「配置中心」填写 |
| `LLM_MODELS_JSON` | 否 | per-agent 模型覆盖，JSON |
| `ZHIHU_API_BASE_URL` / `ZHIHU_ACCESS_SECRET` | 否 | 知乎开放平台 |
| `ZHIHU_OAUTH_APP_ID` / `ZHIHU_OAUTH_APP_KEY` / `ZHIHU_OAUTH_REDIRECT_URI` | 否 | 门户 OAuth 登录，未申请时留空 |
| `CORS_ORIGINS` | 否 | 允许的前端来源，逗号分隔，默认 `http://localhost:5173,http://localhost:5174` |
| `MAX_CONCURRENT_GENERATIONS` | 否 | 课件生成并发上限，默认 3 |

## 数据库迁移

Alembic 管理 schema，迁移文件在 `backend/alembic/versions/`。`./ctl.sh` 在启动 uvicorn 前自动执行 `alembic upgrade head`；手工执行：

```bash
cd backend && .venv/bin/alembic upgrade head
```

新迁移：修改 `app/models.py` 后 `alembic revision --autogenerate -m "说明"`，检查生成的脚本再提交。

## 测试

测试使用独立的 `xueban_test` 库，不会污染开发数据。

```bash
# 首次：创建测试库
docker compose exec db createdb -U xueban xueban_test

# 运行（仓库根目录）
cd backend && .venv/bin/python -m pytest -q
```

如需指向其他实例，覆盖 `TEST_DATABASE_URL`。

## 配置中心与密钥

管理端可在线修改 LLM / 知乎配置，密钥类配置使用 `SETTINGS_SECRET` 加密后落库，接口只返回掩码。`.env` 中同名项非空时优先生效（运维覆盖通道）。

## 已知限制

- **单 worker 部署约定**：登录失败限流、生成并发控制均为进程内状态，多 worker 下不共享；如需横向扩展需改为共享存储。
- 管理端登录 token 存于 `localStorage`，作为内部工具使用；公开部署建议改 httpOnly Cookie。
- 生成的课件必须经管理端审核通过后才会在门户可见。

## 相关文档

- [玩家门户说明](portal/README.md)
- [产品决策与设计](docs/)
- [OpenSpec 规格](openspec/)
