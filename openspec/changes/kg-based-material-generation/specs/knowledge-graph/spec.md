# Spec: knowledge-graph

## ADDED Requirements

### Requirement: 知识图谱抽取
流水线 SHALL 在事实抽取之后增加「KG 抽取」阶段：从已审核素材中抽取实体（type ∈ person|institution|event|time|place）与三元组 `{s, p, o, source_idx}`。每条三元组 MUST 携带至少一个 `source_idx`，实体名 MUST 采用材料中的规范全名。抽取结果存入 `content_json["kg"]`。

#### Scenario: 抽取成功
- **WHEN** 课题「公车上书」的 KG 抽取阶段完成
- **THEN** content_json["kg"] 含 entities 与 triples，三元组（如 康有为-领导-公车上书）均带有效 source_idx，人物为规范全名

#### Scenario: 抽取失败
- **WHEN** KG 抽取阶段重试后仍失败
- **THEN** 该阶段标记 failed，lessons.status 为 failed，已完成阶段产物保留（与其他阶段语义一致）

### Requirement: 三元组溯源回验（代码守卫）
系统 SHALL 在代码中对三元组执行确定性回验（不依赖提示词）：`source_idx` 为空或越界的三元组丢弃；全部来源 AuthorityLevel < 3 的三元组丢弃。回验后有效三元组数低于 5 条时 MUST 置 `kg.degraded = true` 并继续流水线（不阻断）。

#### Scenario: 无出处三元组
- **WHEN** LLM 抽取输出一条 source_idx 为空的三元组
- **THEN** 该三元组被代码丢弃，不进入 kg

#### Scenario: KG 过薄降级
- **WHEN** 回验后有效三元组少于 5 条
- **THEN** kg.degraded 置 true，流水线继续，relation-map 回退 LLM 填参路径

### Requirement: relation-map 确定性投影
「人物」屏的 relation-map 图形 SHALL 由代码从有效三元组投影生成：中心为度数最高的人物实体（并列时取来源权威更高者），周边节点取与中心相连实体，relation 取三元组谓词，dashed 恒为 false。MUST NOT 经 LLM 填参。投影不可用（中心度数 < 2 或无有效人物三元组）时 SHALL 回退到 LLM 填参路径并在 review_marks 标注。

#### Scenario: 正常投影
- **WHEN** 「公车上书」KG 含 康有为-领导-公车上书、梁启超-参与-公车上书
- **THEN** 人物屏 figure.data 的 center 为康有为，nodes 含梁启超，无孙中山等材料外人物

#### Scenario: 投影降级
- **WHEN** 有效人物三元组不足以构成关系图
- **THEN** relation-map 回退 LLM 填参，review_marks 增加对应标注，lesson 仍可发布

### Requirement: 三元组级史实核对
史实核对 Agent SHALL 注入有效三元组表进行交叉比对，重点检测人物-事件错配与年代错配；拒绝输出仍为坏片段列表（`{fragment, reason}`），剔除逻辑与现有流水线一致。KG 缺失或降级时 MUST 退化为现有整段对账行为，不得因 KG 缺失而失败。

#### Scenario: 检出张冠李戴
- **WHEN** 生成事实将「黄兴」的行为安到「康有为」名下，与三元组矛盾
- **THEN** 该片段被标记为坏事实并在剔除环节移除

#### Scenario: KG 降级时核对不失败
- **WHEN** kg.degraded 为 true
- **THEN** 史实核对按现有方式执行，流水线不因 KG 降级而中断
