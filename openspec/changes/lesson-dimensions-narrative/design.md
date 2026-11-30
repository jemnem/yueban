# 设计：课前导读补齐叙事维度

## Context

DIM_ORDER = [时间, 地点, 人物, 事件] 贯穿 fact_extract / fact_check / build_lesson / LessonRenderer。事件维度承载"发生了什么"，但叙事因果链（为什么发生→怎么推进→结果如何）缺失。新增维度必须全链路兼容，且不能破坏既有四维课件的渲染（旧数据 content_json 已落库）。

## Goals / Non-Goals

- Goals：新三维度与既有维度同权（抽取/核对/溯源/图形/渲染）；旧课件不受影响
- Non-Goals：不改沙盘/探究（按维度名取材，天然兼容）；不做维度可配置化（YAGNI）

## Decisions

### D1：维度次序与成屏结构
DIM_ORDER = [时间, 地点, 人物, 事件, 起因, 经过, 结果]；成屏顺序：事件 → 起因 → 经过 → 结果（叙事顺序渲染），基础三屏（时间/地点/人物）在前。维度全命中为 7 屏、命中 6 为常态下限。

### D2：阈值与 fail-closed
Stage 5/10 的维度下限：`len(dims) >= 6` 且 起因/经过/结果 至少命中 2（纯叙事完整性约束）。不足 → 沿用现有 fail 信息格式（"维度不足（缺 X）"）。理由：叙事三缺一只剩下断链，读不成故事；基础四维保留硬下限。

### D3：抽取差异化（prompt 模板按维度分节要求）
fact_extract 模板按维度组分节：基础四维维持现有要求；新增要求——
- 起因：结构性背景（制度/经济/矛盾积累）与直接导火索各 1 条
- 经过：按阶段推进的关键转折 1-2 条（含标志性事件/日期）
- 结果：直接后果与深远影响各 1 条（含具体数字优先）
溯源与"不编造"约束全文一致（source_idx 必填、禁止评价性表述）。

### D4：图形映射
DIM_FIGURE 扩展：起因 → `event-flow`（因果链 schema：cause→trigger）、经过 → `timeline-stagger`（阶段推进复用现有 schema）、结果 → `event-flow`（后果展开 schema：直接→深远）。FIG_SCHEMAS 为 event-flow 增加按维度变体文案（同一 type，schema 文案按维度注入，避免新增渲染器类型）。

### D5：渲染兼容
LessonRenderer 按 section 顺序渲染，新维度屏无新组件（复用 figure 机制）。旧 content_json（4 屏）渲染路径不变——渲染器按 sections 数组驱动，无维度数耦合。

## Risks / Trade-offs

- 7 维抽取 prompt 变长，单次调用 token 上升、遗漏概率增大 → 沿用自愈补抽（缺失维度补抽 2 次机制已存在，覆盖 missing 判定同步扩到 7 维）
- 事实核对负担加重 → fact_check prompt 不变（逐条核对机制维度无关）， KG 交叉核对不变
- 生成时长 +1-2 屏 LLM 调用（figure_plan 按维度） → 可接受，进度弹窗已有预期管理

## Migration Plan

后端维度扩展与阈值先行 → 前端渲染确认（新旧课件各一）→ 无数据迁移（旧 content_json 原样渲染）。

## Open Questions

（无——实现按上述决策执行，实测反馈再调阈值）
