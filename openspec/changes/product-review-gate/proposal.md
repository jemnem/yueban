# Proposal: product-review-gate

## Why

当前内容产物的审核与上架语义存在两个结构性缺陷：① 人工审核只覆盖剧本杀，导读/沙盘/深度探究生成完成后无审核环节、无编辑手段，事实上可直接发布——违背"任何产物需人工审核后才能上架"的规则；② 课题上架是课题级开关，但闸门却卡在产物级（play 端 `script_status=="ready"` 硬闸），剧本杀没通过会阻止整个课题上架，即使其他产物都没问题。AI 自动内容运营（ai-content-ops-loop）会放大这两个问题，本变更是其前置依赖，需先行实现。

## What Changes

- **四类产物统一审核状态机**：导读/沙盘/剧本杀/深度探究统一 `draft → generating → pending_review → approved` 状态机（复用各产物既有 status 列的值域扩展，不改列结构）；任何产物生成完成即进入 pending_review，跳过审核不可能对用户可见。
- **驳回带意见触发 AI 重生成（增量式，非破坏式）**：人工驳回的对象是草稿（content_drafts 暂存），驳回意见作为 feedback 触发对应产物管线生成**全新草稿**；已 approved 的正式内容永不被驳回或修改，只能被"更好的新草稿通过审核"原子替换。不做自由文本编辑，管理端提供只读预览（正式版/草稿版切换）。
- **上架为课题级单一按钮**：无任何产物 approved 时置灰不可点；至少一个产物 approved 即可上架（复用现有 publish 机制）。上架后用户侧仅见 approved 的产物；某产物未通过不阻止其他产物可见可玩。课题列表（首页进度墙/目录）列出条件从"剧本杀 ready"放宽为"课题已发布且至少一个产物 approved"。
- **在玩会话连续性**：Portal 一次性加载产物数据（无客户端缓存），会话进行中发生任何草稿流转不中断当前局；刷新后服务端闸门即时生效。
- **课件库融合**：课件库课题卡片新增四产物审核状态徽标（含待审核草稿份数），课题内嵌审核面板（只读预览 + 通过/驳回）。审核面板设计为可复用组件——后续运营中心（ai-content-ops-loop）将复用同一组件与 API。
- **存量迁移**：一次性回填脚本将存量 ready 状态映射为 approved，行为与升级前一致。

### 明确不做（backlog）

四类产物的自由文本编辑器（只读预览 + 驳回重生成替代）；洞察/建议/规则引擎（属 ai-content-ops-loop）；用户侧产物级选择开关。

## Capabilities

### New Capabilities

- `product-review-gate`: 产物级审核闸门——四类产物统一审核状态机、草稿暂存与增量式重生成（驳回带意见、不做自由编辑）、只读预览、课题级上架与产物级可见、在玩会话连续性、课件库融合视图。

### Modified Capabilities

（openspec/specs 尚无已归档能力；本变更修改的是既有代码行为——play/catalog 闸门条件与产物 status 值域——但无已归档 spec，故全部为新增需求。）

## Impact

- **Backend**（FastAPI + PostgreSQL 17，Alembic 迁移）：新增 `content_drafts` 表（草稿暂存）；四类产物 status 列值域扩展（draft/generating/pending_review/approved/rejected）；各生成 runner 落库点改为 pending_review；新增 `backend/app/api/review.py`（审核接口：approve/reject/只读预览）；`api/play.py` 闸门条件调整（产物级 approved + 课题级至少一个 approved）；回填脚本。
- **Portal**（Vue 3）：无改动（一次性加载与服务端闸门机制保持，行为符合新语义）。
- **Frontend**（Vue 3 管理端）：Library 课题卡片新增产物状态徽标；课题详情/产物页内嵌可复用审核面板组件（只读预览、通过/驳回、上架按钮置灰逻辑）；现有剧本 canvas 编辑器保持不变。
- **复用不改动**：feedback re-prompt 机制（四路分发到既有 runner）、publish 机制本身、llm_usage 记账。
- **风险面**：play/catalog 闸门条件变更需全量回归（既有 pytest 覆盖 play 投影逻辑）。
