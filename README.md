# 学伴（xueban）

当前的知乎学伴是一个面向历史内容的 AI 课件生成与互动学习平台：管理端基于历史主题一键生成课件，用户在门户侧游玩与体验。产品的课件包括「剧本杀 + 课前导读 + 沙盘演练 + 深度探究」

【剧本杀】为入局课件产品，基于“考据过的单人历史抉择体验”，站在真实历史事件的关键接触点上做抉择，玩完后复盘“哪些是历史的必然、哪些是偶然” 。
玩完剧本杀、情绪最热的时刻，通过【课前导读】把“虚构体验”兑换成“真实史实认知"
从“扮演一个人”上升到“执掌一方势力”，通过【沙盘演练】用确定性数值推演体会历史的约束条件
历史其实无关乎【对与错】，一个人所处的位置决定了主张和走向。通过【深度探究】来体验不同视角下不同观点的碰撞

![玩家门户·卷宗架](docs/images/portal-home.png)

## 它能做什么

- **管理端（内容生成侧）**：创建课题、一键生成课件、查看流水线进度、审核产物、在线配置与统计
- **玩家门户（内容消费侧）**：移动优先的游玩体验，先玩剧本杀，完局后逐步解锁课前导读、沙盘演练与深度探究
- **AI 生成 + 人工把关**：课件由大模型自动生成，但全部经过 fail-closed 校验与管理端人工审核，通过后才会对学生可见

## 项目结构

```
backend/    后端服务（API 与 AI 生成流水线）
frontend/   管理端网页（教师使用）
portal/     玩家门户网页（学生使用，手机优先）
docs/       产品与设计文档
scripts/    运维与调试脚本
```

## 技术栈（一览）

| 端 | 技术 |
|---|---|
| 后端 | Python + FastAPI + PostgreSQL |
| 管理端 | Vue 3 + Element Plus |
| 门户 | Vue 3（移动优先） |
| AI | OpenAI 兼容大模型、知乎开放平台 |

## 快速开始

前置：Docker、Python 3.13、Node.js 20+。

```bash
# 1. 启动本地数据库
docker compose up -d db

# 2. 配置后端（按 .env.example 注释填写）
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
cd ..

# 3. 一键启动全部服务
./ctl.sh start
```

启动后访问：

| 服务 | 地址 |
|---|---|
| 管理端 | http://localhost:5173 |
| 玩家门户 | http://localhost:5174 |
| 后端 API | http://localhost:8001（接口文档 `/docs`） |

常用命令：

```bash
./ctl.sh status            # 查看服务状态
./ctl.sh restart backend   # 只重启后端
./ctl.sh stop              # 全部停止
```

## 配置说明

后端全部配置位于 `backend/.env`（模板见 [backend/.env.example](backend/.env.example)），必填项缺失时启动会直接报错提示。主要包括：

- **数据库连接**（`DATABASE_URL`）
- **管理端登录账号**（用户名与密码哈希）
- **大模型接入**（`LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL`，也可在管理端「配置中心」在线填写）

密钥类配置在管理端修改后会加密存储，接口只返回掩码；`.env` 中同名项优先级更高，作为运维覆盖通道。

## 部署

除本地 PostgreSQL 外，也支持部署到腾讯云 CloudBase PG（HTTP 网关接入），由 `DB_DRIVER` 一项切换，两轨表结构保持一致并有自动校验脚本守护。详细步骤见 [cloudbase/](cloudbase/) 与 [backend/.env.example](backend/.env.example) 注释。

