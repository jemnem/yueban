# Tasks: product-review-gate

## 1. 数据模型与状态机

- [x] 1.1 在 `backend/app/models.py` 新增 `ContentDraft` 表（lesson_id, product, draft_json, status, feedback_note, created_at, decided_at，见 design D1）
- [x] 1.2 统一四类产物 status 值域为 draft/generating/pending_review/approved：梳理四个 runner 的落库收尾点，生成完成处由 ready 改为 pending_review
- [x] 1.3 编写存量数据回填脚本（`backend/scripts/backfill_product_status.py`：ready→approved 幂等映射），纳入 `backend/scripts/`
- [x] 1.4 编写 pytest：ContentDraft 建表与状态默认值、回填脚本幂等、同产物在途草稿唯一约束语义

## 2. Play 闸门与可见性（product-review-gate 核心语义）

- [x] 2.1 调整 `api/play.py`：`_published_or_404`/`play_data`/sandbox/inquiry 端点改为"对应产物 approved 即可玩"（替换 `script_status=="ready"` 硬闸）；`play_progress`/catalog 列出条件放宽为"课题已发布且至少一个产物 approved"
- [x] 2.2 编写闸门 pytest：pending_review 不可玩、approved 可玩、单产物未通过不阻塞其他产物、play_progress 列出条件、会话中流转刷新后语义正确

## 3. 审核接口与草稿流转

- [x] 3.1 新增 `backend/app/api/review.py`（require_admin）：`GET /api/review/{lesson_id}/products`（四产物状态+正式/草稿内容 JSON，供只读预览）、`POST /api/review/{lesson_id}/{product}/approve`（草稿原子切换为正式内容并下线草稿）
- [x] 3.2 实现 `POST /api/review/{lesson_id}/{product}/reject`（意见必填）：草稿置 rejected 留档，以意见为 feedback 经四路分发调用对应 runner 生成全新草稿（复用既有 feedback re-prompt 机制）
- [x] 3.3 实现在途草稿互斥：同产物同时只允许一个 pending_review 草稿；驳回旧草稿生成新草稿；重生成失败正式内容不受影响
- [x] 3.4 注册 review 路由到 `main.py`，编写 pytest：approve 原子切换、reject 触发新草稿（mock runner）、正式内容全程不被修改

## 4. 课件库融合（前端）

- [x] 4.1 新建可复用审核面板组件 `frontend/src/components/ReviewPanel.vue`：产物 tab 切换、正式版/草稿版只读预览（按产物类型渲染简化版）、通过/驳回（意见必填）、上架按钮（无任何产物 approved 时置灰）
- [x] 4.2 Library.vue 课题卡片新增四产物状态徽标（⟳生成中/●待审核n份/✓已通过/✗驳回），api.ts 新增 review 相关封装
- [x] 4.3 课题详情内嵌 ReviewPanel（与未来运营中心共用同一组件与 API）

## 5. 演示态与收尾

- [x] 5.1 全量回归：跑既有 pytest 套件，确认 lessons/pipeline/script/stats 行为不变、闸门行为符合新语义
- [x] 5.2 核对 spec 每个 Scenario（状态机/草稿流转/上架置灰/在玩连续性），逐条验证通过后勾选

## 6. 交互重整：审核内嵌产物状态（2026-11-29 增补）

- [x] 6.1 spec/design 更新：撤回与恢复、approved 直接带意见重生成、AI 意见仅在草稿预览显示、审核操作内嵌产物入口
- [x] 6.2 `product_gate.py`：预约草稿履约机制（approved 产物重生成预约 draft_json=None → 管线完成填充；approved 状态期间旧版持续可见）
- [x] 6.3 review.py 新端点：`/{product}/regenerate`（approved 直接重生成，409 在途互斥）、`/withdraw`（approved→draft）、`/restore`（draft→approved）；驳回时 approved 保持 approved
- [x] 6.4 ReviewPanel：按状态分派操作区（pending=通过/驳回、approved=撤回/驳回重生成、draft=恢复发布）；gate_issues 仅草稿预览显示
- [x] 6.5 GET products no-store 防缓存（修复面板数据不刷新）；预约超时自愈（15 分钟未履约标记失败）
- [x] 6.6 测试：撤回/恢复、approved 重生成全链路、在途互斥 409、预约未履约 approve 400（245 全绿）

## 7. 交互终版：撤回=回到待审核（2026-11-29 二次增补）

- [x] 7.1 撤回语义修正：approved → pending_review（回到待审核，用户立即不可见，内容保留）
- [x] 7.2 状态机收敛：approved 唯一操作 = 撤回；重新生成仅发生在待审核状态（提示词占较大比重回喂 AI）
- [x] 7.3 regenerate 端点统一：待审内容留档重生成 / 撤回态预约重生成 / approved 400 引导先撤回 / 在途预约 409
- [x] 7.4 审核通过兼容无草稿态（撤回回来的正式内容直接翻回 approved）
- [x] 7.5 前端操作条收敛：待审核=[重新生成(填提示词)/审核通过]、approved=[撤回（回到待审核）]
- [x] 7.6 端到端实测：撤回→待审核→带提示词重生成→待审核→（可）审核通过，浏览器全流程验证
