# Spec: open-mode

## ADDED Requirements

### Requirement: 模式选择
创作页 SHALL 在素材确认步骤展示锚点预检结果：命中显示「教材锚点：《课目名》」并允许切换课外拓展；未命中 MUST 默认进入课外拓展并提示封面将标注非教材口径。`POST /api/lessons/{id}/generate` 接收 `mode ∈ textbook|open`。

#### Scenario: 锚点命中
- **WHEN** 课题「公车上书」预检命中《戊戌变法》
- **THEN** 默认按教材锚点生成，用户可勾选切换课外拓展

#### Scenario: 锚点未命中
- **WHEN** 课题「王猛新政」预检返回 null
- **THEN** 自动进入课外拓展模式，仍可正常生成

### Requirement: open 模式流水线降级
open 模式 SHALL：Stage 0 旁路锚点（以课题名直接进入）；事实 track 全为 zhihu_ext 且须 ≥1 有效来源；era 过滤与「低权威剔除」放宽为保留；史实核对基准降级为历史常识 + 多源素材互证，可互证的观点分歧不剔除。

#### Scenario: open 模式生成
- **WHEN** open 模式流水线全部通过
- **THEN** lessons.status 为 ready，content_json.mode 为 open

### Requirement: 非教材口径标注
open 模式课件的封面 SHALL 显示「课外拓展 · 纯知乎素材 · 非教材口径」标注，渲染器与分享页一致。

#### Scenario: 封面标注
- **WHEN** 渲染 mode=open 的课件
- **THEN** 封面出现金色标注标签；mode=textbook 或无 mode 字段的旧课件不出现
