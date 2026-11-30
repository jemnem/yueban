# Spec: lesson-pipeline

## MODIFIED Requirements

### Requirement: 八阶段流水线编排
系统 SHALL 按固定顺序执行 11 个编号阶段：0 课题锚点 → 1 素材采集 → 2 素材审核 → 3 事实抽取 → 4 KG 抽取 → 5 史实核对 → 6 观点聚类 → 7 问题生成 → 8 图形规划 → 9 适宜性审核 → 10 结构校验落库。每阶段状态 MUST 落库为 `pending/running/done/failed` 之一，且 `(lesson_id, stage)` 唯一。任一阶段失败 SHALL 保留已完成阶段的产物。

#### Scenario: 完整成功
- **WHEN** 一份教案流水线全部阶段通过
- **THEN** lessons.status 为 ready，content_json 为完整 lesson JSON（含 kg 字段）

#### Scenario: 中间阶段失败
- **WHEN** 事实抽取阶段重试后仍失败
- **THEN** 该阶段标记 failed，此前 done 阶段的产物保留，lessons.status 为 failed，后续阶段不执行

#### Scenario: KG 抽取阶段后移
- **WHEN** KG 抽取阶段完成
- **THEN** 史实核对（阶段 5）可消费其三元组产物，观点聚类及之后的阶段顺序不变
