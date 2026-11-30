# add-player-portal · 技术设计

## Context

- 管理端（FastAPI + Vue3 admin SPA）已交付：登录墙（用户名密码+会话表）、四部曲生成管线（lesson/sandbox/script/inquiry JSON）、PlaySession 埋点管道（含 `channel` 字段，`getChannel()` 已区分 admin/web）、配置中心。
- 登录墙白名单已预留 `/api/catalog`、`/api/micro` 公开端点（无需改墙）。
- `Lesson` 表无上架概念：`script_status=ready` 是"主编审核通过"，不等于"玩家可见"。
- 玩家侧唯一公开面是旧分享 token 读端点；无门户、无公开目录。
- 体验原型已验证（`prototypes/portal-v1.html`）：四折卷宗（顺序解锁）、竖屏一屏一抉择、三钩子、渐进式登录。
- 知乎 OAuth 事实：授权入口 `openapi.zhihu.com/authorize`（app_id + 固定 redirect_uri + response_type=code），code 换 token 必须服务端（app_key 不进前端）；应用审核周期不确定；回调域名需线上固定（依赖 CloudBase 部署）。

## Goals / Non-Goals

**Goals:**
- P0：匿名玩家从链接直达：卡片墙 → 包详情（四折卷宗）→ 剧本杀玩到结局 → 完局解锁折二/三/四（复盘/沙盘/案卷+证据卡）
- P0：`channel=web` 埋点进现有 `play_sessions` 看板，无新统计栈
- P1：知乎 OAuth 批准后，登录激活——云存档/进度/结局卡收藏，匿名进度无损合并
- 上架/权益模型从第一天起为 V0.2 支付预留，接入时零重构

**Non-Goals:**
- 支付（V0.2 独立变更）
- 微局渲染器、PWA/分享结局卡 PNG（V0.2 视觉最小包）
- 收藏夹画像推荐、创作者身份（V2）
- 教师端任何改动（四件套管理端照旧全开）

## Decisions

### D1 · 双 SPA：portal 独立顶层目录，共享渲染层跨目录引用
- **决策**：`portal/` 为仓库顶层独立目录（与 `backend/`、`frontend/` 平级），独立 vite 构建、独立 package.json；共享渲染器/引擎提取到 `frontend/src/shared/`，portal 经 vite alias（`@shared` → `../frontend/src/shared`）跨目录引用，不用 monorepo 工具、不复制代码。
- **理由**：安全边界（公开包物理上不含管理端代码）；移动优先 CSS 与桌面后台互不拖累（已有全局样式污染前科）；对应 CloudBase `/` 与 `/admin/` 两条静态托管路径。
- **备选被拒**：同一 SPA 路由分流——管理端代码仍可被下载、样式互踩、部署路径耦合。

### D2 · 上架状态：`is_published` 与 `script_status` 正交
- **决策**：Lesson 加 `is_published`（bool）+ `published_at` 两列。玩家可见 = `is_published AND script_status='ready'`；管理端课件库加"上架/下架"行内操作。
- **理由**：主编审核通过 ≠ 对玩家发布（教师私包不暴露）；两列 ALTER 即得，无 Alembic 债。
- **备选被拒**：复用 `ready` 当发布（教师私包泄漏）；独立 `packages` 表（过度设计，当前 1 lesson = 1 包）。

### D3 · 公开数据面：只读投影端点，不暴露内部 JSON
- **决策**：`GET /api/catalog` 返回卡片墙字段（title/era/tags/时长/锁门密度/四折可用性）；`GET /api/play/{id}` 返回该包四折的**投影**（script_json 按玩家视角裁剪；sandbox/content/inquiry 原样只读）。未上架 → 404。
- **理由**：`script_json` 含 `review_marks`、`plausible`（史实标记）等内部字段——**直接下发会剧透 D9 信息时序**（史实选项暴露=锁点失效）。折一游玩投影剔除这些字段；折二复盘页（完局后）才下发揭示数据。
- **备选被拒**：直接下发 `lessons.script_json`（剧透 + 内部字段泄漏）。

### D4 · 四折解锁：进度驱动，锁在数据不在前端
- **决策**：折二/三/四的解锁条件 = 该 `user_key`（匿名 uuid 或登录用户）存在完局 `play_sessions` 记录。`GET /api/play/{id}` 的投影按此动态返回：未完局时折三/四数据（sandbox/inquiry/content）不下发（服务端裁剪，不只是前端置灰）。
- **理由**：D14 防开图作弊必须是服务端约束——前端置灰可被开发者工具绕过。
- **备选被拒**：前端本地判断（一抓包就破）。

### D5 · OAuth 与身份合并：uuid 先行、绑定合并
- **决策**：
  - 匿名 `localStorage.uuid` 即身份（P0 全功能）；`user_identities(anon_uuid, zhihu_user_id, bound_at)` 表；
  - OAuth 流：`/api/oauth/start`（生成 state，302 跳知乎 authorize）→ 知乎确认 → 回 `/api/oauth/callback?code&state`（云函数层换 token，取 zhihu_user_id，绑定当前 uuid）→ 下发门户会话（复用 AdminSession 机制另建 `portal_sessions`，或同表加 kind 字段——**选同表加 `kind` 列**，少一张表一套校验）；
  - 进度合并：绑定后 `play_sessions`/`play_progress` 的 `user_id` 从 uuid 改挂 zhihu_user_id（写时绑定，历史行不回填，报表按 user_key 归并）。
- **理由**：D14"登录不是游玩门票"——匿名先行，OAuth 是增益；code 换 token 在云函数（app_key 不进前端）是 v3 红线。
- **备选被拒**：登录后才可玩（违背 D14）；token 换发在前端（app_key 泄漏）。

### D6 · 权益预留：entitlements 表 + 数据期隐式免费
- **决策**：`entitlements(user_key, lesson_id, source, granted_at)`；数据期（V0.2 支付前）上架包对 `channel=web` 全免费，**不逐行插表**，校验逻辑为"上架包默认免费，行存在则按行"；V0.2 支付接"插行"即可。
- **理由**：零维护成本 + 为买断/会员/兑换码三种授权 source 留位。

### D7 · 游玩页：引擎复用、壳重写、竖屏优先
- **决策**：`Script.vue` 的状态机/`evalRule`/主题 resolver 提取到 `shared/`，portal 游玩页新写移动壳（笺条选项大按钮、钤印反馈、时间轴只点已过节点）；渲染器组件（`SandboxBoard`/`LessonRenderer`/`InquiryBoard`）整体复用，只做移动端断点适配。
- **理由**：E1"运行时零 AI、纯确定性"——引擎是纯函数，天然可复用；壳按 D15 竖屏纪律重做。
- **备选被拒**：Script.vue 整页复用（桌面壳+审核模式耦合，改造成本高于重写壳）。

## Risks / Trade-offs

- [OAuth 审核周期不确定，且依赖线上回调域名 → CloudBase 部署需提前] → P0 完全不依赖 OAuth（风险 #14 预案：门户全功能照常）；申请与部署并行，批准后 P1 增量上线
- [`play` 投影漏发内部字段导致剧透] → 投影层用白名单字段构造（不是剔除），加一条集成测试断言响应不含 `plausible`/`review_marks`
- [服务端裁剪折三/四增加每次请求成本] → 单包数据量小（<200KB），SQLite 本地查询，P0 可忽略；规模化后再加缓存
- [匿名 uuid 换设备即丢进度] → 这是登录收益的设计意图（不是 bug）；页脚与"我的"页明示
- [admin/portal 双构建维护面变宽] → 共享渲染层单一来源；CI 两端 build 必须全绿
- [沙盘/案卷整包下发在低带宽移动端较重] → 折三/四按需拉取（点击开卷才 load），非首屏

## Migration Plan

1. 后端先行：加列/建表（`is_published`、`user_identities`、`entitlements`、`portal_sessions` kind 列）→ catalog/play 端点 → pytest 全绿
2. 前端：提取 shared 渲染层（admin build 必须保持全绿，证明提取无回归）→ portal SPA P0 → 浏览器端到端冒烟
3. P1：CloudBase 部署（拿回调域名）→ OAuth 应用创建/申请 → 批准后接 callback + 合并逻辑
4. 回滚：portal 静态包独立部署，任意时刻下线 portal 不影响管理端；后端新端点均为增量，无破坏性变更

## Open Questions

- 折四「议史」首版形态：完整 LessonRenderer 6 屏原样放（本设计默认，零成本），还是按结局关联重组史料（V1 优化，待 P0 数据）
- OAuth 应用创建路径待确认：开放平台个人中心直建 vs 邮件申请（v3 文档旧路径）——P1 前由产品负责人到后台确认
- 深局（折三/四）付费边界：数据期全免费（本设计默认），V0.2 定价时重估
