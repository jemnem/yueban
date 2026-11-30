# add-player-portal · 提案

## Why

管理端（供给侧）已闭环：登录墙、四部曲生成管线、主编审核、数据看板、配置中心全部就绪，但**玩家没有任何入口**——产品无法被消费，完局率/分享率等核心验证指标（V0.2 生死线 50 单的前置）无法从真实玩家处采集。原型（`prototypes/portal-v1.html`）已验证四折卷宗的体验形态，本提案将其落成真实产品。

## What Changes

- **新增玩家门户 Portal**：独立移动优先 SPA（与 admin SPA 分离构建），公开访问、免登录可玩：
  - 战役包卡片墙（题材/时长/锁门密度/免费标）+ 微局入口位
  - 战役包详情页「四折卷宗」：折一入局（剧本杀）→ 折二揭底（复盘）→ 折三观势（沙盘）→ 折四议史（案卷+证据卡）；折二至四完局后解锁
  - 竖屏游玩页（复用 Script 引擎状态机与主题系统，重写移动壳），匿名游玩全程可达结局
  - 我的页：匿名 uuid 态 + 登录收益说明；登录后云存档/进度/结局卡收藏
- **后端新增公开 API**（不挂管理端登录墙）：
  - `GET /api/catalog`：已上架战役包目录（含四折元数据）
  - `GET /api/play/{lesson_id}`：已上架包的游玩数据（script_json/sandbox_json/content_json/inquiry_json 只读投影）
  - `POST /api/oauth/...`（P1 阶段）：知乎 OAuth 回调换 token、uuid 绑定合并、云存档读写
- **上架链路最小化**：Lesson 表加 `is_published`/`published_at` 列（管理端操作），`script_status=ready` 与 `is_published` 正交
- **埋点**：portal 渠道（`channel=web`）复用现有 `play_sessions` 管道，游玩页补齐剧本杀埋点
- **权益表预留**：`entitlements` 表（user_key/lesson_id/source/granted），数据期全部隐式免费，为 V0.2 支付不留重构债

### 阶段切分（本提案范围）
- **P0 匿名门户**（本提案核心）：SPA + 目录 + 游玩 + 四折解锁 + 埋点，不依赖任何外部审批
- **P1 OAuth 登录**：知乎 OAuth 应用批准后启用登录/云存档；申请与部署并行推进，未批准不阻塞 P0
- **P2 商业化**（不在本提案）：支付接 entitlements、微局渲染器、三钩子，走 V0.2 路线

## Capabilities

### New Capabilities
- `player-portal`: 玩家门户 SPA——卡片墙、四折卷宗详情页、竖屏游玩、我的页（匿名/登录态）
- `public-catalog`: 公开目录与游玩数据 API（catalog/play 只读投影）+ 上架状态管理
- `zhihu-oauth`: 知乎 OAuth 登录（P1）——授权跳转、code 换 token、uuid↔知乎 ID 绑定合并、云存档
- `player-entitlements`: 权益模型——数据期全免费的隐式授权 + entitlements 表预留

### Modified Capabilities
- （无——管理端既有能力不动；`play_sessions` 统计管道已有 `channel` 字段，portal 仅作为新渠道数据源接入，无 spec 级行为变更）

## Impact

- **代码**：
  - 新建 `frontend/portal/`（或等价的双入口结构，见 design.md）——移动优先，复用 `Script` 状态机/`SandboxBoard`/`LessonRenderer`/`InquiryBoard` 渲染器与 `beacon.ts`
  - `backend/app/models.py`：Lesson 加 2 列；新表 `user_identities`、`entitlements`
  - `backend/app/api/`：新 `catalog.py`、`oauth.py`；登录墙白名单已预留（`/api/catalog`、`/api/micro`），无需改墙
- **API**：新增公开端点（catalog/play/oauth），现有管理端 API 契约不变
- **依赖**：知乎 OAuth 应用（P1 前置：线上固定回调域名 → CloudBase 部署提前）；无新第三方库
- **合规**：D15 页脚匿名采集隐私说明；OAuth 最小范围、明示用途、不做训练（D13）
- **风险**：OAuth 审核周期不确定（预案：全功能照常，仅云存档延迟）；沙盘/案卷提前可见的剧透风险由「完局解锁」约束
