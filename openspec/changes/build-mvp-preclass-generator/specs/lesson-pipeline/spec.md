# Spec: lesson-pipeline

## ADDED Requirements

### Requirement: 八阶段流水线编排
系统 SHALL 按固定顺序执行 8 个阶段：课题锚点 → 素材采集 → 事实抽取 → 观点聚类 → 问题生成 → 图形生成 → 内容审核 → 结构校验落库。每阶段状态 MUST 落库为 `pending/running/done/failed` 之一，且 `(lesson_id, stage)` 唯一。任一阶段失败 SHALL 保留已完成阶段的产物。

#### Scenario: 完整成功
- **WHEN** 一份教案流水线全部阶段通过
- **THEN** lessons.status 为 ready，content_json 为完整 lesson JSON

#### Scenario: 中间阶段失败
- **WHEN** 事实抽取阶段重试后仍失败
- **THEN** 该阶段标记 failed，此前 done 阶段的产物保留，lessons.status 为 failed，后续阶段不执行

### Requirement: 并发限制与拒绝
系统 SHALL 限制同时进行的生成任务数（默认 3）。超出时新触发的生成请求 MUST 收到 429 与稍后重试提示，不得进入执行。

#### Scenario: 超出并发上限
- **WHEN** 已有 3 个任务在跑，老师再触发生成
- **THEN** 返回 429，提示稍后再试，不消耗 LLM 额度

### Requirement: 重启清理（选项 A）
应用启动时 SHALL 将所有 running/pending 状态的 generation_tasks 标记为 failed（error 记录 restarted），对应 lessons 标记 failed。系统 MUST NOT 自动重跑中断的任务。

#### Scenario: 进程重启后
- **WHEN** 服务在任务运行中重启并再次可用
- **THEN** 中断任务标记 failed，老师可重新触发生成，系统不自动续跑

### Requirement: SSE 进度上报
`GET /api/lessons/{id}/progress` SHALL 以 SSE 推送阶段事件（stage 名、status、计数）与终态事件（complete）。前端 MUST 能据此渲染分步进度。

#### Scenario: 进度流
- **WHEN** 生成进行中，客户端订阅 progress 端点
- **THEN** 每阶段状态变化推送一条 stage 事件，全部完成推送 complete 事件
