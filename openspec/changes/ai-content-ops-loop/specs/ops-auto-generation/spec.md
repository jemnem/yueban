# ops-auto-generation

## ADDED Requirements

### Requirement: 采纳新建课题洞察自动触发生成
管理员采纳 kind=topic_suggestion 的洞察时，系统 SHALL 自动创建课题并触发现有采集与生成管线（复用 lessons 的 acquire/generate 服务逻辑），记录 ops_actions（target_lesson_id、status）。生成产物 SHALL 进入待审核状态而非直接上架。

#### Scenario: 采纳选题洞察
- **WHEN** 管理员点击某 topic_suggestion 洞察的"采纳"
- **THEN** 系统 创建新课题、启动管线，ops_actions 记录 running，运营中心可跳转查看该课题的生成进度

#### Scenario: 管线执行失败可重试
- **WHEN** 采纳触发的管线运行失败（如采集配额不足）
- **THEN** 对应 ops_actions 状态变为 failed 并记录原因，运营中心提供重试入口，重试复用同一 action

### Requirement: 采纳内容优化洞察生成全新草稿
管理员采纳 kind=content_optimization 的洞察（payload 指定课题与产物类型）时，系统 SHALL 以洞察 rationale 作为 feedback，经 product-review-gate 的统一链路为对应产物**生成全新草稿**（content_drafts，进入待审核），SHALL NOT 修改或驳回已 approved 的正式内容。

#### Scenario: 采纳优化洞察
- **WHEN** 管理员采纳针对课题 X 某产物的 content_optimization 洞察
- **THEN** 系统 以洞察建议为 feedback 生成全新草稿进入待审核队列，已上线正式内容保持可玩且不被改动

### Requirement: 驳回洞察记录理由
管理员驳回洞察时，系统 SHALL 要求填写驳回理由，将洞察状态置为 rejected 并保存理由；被驳回的洞察 SHALL 不再出现在待处理列表。

#### Scenario: 带理由驳回
- **WHEN** 管理员对某洞察点击"驳回"并填写"该朝代已有类似课题"
- **THEN** 洞察状态变为 rejected，理由入库，待处理列表不再显示该卡片
