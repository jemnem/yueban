# Proposal: kg-based-material-generation

## Why

生成流水线的图形屏（relation-map 等）由 LLM 自由填参，已发生真实事故：示例中硬编码的「孙中山/黄兴」被模型照抄进「公车上书」课件（lessons 表 id `16b0145782d44e9289c67cb4cf3c733a`）。根因是「生成阶段做事实组装」，LLM 既当抽取者又当创作者。将材料先抽取为实体+关系三元组、再由代码确定性构建图形并支撑逐条事实核对，可结构性地消除这类污染，并把史实核对从整段对账升级为三元组级精确比对。

## What Changes

- **新增 KG 抽取阶段**：流水线在「事实抽取」后增加知识图谱抽取动作——从已确认素材中抽取实体（人物/机构/事件/时间/地点）与三元组（subject/relation/object），每条三元组强制携带 `source_idx` 溯源
- **三元组溯源回验**：复用现有 `source_audit` 思路，无出处或出处无效的三元组丢弃（fail closed）；三元组落在 `content_json.kg` 内，不新建数据库表
- **relation-map 确定性构建**：`plan_figures` 中 `relation-map` 类型不再调 LLM 填参，直接由三元组投影生成（中心人物按关系度数/来源指定），timeline/event-flow/map-schematic 保持现状
- **fact_check 升级**：史实核对从「整段 facts 对账」升级为「逐 claim 对三元组」，可检测张冠李戴（人物-事件错配）与年代错配
- **跨屏实体统一**：同一实体在时间线、关系图、文案中以抽取得到的规范名称呈现
- **范围外**：不做独立图数据库/Neo4j，不做跨课题全局图谱，不改动观点聚类与问题生成阶段

## Capabilities

### New Capabilities
- `knowledge-graph`: 知识图谱抽取与应用——三元组抽取 schema、溯源回验、relation-map 确定性投影、三元组级事实核对、规范实体名

### Modified Capabilities
- `lesson-pipeline`: 流水线从 8 阶段变为 9 阶段（事实抽取 → **KG 抽取** → 观点聚类…），KG 抽取失败的处理语义与既有阶段一致（fail closed，保留已完成阶段产物）
- `content-quality`: 五道检查中的史实核对（fact_check）要求从段落级对账改为三元组级比对，检查结论需能定位到具体三元组
- `lesson-content`: `content_json` 增加 `kg` 字段（entities + triples），作为前后端契约的一部分

## Impact

- **代码**：`backend/app/agents/roles.py`（新增 `extract_kg`，改造 `plan_figures`）、`backend/app/pipeline/checks.py`（`fact_check`）、`backend/app/pipeline/runner.py`（阶段编排插入）
- **数据**：`content_json` schema 扩展 `kg` 字段（向后兼容：旧 lesson 无 `kg` 字段时前端忽略）；无表结构变更
- **成本**：每课题多 1 次 LLM 调用（KG 抽取），生成延迟略增
- **关联变更**：修改 `build-mvp-preclass-generator` 已定义的 lesson-pipeline / content-quality / lesson-content 能力需求；`add-ui-design-system` 不受影响（图形组件消费的 relation-map data 结构不变）
