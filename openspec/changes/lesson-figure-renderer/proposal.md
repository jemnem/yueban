# 提案：课件事实屏图形渲染器

## Why

实证发现（2026-11-23）：`LessonRenderer` 从未渲染 `section.figure` 数据——`plan_figures` 流水线（每屏 1 次 LLM 调用 + KG 投影）生成的 timeline-stagger / event-flow / relation-map / map-schematic 四类图形全部落库后未被展示，课件实际渲染为纯文字屏。图形层是课件视觉形态（绢本主题）的核心组成部分，且提案 lesson-dimensions-narrative 为新维度配置的图形映射同样依赖本渲染器。

## What Changes

- 新增 `frontend/src/renderer/FigureView.vue`：按 figure.type 渲染四类图形（timeline-stagger 时间轴、event-flow 事件流（含起因因果链/结果后果展开变体，同一 steps 结构）、relation-map 关系图（中心 + 卫星 + 虚线弱关系）、map-schematic 示意地图（地点序 + 箭头指向））
- LessonRenderer 事实屏内嵌 FigureView；figure 数据缺失/畸形 → 退化为纯文字屏（永不阻塞渲染）
- 绢本主题接入：CSS 变量（--primary/--ink/--line 等），零新依赖（SVG + CSS 实现）；分享页 LessonRenderer 同组件自动继承
- **BREAKING**：无

## Capabilities

### New Capabilities
- `lesson-figures`：事实屏四类图形的渲染契约（数据结构 → 视觉映射、畸形数据退化、主题接入）

### Modified Capabilities
（无——图形数据生成流水线不变，纯渲染层新增）

## Impact

- **前端**：`frontend/src/renderer/FigureView.vue`（新）、`LessonRenderer.vue`（嵌入）、复用 design-system token
- **不受影响**：后端全部、后端图形生成契约、沙盘（独立渲染体系）
