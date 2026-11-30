# ops-insight

## ADDED Requirements

### Requirement: 规则引擎基于已埋数据确定性判定
系统 SHALL 内置规则引擎对运营信号做确定性判定，规则与阈值 SHALL 经 app_settings 可配置。MVP 规则集及其数据依赖 SHALL 为：弃坑节点集中度（decision_seq/abandon_node）、完局率预警（完局率统计）、分享失衡（分享/完局统计）——均使用已埋数据；需求呼声（反馈关键词计数）、评分预警（反馈评分）——依赖本变更新增的反馈收集；同题材加产（新内容效果 vs 基线）——依赖效果回流。依赖用户画像的规则 SHALL 明确标注待画像能力就绪后启用。

#### Scenario: 规则命中触发洞察
- **WHEN** 某课题单节点弃坑占比达到阈值（如 ≥40%）
- **THEN** 规则引擎命中"弃坑节点集中度"规则，触发该课题的 content_optimization 洞察生成

#### Scenario: 规则未命中则不产生洞察
- **WHEN** 洞察运行时所有规则均未命中
- **THEN** 系统 不调用 LLM、不产生洞察卡片，运行记录为"无命中"

### Requirement: LLM 仅在规则命中时论证洞察卡片
仅当规则引擎命中时，系统 SHALL 调用 LLM（JSON mode）把命中信号论证为结构化洞察卡片（kind=topic_suggestion 或 content_optimization；含 rule_key、title、rationale、evidence、payload），卡片 MUST 标注命中的规则标识并引用具体证据（反馈原文或统计数字）。校验不通过的卡片 SHALL 丢弃且不导致整次运行失败。每次 LLM 调用 SHALL 记入 llm_usage。

#### Scenario: 命中信号被论证为卡片
- **WHEN** "需求呼声"规则命中（某题材反馈关键词达标且零库存）
- **THEN** LLM 产出 topic_suggestion 卡片，卡片显示 rule_key=需求呼声，并引用具体反馈原文

#### Scenario: LLM 输出部分非法
- **WHEN** 洞察任务返回的卡片中某张缺少必填字段
- **THEN** 系统 仅丢弃该卡片，其余合法卡片正常落库，任务标记为完成

### Requirement: 定时建议流为主引擎
系统 SHALL 默认定时自动运行洞察任务（间隔由 app_settings 的 ops_insight_interval_hours 控制，默认 24，0 表示关闭），持续产出建议流；建议 SHALL 按时间线累积留存。手动触发 SHALL 作为补充（演示与验证用）。不引入常驻调度框架之外的依赖。

#### Scenario: 定时触发产出建议流
- **WHEN** ops_insight_interval_hours=24 且距上次运行超过 24 小时
- **THEN** 系统在后台自动执行一次洞察任务，新建议按时间线追加至运营中心建议流

#### Scenario: 手动立即运行
- **WHEN** 管理员点击"生成洞察"
- **THEN** 系统异步执行一次洞察任务，结果与定时运行一致

### Requirement: 洞察输入包含内容效果回流
规则引擎的判定输入 SHALL 包含已上架内容的玩局表现数据，使"上架后的效果"能够影响后续洞察建议，形成闭环。

#### Scenario: 效果数据参与判定
- **WHEN** 某课题上架后完局率显著高于库内均值
- **THEN** "同题材加产"规则可基于该效果数据命中，产出引用效果数字的 topic_suggestion 卡片

### Requirement: 优化洞察以目标课件内容为评估上下文
当洞察信号指向既有课题（如弃坑节点集中度、评分预警、分享失衡命中某课题）时，系统 SHALL 将该课题的内容摘要（产物类型、章节/节点结构、被命中节点的上下文文字）纳入 LLM 评估上下文，产出的洞察卡片 SHALL 针对该课件的具体内容提出改法，而非泛泛而谈。

#### Scenario: 弃坑洞察引用课件具体节点
- **WHEN** 课题 X 第 3 节点弃坑占比命中规则
- **THEN** 产出卡片包含课题 X 该节点前后的内容摘要与针对该节点的具体改写建议

### Requirement: 规则以数据形式存储
规则 SHALL 以数据形式存储于规则表（含条件、阈值、版本、来源、命中/采纳统计），而非硬编码；规则引擎 SHALL 从规则表读取并按受限 DSL 执行。DSL SHALL 只允许组合系统内置信号词汇表（完局率、分享率、弃坑节点占比、反馈关键词计数、评分均值、库存计数、效果基线对比等）与比较/阈值/与或/count 算子，SHALL NOT 支持任意代码或自定义新信号。

#### Scenario: 规则热存储执行
- **WHEN** 洞察任务运行
- **THEN** 规则引擎从规则表读取 active 规则执行判定，命中卡片携带规则的 rule_key 与 version

#### Scenario: DSL 边界受限
- **WHEN** 规则条件尝试使用词汇表之外的信号或算子
- **THEN** 系统 拒绝该规则的执行或保存

### Requirement: 定期规则复盘产出自成长提案
系统 SHALL 定期（间隔由 app_settings 的 ops_rule_review_interval_days 控制，默认 7，0=关闭）运行规则复盘任务：LLM 读取规则表现报表（各规则命中率、产出建议采纳率、采纳后内容效果、漏报案例），产出 rule_change_proposal 洞察卡片（调阈值/修条件/增废规则），卡片 SHALL 附历史回放对比数据（新旧规则集在历史窗口的命中差异）。样本量低于最小样本门槛时 SHALL 不产出提案。

#### Scenario: 复盘产出规则提案
- **WHEN** 复盘任务运行且某规则产出采纳率持续偏低、样本量达标
- **THEN** 产出一张 rule_change_proposal 卡片，含修订内容、依据数据与回放对比

#### Scenario: 样本量不足不进化
- **WHEN** 复盘时规则统计样本低于最小样本门槛
- **THEN** 不产出任何规则提案，记录"样本不足"结果

### Requirement: 规则变更人工审批与版本回滚
规则变更提案 SHALL 经管理员审批后才生效（批准后规则版本 +1 并切换 active）；驳回 SHALL 留档。系统 SHALL 支持将规则集回滚到任一历史版本。

#### Scenario: 批准提案生效
- **WHEN** 管理员批准某规则变更提案
- **THEN** 对应规则版本 +1 并生效，旧版本留存，后续洞察按新规则集判定

#### Scenario: 回滚规则
- **WHEN** 管理员对规则集执行回滚到历史版本
- **THEN** 规则引擎按回滚后的版本执行，回滚动作留档
