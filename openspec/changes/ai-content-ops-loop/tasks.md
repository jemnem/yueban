# Tasks: ai-content-ops-loop

> 前置依赖：`product-review-gate` change（产物级审核闸门、content_drafts、审核面板组件）需先行实现。

## 1. 数据模型与基础设施

- [ ] 1.1 在 `backend/app/models.py` 新增四张表：`UserFeedback`、`OpsInsight`（kind 含 rule_change_proposal，含 rule_key/evidence_json）、`OpsAction`、`OpsRules`（条件 DSL/版本/来源/命中与采纳统计，见 design D1/D9）
- [ ] 1.2 在 `app_settings` 注册引擎节奏配置：`ops_insight_interval_hours`（默认 24，0=关闭）与 `ops_rule_review_interval_days`（默认 7，0=关闭）
- [ ] 1.3 编写种子规则导入（六条种子规则写入 ops_rules，source=seed，条件按受限 DSL 表达，见 design D2 规则表），纳入 `backend/scripts/`
- [ ] 1.4 为新表编写最小 pytest：建表、幂等约束（同 user_key+lesson 重复反馈被拒）、状态流转字段默认值、种子脚本幂等

## 2. 用户反馈收集（user-feedback）

- [ ] 2.1 新增 `backend/app/api/feedback.py`：`POST /api/feedback` 公开接口，字段校验失败静默丢弃（对齐 stats beacon 策略），X-User-Key 可选，comment ≤200 字
- [ ] 2.2 新增管理端查询接口：按课题聚合条数/平均分 + 最近评论原文 + 文本关键词计数（供需求呼声规则信号），require_admin 保护
- [ ] 2.3 Portal 新建 `FeedbackCard.vue` 组件（星级 1-5 + 文本框 + 提交态/已提交态），接入 `POST /api/feedback`
- [ ] 2.4 将 FeedbackCard 接入 `portal/src/pages/End.vue`，确认匿名 user_key 随请求携带
- [ ] 2.5 编写接口测试：成功提交、重复提交幂等、非法输入静默

## 3. 洞察引擎：规则判定 + LLM 论证（ops-insight）

- [ ] 3.1 实现规则 DSL 解释器与内置信号词汇表（`pipeline/ops_rules.py`）：信号函数（完局率/分享率/弃坑节点占比/反馈关键词计数/评分均值/库存计数/效果基线对比）+ 封闭算子集（比较/阈值/与或/count），从 ops_rules 读 active 规则执行判定，输出命中信号列表（rule_key+version+数据切片）；词汇表外信号/算子拒绝执行
- [ ] 3.2 编写提示词模板 `backend/app/prompts/ops_insight.md`：输入为命中信号 + 数据切片（含目标课件内容上下文，见 D2），输出 JSON 卡片数组（kind/rule_key/title/rationale/evidence/payload），附 few-shot 示例
- [ ] 3.3 新增 `backend/app/agents/roles.py::run_ops_insight(...)`：调用 llm_client JSON mode（temp 0.2），解析并逐条校验卡片（必含 rule_key 与 evidence），合法卡片落库 ops_insights；回写规则 hit_count/adopted_count；用量自动入 llm_usage
- [ ] 3.4 新增 `backend/app/pipeline/ops_runner.py`：组装 → 规则引擎 → 命中才调 agent → 落库；信号指向既有课题时组装该课件内容上下文（产物类型/章节节点结构/被命中节点上下文）；无命中记录"无命中"且不调 LLM；单卡失败丢弃、整体失败保留旧数据
- [ ] 3.5 实现定时主引擎：应用启动挂 asyncio 后台循环，读 `ops_insight_interval_hours` 到点自动运行（默认开启，0=关闭）；`POST /api/ops/insights/run` 手动立即运行
- [ ] 3.6 编写测试：DSL 解释器各算子正确性、各规则命中/未命中、无命中不调 LLM、课件上下文组装、卡片缺 rule_key 被拒、interval=0 不触发、手动触发一致

## 4. 采纳执行（ops-auto-generation）

- [ ] 4.1 新增 `backend/app/api/ops.py`（require_admin）：`GET /api/ops/insights`（建议流时间线）、`POST /api/ops/insights/{id}/adopt`、`POST /api/ops/insights/{id}/reject`（理由必填）、`GET /api/ops/queue`（草稿审核队列，读前置 change 的 content_drafts）、`GET /api/ops/effects`（效果摘要）
- [ ] 4.2 实现 adopt(topic_suggestion)：内部复用"创建课题 + acquire + generate"服务逻辑（与 api/lessons.py 同层调用，非 HTTP 重入），写 ops_actions(running) 并绑定 target_lesson_id
- [ ] 4.3 实现 adopt(content_optimization)：以洞察 rationale 为 feedback，经前置 change 的 content_drafts 链路为对应产物生成全新草稿（payload 含产物类型），正式内容不动
- [ ] 4.4 实现 ops_actions 失败捕获（status=failed + detail）与重试端点 `POST /api/ops/actions/{id}/retry`
- [ ] 4.5 编写测试：采纳后创建课题并触发管线（mock 管线）、优化洞察产出草稿且正式内容不变、驳回状态流转

## 5. 运营中心工作台（ops-review-workbench）

- [ ] 5.1 `frontend/src/api.ts` 新增 ops 相关 API 封装（run/insights/adopt/reject/queue/effects/retry/rule-proposals），审核相关复用前置 change 的 review API
- [ ] 5.2 新建 `frontend/src/pages/OpsCenter.vue`：三段式布局（见 design W2）——建议流时间线（卡片标注命中规则+证据摘要+已生成待审核产物直达入口，采纳/驳回弹窗）、产物级草稿审核队列（跨课题按时间/来源聚合）、效果摘要
- [ ] 5.3 草稿预览复用前置 change 的 `ReviewPanel.vue`，扩展**溯源链路展示**（命中规则与依据 → 洞察建议与原因 → 采纳动作与时间 → 生成产物）
- [ ] 5.4 接入洞察运行中状态（轮询建议流直到任务完成刷新），失败 action 显示重试按钮
- [ ] 5.5 上架动作：课题级单一按钮，无任何产物 approved 时置灰（前端禁用 + 后端校验，语义遵从前置 change），上架后移出队列并出现在效果摘要
- [ ] 5.6 路由注册 `/ops` 与侧边导航"运营中心"入口（沿用 adminToken 守卫）
- [ ] 5.7 Portal→管理端演示走查：提交反馈 → 定时/手动生成洞察（卡片可见命中规则）→ 采纳 → 生成进度 → 草稿审核（含一例驳回→新草稿；核对溯源链路）→ 通过上架（验证置灰逻辑）→ 效果出现，全链路手工验证并截图记录

## 6. 规则自成长（rule-evolution，AI native 核心）

- [ ] 6.1 编写提示词模板 `backend/app/prompts/ops_rule_review.md`：输入为规则表现报表（各规则命中率/采纳率/生效内容效果/漏报案例），输出 rule_change_proposal 卡片（修订类型：调阈值/修条件/增规则/废规则，含依据与 DSL 修订内容）
- [ ] 6.2 实现历史回放：给定规则集（新/旧）在近 14 天窗口重放规则引擎，输出命中差异对比，写入提案卡片
- [ ] 6.3 实现规则复盘任务：`ops_rule_review_interval_days` 定时触发（默认 7 天，0=关闭），组装规则表现报表 → 最小样本量门槛检查（不足则记录"样本不足"）→ 调 LLM 产出提案卡片落库
- [ ] 6.4 实现提案审批端点：`POST /api/ops/rules/proposals/{id}/approve`（规则版本 +1 切换 active）、`/reject`（留档）、`POST /api/ops/rules/rollback`（回滚到历史版本）
- [ ] 6.5 运营中心规则审批 UI（见 design W4）：提案卡片（修订内容/依据/回放对比/样本量）、规则历史与回滚入口，嵌入 OpsCenter"规则引擎"段
- [ ] 6.6 编写测试：回放差异计算正确性、样本不足不产出提案、批准后版本切换与旧版留存、回滚生效、DSL 修订内容经词汇表校验

## 7. 演示态与收尾

- [ ] 7.1 编写 `backend/scripts/seed_demo_ops.py`：幂等灌入演示数据——示例反馈（含朝代偏好倾向，足以命中"需求呼声"规则）、1 条 pending 洞察、1 份待审核草稿、1 条 rule_change_proposal（含回放对比），种子数据带来源标记可清理
- [ ] 7.2 演示期配置调短周期（洞察 1 天 / 规则复盘 1 天），与生产默认值分离说明写入脚本注释
- [ ] 7.3 全量回归：ops 相关接口与前置 change 闸门语义协同正确、既有 lessons/pipeline/script/stats 接口行为不变（跑既有 pytest 套件）
- [ ] 7.4 核对四个 spec 的每个 Scenario，逐条验证通过后勾选
