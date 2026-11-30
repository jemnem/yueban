# Design: product-review-gate

## Context

代码现状（已核实）：

- **审核覆盖 1/4**：人工审核仅存在于剧本杀链路（`api/script.py` review approve→ready / reject→带 feedback 重跑 S2-S4）。导读/沙盘/探究由 `runner.py`/`sandbox_runner.py`/`inquiry_runner.py` 生成完成后直接落 ready 状态，无审核环节，也无编辑界面（剧本杀有 canvas 编辑器，其余没有）。
- **上架被绑架**：`api/play.py` 中 `play_progress`（首页进度墙）、`play_data`、`_published_or_404` 均硬性要求 `lesson.is_published AND script_status=="ready"`——剧本杀不过审，导读/沙盘/探究再 ready 也不可见。
- **play 端已是逐产物投影**：`play_data` 返回各产物可用性标志（`content/sandbox/inquiry` 各自的 status 判断），说明产物级闸门的基础已在，只需改判定条件与状态值域。
- **portal 无客户端缓存**：每次进入一次性拉取产物数据，局中不回源——"会话中驳回不中断、刷新后不可玩"由服务端闸门自然保证。
- **技术底座**：PostgreSQL 17（docker compose `db`，Alembic 迁移管理，`init_db()` 执行 upgrade head）；lesson 行上已有 per-product status 列（`status`/`sandbox_status`/`inquiry_status`/`script_status`）与 JSONB 内容列；feedback re-prompt 机制四路 runner 均支持。

本变更是 `ai-content-ops-loop` 的前置依赖：AI 批量产出的四类产物必须有正确的审核去处，闭环的"人工把关"才成立。

## Goals / Non-Goals

**Goals:**

- 四类产物统一审核状态机，生成完成必进 pending_review。
- 草稿制重生成：驳回/AI 重写产出全新草稿，正式内容不被破坏。
- 课题级上架单按钮（≥1 approved 才可点）+ 产物级可见性。
- 课件库融合：状态徽标 + 可复用审核面板组件。
- 存量数据无缝回填。

**Non-Goals:**

- 四类产物的自由文本编辑器（canvas 编辑器保持现状，仅剧本杀有）。
- 洞察引擎/建议流/规则自成长（属 ai-content-ops-loop，但其审核队列将复用本变更的审核面板组件与 API）。
- 用户侧产物开关（用户只看到 approved 产物，无自主选择）。
- Postgres 迁移、通知/触达。

## Decisions

### D1. 数据模型：草稿暂存表 + status 值域扩展

```
content_drafts: id, lesson_id, product(content|sandbox|script|inquiry),
               draft_json, status(pending_review|approved|rejected),
               feedback_note(驳回意见), created_at, decided_at
```

- 四类产物的正式内容仍存于 lesson 行既有 JSON 列与 status 列——**正式内容列只被"草稿 approved 原子切换"写入**。
- status 列值域扩展为 `draft → generating → pending_review → approved`（rejected 不落在正式列上，只落在草稿上——正式内容不存在"驳回"态）。不改列结构，仅值域扩展。
- 备选（否决）：为每产物加 draft_json 列——四列翻倍且草稿可多份迭代，独立表更干净。

### D2. 状态机与落库点

```
生成管线完成 → 落 pending_review（原为 ready）
草稿 approved → 原子切换：正式 JSON 列 ← draft_json，status ← approved，草稿下线
重生成中    → 正式 status 保持不变（approved 不动），新草稿独立流转
生成失败    → 正式 status 不变，草稿留 failed 记录（detail 在 ops 层或 draft note）
```

改造点：四个 runner 的落库收尾处（原写 ready）改写 pending_review；`_published_or_404`/投影逻辑按 D4 调整。

### D3. 驳回 = 对草稿的意见，产出全新草稿（增量式非破坏式）

- 驳回对象是 content_drafts 中的草稿：草稿置 rejected + feedback_note 留档，同时以意见为 feedback 调对应 runner 生成**新草稿**（新 content_drafts 行，pending_review）。
- 四路分发复用既有 feedback re-prompt：剧本走 script_runner（已验证）、导读走 runner 相关阶段、沙盘/探究走其 runner 的 feedback 重问。
- `POST /api/review/{lesson_id}/{product}/approve`：切换草稿为正式；`/reject`：意见必填 → 触发新草稿。
- 不提供自由编辑：审核面板只读；正式内容在整个生命周期中没有任何被直接修改的路径。

### D4. 上架与可见性语义

- **上架 = 课题级单一按钮**（复用 is_published）：无任何产物 approved 时按钮置灰（前端禁用 + 后端校验双重把关）；≥1 approved 即可上架。
- **可见性 = 产物级**：play 各端点闸门改为"对应产物 approved"；`play_progress`/catalog 列出条件放宽为 `is_published AND (至少一个产物 approved)`。
- 上架动作不改产物状态——它只翻转课题开关；产物可见性永远由各自 approved 决定。

### D5. 在玩会话连续性

保持现有机制并固化为规格：portal 一次性加载（无客户端缓存）→ 会话中草稿流转（驳回/重生成/切换）不影响进行中的局；刷新后服务端闸门按正式内容当前状态即时生效。无需引入缓存失效机制。

### D6. 审核面板与课件库融合：一份数据，两个视图

```
唯一事实源：产物 status + content_drafts
  ├─ 课件库（Library）= 内容资产视图："按课题看"
  │    · 课题卡片四产物状态徽标（⟳生成中/●待审核n份/✓已通过/✗驳回）
  │    · 课题详情内嵌审核面板
  └─ （未来）运营中心审核队列 = 待办工作流视图："按待办看"
       · 复用同一审核面板组件与 API
```

- 审核面板（`ReviewPanel.vue`）设计为独立可复用组件：产物 tab 切换、正式版/草稿版只读预览（按产物类型渲染，复用 portal 展示逻辑简化版）、通过/驳回（意见必填）、上架按钮（置灰逻辑）。
- 现有剧本 canvas 编辑器保持不变；审核流只用只读预览。

### 流程图（单产物生命周期）

```
                 ┌─────────────┐
   生成管线完成 ──▶ pending_review │◀──┐
                 └──────┬──────┘    │ 驳回(意见)
              管理员预览 │           │ = feedback → 新草稿
            ┌──────────┴────────┐  │
       通过 ▼                   ▼ 驳回
   ┌──────────┐        ┌──────────────┐
   │ approved │        │  rejected 草稿 │
   │ (正式内容) │        │  + 新草稿生成  │──┘
   └────┬─────┘        └──────────────┘
        │ 课题级上架按钮(≥1 approved 可点)
        ▼
   is_published=true → 用户仅见 approved 产物
   （会话中流转不中断；刷新后闸门即时生效）
```

### UI 线框图

#### W1. 课件库课题卡片（状态徽标）

```
┌─ 岳飞北伐 ────────────────────────────────────┐
│ 剧本杀 ●待审核(1份新草稿)  导读 ✓已通过           │
│ 沙盘   ⟳生成中           探究  ○未生成           │
│ [进入课题 ▸ 内嵌审核面板]                          │
└──────────────────────────────────────────────┘
```

#### W2. 审核面板（可复用组件，课件库与未来运营中心共用）

```
┌─ 岳飞北伐 · 产物审核 ────────────────────────── ─┐
│ [剧本杀 ●待审核] [导读 ✓] [沙盘 ⟳] [探究 ○]        │
│ [ 正式版(用户可见) ] [ ●草稿版 ]                   │
│ ┌──────────────────────────────────────────┐  │
│ │ 第一幕: 汴京陷入……  (只读渲染)               │  │
│ └──────────────────────────────────────────┘  │
│ ┌ 驳回意见（驳回时必填，将作为 AI 重写要求）┐       │
│ └──────────────────────────────────────────┘  │
│ [ 驳回(意见→生成新草稿) ]  [ 通过·切换为正式版 ]    │
│ ─────────────────────────────────────────────  │
│ 课题上架: [ 上架 ]  ← 全部产物未 approved 时置灰    │
└──────────────────────────────────────────────────┘
```

## Risks / Trade-offs

- [play/catalog 闸门条件变更引入回归] → 既有 pytest 覆盖 play 投影逻辑；闸门改造后全量回归 + 新增闸门专项测试。
- [存量 ready 课题在新值域下语义漂移] → 回填脚本 ready→approved 一次性映射，脚本幂等。
- [草稿与正式内容并发] → 切换为单条 UPDATE（PG 行级锁），草稿独立行无写冲突。
- [驳回意见质量差导致重生成循环] → 意见必填 + 长度下限提示；循环次数暂不限制（MVP 规模可控），后续可加轮次上限。
- [脚本 canvas 编辑器与新草稿制并存的心智混乱] → canvas 编辑器入口保留（人工精修场景），审核面板明确标注"只读预览"；MVP 不打通两者写路径。

## Migration Plan

- 上线步骤：合并 → 重启（`init_db()` 自动执行三个 Alembic 迁移：content_drafts 建表 / CHECK 值域换名 + 存量 ready→approved / 存量 pending_review 合成草稿）→（可选）运行回填脚本兜底 → 前端发布（徽标 + 审核面板）。
- 数据迁移无 schema 变更（仅值域扩展 + 新表）。
- 回滚：产物 status 将 approved/pending_review 回填回 ready；content_drafts 留存不影响任何既有流程；前端隐藏徽标与面板即可。

## Open Questions

- 草稿被驳回后是否保留多轮 rejected 草稿历史？→ MVP 保留全部留档（审计价值），列表只显示最新一轮。
- 新草稿生成期间管理员能否再次驳回旧草稿？→ 禁止（同产物同时只允许一个 pending_review 草稿在途），避免意见叠加混乱。
