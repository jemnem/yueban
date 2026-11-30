# Design: kg-based-material-generation

## Context

- 流水线现为 10 个编号阶段（`runner.py`：0 课题锚点 → 1 素材采集 → 2 素材审核 → 3 事实抽取 → 4 史实核对 → 5 观点聚类 → 6 问题生成 → 7 图形规划 → 8 适宜性审核 → 9 结构校验落库）。前端 `App.vue` 有对应的 `STAGE_NAMES` 数组做进度展示。
- `plan_figures`（`roles.py`）按维度让 LLM 自由填图形参数，`FIG_SCHEMAS` 的示例含真实人物（孙中山/黄兴），已发生照抄事故。
- `fact_check`（`roles.py`）是 LLM 整段对账，返回坏片段列表，`runner.py` 据此剔除；`regenerate_section`（`api/lessons.py`）同步重跑单屏的抽取+核对+图形。
- lesson JSON 由 `design-system/pipeline/lesson_schema.py` 的 pydantic 模型校验，`Lesson` 目前无 `kg` 字段。
- 事实已强制 `source_idx` 溯源 + `filter_by_era`/权威过滤两道确定性守卫（代码而非提示词），本设计沿用同一哲学。

## Goals / Non-Goals

**Goals:**
- 材料先抽取为带溯源的三元组（实体+关系），图形与核对消费结构化数据而非 LLM 二次创作
- relation-map 由代码确定性投影生成，结构性消除示例照抄
- 史实核对可定位到三元组级（抓张冠李戴、年代错配）
- 单屏重生成的「人物」屏同样走确定性投影

**Non-Goals:**
- 不引入图数据库/Neo4j，不做跨课题全局图谱
- 不改观点聚类、问题生成阶段
- 不改 relation-map 渲染组件的数据结构（前端零改动）
- timeline / map-schematic / event-flow 三类图形维持 LLM 填参现状

## Decisions

### D1：KG 抽取作为独立阶段插入（阶段重编号）
在事实抽取（3）与史实核对（4）之间插入「KG 抽取」为新阶段，后续阶段号 +1（4→5 … 9→10），共 11 个编号阶段。`GenerationTask` 记录按次生成新建，重编号无迁移负担；前端 `STAGE_NAMES` 同步插入一项。

*备选*：塞进事实抽取阶段一次调用完成——被否：两个动作失败语义不同（KG 抽取失败可降级，事实抽取失败必须 fail closed），合并会让重试粒度和 SSE 进度失真。

### D2：KG 数据结构与存放位置
```json
"kg": {
  "entities": [{"name": "康有为", "type": "person"}],
  "triples": [{"s": "康有为", "p": "领导", "o": "公车上书", "source_idx": [0, 3]}]
}
```
存放在 `content_json["kg"]`，`lesson_schema.Lesson` 增加 `kg: dict = {}` 可选字段。不新建表——POC 阶段 KG 只服务单课题生成，无跨课题查询需求。

*备选*：独立 `lesson_kg` 表——被否：无查询场景，落库只增复杂度；V1 若做全局图谱再迁移。

### D3：三元组溯源回验是代码守卫，不是提示词
抽取提示词要求每条三元组带 `source_idx`，但**校验在代码里做**（与 `filter_by_era` 同哲学）：`source_idx` 为空或越界的三元组直接丢弃；全部来源 `authority_level < 3` 的三元组丢弃。有效三元组数低于阈值（5 条）时记录 `kg.degraded = true`，不阻断流水线。

### D4：relation-map 确定性投影
新增纯函数 `project_relation_map(kg) -> figure.data`（放 `checks.py`，可单测）：
- 取「人物」实体为候选中心，按三元组度数取最高（并列取 `source_idx` 权威更高者，再并列取先出现者）
- 周边节点 = 与中心相连的实体，`relation` 取三元组谓词，`dashed` 恒为 `false`
- 中心度数 < 2 或有效人物三元组为空 → **降级**：回退到现有 LLM 填参路径（保留加固后的提示词约束），保证任何课题都能出图

`plan_figures` 中「人物」维度改调此函数，其余三类图形不变。

### D5：fact_check 签名扩展，返回结构不变
`fact_check(course, dims, kg=None)`：提示词注入三元组表用于交叉比对（重点检查人物-事件错配、年代错配），返回仍是 `[{fragment, reason}]`，`runner.py` 与 `regenerate_section` 的剔除逻辑零改动。`kg` 为空或降级时行为与现状一致——核对增强是增益而非依赖。

### D6：单屏重生成复用存量 KG
`regenerate_section` 的「人物」屏图形不再走 `plan_figures`，直接从 `content_json["kg"]` 投影（源素材未变，KG 无需重抽）；其余维度维持现状。KG 抽取只在整单流水线里发生一次。

### D7：跨屏实体统一用最小方案
KG 抽取的提示词要求实体名取材料中的规范全名（如「康有为」而非「南海先生」），投影图形天然统一。**不做**事实文案的实体名替换——文案改写有语病风险，收益存疑，留待实测后决定。

## Risks / Trade-offs

- [口语化知乎帖抽取召回率低，KG 过薄] → 阈值检测 + 降级回退 LLM 填参（D4），最坏情况回到现状
- [KG 抽取本身是 LLM，可能幻觉出材料里没有的关系] → source_idx 强制 + 代码回验 + 权威过滤（D3）；fact_check 交叉比对形成第二道闸
- [三元组谓词质量参差（"领导"/" involved in"混用）] → 提示词限定谓词用中文短语；图形 relation 标签允许原文照显，不做谓词归一（成本 > 收益）
- [每课题多 1 次 LLM 调用，延迟增加] → 抽取仅一次且带重试 1 次，量级可控
- [旧 lesson 无 kg 字段] → 字段可选，前端与渲染器不读 kg，向后兼容

## Migration Plan

1. 后端：roles.py（extract_kg / project_relation_map / fact_check 扩展）→ checks.py（三元组回验、投影）→ runner.py（阶段插入重编号）→ lesson_schema（kg 字段）→ lessons.py（regenerate 改造）
2. 前端：`STAGE_NAMES` 插入一项（其余零改动）
3. 无数据迁移；存量 lesson 保持可用。回滚 = 还原代码即可，无状态残留

## Open Questions

- 三元组有效数阈值 5 条是否合适，需跑 2-3 个真实课题（含「公车上书」「辛亥革命」）实测后调整
- 人物屏降级回退时是否需要在 review_marks 里标注「图形由 LLM 生成未过 KG 校验」——倾向标注，待实现时确认成本
