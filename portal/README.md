# 知乎学伴 · 玩家门户（portal）

独立的玩家侧 SPA（H5 / 移动优先），与管理端 `frontend/`、后端 `backend/` 平级。
体验基准：`prototypes/portal-v1.html`。

## 启动（双构建）

```bash
# 1. 后端
cd backend && .venv/bin/python -m uvicorn app.main:app --port 8001

# 2. 管理端（教师侧，生成与上架）
cd frontend && npm run dev   # 构建产物：npm run build

# 3. 玩家门户（学生侧）
cd portal && npm install && npm run dev   # http://localhost:5174
```

- 门户 dev server 已代理 `/api → localhost:8001`。
- 生产构建：`npm run build`（vue-tsc 类型检查 + vite 打包）。

## 页面结构

| 路由 | 页面 | 说明 |
| --- | --- | --- |
| `/` | 卡片墙 | 已上架包：题名 / 时代 / 钩子 / 时长·抉择数·推演密度 / 免费标识 |
| `/pkg/:id` | 四折卷宗详情 | 壹入局 / 贰揭底 / 叁沙盘 / 肆导读；深折按完局解锁 |
| `/play/:id` | 竖屏游玩页 | 选角色 → 逐幕抉择 → 命运结算 |
| `/end/:id` | 结局页 | 结局卡 + 真实历史对照 + 分享（复制链接） |
| `/me` | 我的 | 匿名身份 / 完局进度 / 登录位（P0 提示「OAuth 申请中」） |

## 共享渲染层（单一来源）

渲染器不复制代码：`@shared` 别名指向 `frontend/src/shared/`（见 `vite.config.ts`）。

- `engine.ts` — 沙盘结算引擎（evalRule / judgeEnding），游玩结局判定复用
- `beacon.ts` — 埋点上报，**门户自动以 `channel=web` 上报**（main.ts 置 `__PORTAL__` 标记；管理端路径为 `admin`）
- `SandboxBoard.vue` / `LessonRenderer.vue` — 折叁 / 折肆渲染器，与管理端同一份
- 改动共享层后需同时构建两端验证：`cd frontend && npm run build && cd ../portal && npm run build`

## 防剧透契约（重要）

后端 `GET /api/play/{id}` 按**白名单投影**：折一数据永不含 `plausible / outcome_hint / real_choice / review_marks`；揭底数据（`reveal` 折）与深折（沙盘/导读/证据卡）**仅在服务端确认完局后**下发。前端不要尝试在未完局时请求深折数据。

## 匿名身份

- 玩家匿名 uuid 存 `localStorage.sb_uuid`，与埋点 `user_id` 同键 —— 进度与统计口径一致。
- 知乎 OAuth（P1）绑定后，同一 uuid 的历史进度不回填、不丢失。
