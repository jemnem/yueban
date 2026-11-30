# Spec: lesson-content

## MODIFIED Requirements

### Requirement: lesson JSON schema
生成产物 MUST 为结构化 lesson JSON（非 HTML），包含：`meta`（title/subtitle/four 四要素）、`sections`（01-04 屏：dim/fact[]/figure{type,data}/caption/sources）、`questions`（恰好 3 个：statement/ask/type ∈ person|institution|pattern）、`theme`（id，缺省 `default`）、`kg`（可选，`{entities, triples}`，缺省 `{}`）。每条 fact 为对象：`{text, track, sources}`。旧 lesson 无 `kg` 字段时 MUST 正常渲染与编辑（向后兼容）。

#### Scenario: 产物结构校验
- **WHEN** 流水线落库前校验 lesson JSON
- **THEN** 缺少任一必需字段（如 questions 不足 3 个）则结构检查拒绝；缺 kg 字段不拒绝

#### Scenario: 旧数据兼容
- **WHEN** 读取无 kg 字段的历史 lesson
- **THEN** 渲染、编辑、单屏重生成均正常工作
