# Spec: lesson-content

## ADDED Requirements

### Requirement: lesson JSON schema
生成产物 MUST 为结构化 lesson JSON（非 HTML），包含：`meta`（title/subtitle/four 四要素）、`sections`（01-04 屏：dim/fact[]/figure{type,data}/caption/sources）、`questions`（恰好 3 个：statement/ask/type ∈ person|institution|pattern）、`theme`（id，缺省 `default`）。每条 fact 为对象：`{text, track, sources}`。

#### Scenario: 产物结构校验
- **WHEN** 流水线 Stage 7 落库前校验 lesson JSON
- **THEN** 缺少任一必需字段（如 questions 不足 3 个）则结构检查拒绝

### Requirement: LLM 只产出数据不产出视觉
所有 Agent MUST 只输出结构化数据（类型选择 + 参数填充 + theme.id 引用）；MUST NOT 输出 SVG 代码、颜色值、CSS 或 HTML。

#### Scenario: 图形参数填充
- **WHEN** 图形规划 Agent 处理时间屏数据
- **THEN** 输出为 `{type: "timeline-stagger", data: {...}}`，SVG 由代码组件渲染

### Requirement: 单屏编辑与重生成
`PATCH /api/lessons/{id}/sections/{no}` SHALL 支持两种操作：`{"regenerate": true}` 重跑该屏的抽取与图形；`{"text": ...}` 直接编辑文案。单屏操作 MUST NOT 联动修改 questions 屏。保存为 lesson JSON 整体替换。

#### Scenario: 重生成单屏
- **WHEN** 老师对「01 时间」屏触发 regenerate
- **THEN** 仅该屏的事实与图形更新，questions 保持不变

#### Scenario: 直接编辑
- **WHEN** 老师修改某屏文案并保存
- **THEN** lesson JSON 对应 section 的 text 更新，其他屏与 questions 不变

### Requirement: 分享与导出
`POST /api/lessons/{id}/export` SHALL 生成只读分享（高熵 token 的静态页：lesson JSON + 渲染器打包）。`GET /api/share/{token}` MUST 无需登录可访问，且 token 不可枚举。

#### Scenario: 生成分享链接
- **WHEN** 老师确认导出
- **THEN** 产出可公开访问的静态分享页 URL，内容与当前 lesson JSON 一致
