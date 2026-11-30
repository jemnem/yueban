# 提案：课前导读补齐叙事维度（起因 / 经过 / 结果）

## Why

产品形态收敛为「一个历史主题 = 一个作品包（四件套）」，其中课前导读承担"确保学生对事件有基础认知"的职责，需要覆盖**起因、经过、结果**的完整叙事线。当前事实抽取只有 时间/地点/人物/事件 四维（DIM_ORDER），事件维度事实粒度碎片化，不构成叙事；「背景-过程-结局」的因果链条缺失，也导致后续产物（剧本杀幕次结构）缺少叙事骨架。

## What Changes

- 事实抽取维度扩展：DIM_ORDER 从 4 维扩为 7 维——新增 **起因 / 经过 / 结果**（叙事线维度）
- 抽取 prompt（fact_extract 模板）按维度差异化要求：起因=结构性背景与导火索；经过=关键转折与阶段推进；结果=直接后果与深远影响，各 1-2 条、每条 ≤90 字、同样强制 source_idx 溯源
- 图形映射：新维度指定可视化类型（起因→event-flow 前置因果链、经过→timeline-stagger 阶段推进、结果→event-flow 后果展开；沿用现有 FIG_SCHEMAS 机制，schema 文案按维度补充）
- 覆盖度需求清单（upgrade-material-acquisition 的 causation 项）以此实现为前提
- **BREAKING**：维度数从 4 → 7，Stage 5「维度不足」阈值从 `<4` 提升为 `<6`（叙事三维度至少命中其二 + 基础四维），成屏结构校验同步

## Capabilities

### New Capabilities
（无）

### Modified Capabilities
- `lesson-pipeline`（既有课件生成能力）：事实维度集、维度阈值、图形映射的扩展；渲染器兼容新维度屏（新增屏型沿用现有 section 渲染机制）

## Impact

- **后端**：`backend/app/agents/roles.py`（DIM_ORDER、DIM_FIGURE、FIG_SCHEMAS、fact_extract prompt 模板）、`backend/app/pipeline/runner.py`（维度阈值）、`backend/app/pipeline/checks.py`（build_lesson 兼容新维度）
- **前端**：`frontend/src/renderer/LessonRenderer.vue`（新维度屏渲染，事件屏机制复用）、`frontend/src/pages/Create.vue`（进度阶段文案如提及四维需同步）
- **测试**：test_runner_pipeline 夹具 dims 数量、test_kg 投影用例不受影响（人物维度不变）
- **不受影响**：沙盘/探究 runner（按维度名取材，新维度为增量）、分享机制、主题系统
