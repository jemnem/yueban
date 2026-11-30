# Spec: content-quality

## ADDED Requirements

### Requirement: 教材锚点匹配
流水线第一阶段 SHALL 将课题匹配到部编版教材课目（本地 curriculum.json 候选内选择），输出该课课标要点作为事实基准。匹配失败 MUST 中止流水线并提示人工核对课题名。

#### Scenario: 匹配成功
- **WHEN** 输入课题「辛亥革命」
- **THEN** Stage 0 输出对应课目与课标要点，供事实抽取与史实核对使用

#### Scenario: 匹配失败
- **WHEN** 课题在 curriculum.json 候选中无法唯一匹配
- **THEN** 流水线中止于 Stage 0，提示人工确认课题名

### Requirement: 双轨事实标注
事实抽取输出的每条事实 MUST 携带 `track`（`textbook` 或 `zhihu_ext`）与 `sources`。`textbook` 事实与课标要点冲突时 MUST 以教材为准处理（修正或丢弃）；`zhihu_ext` 事实 MUST 有 AuthorityLevel ≥ 3 的来源支撑，否则丢弃。

#### Scenario: 教材冲突事实
- **WHEN** 抽取的事实与课标要点冲突
- **THEN** 该事实被修正为教材口径或丢弃，不进入 lesson JSON

#### Scenario: 低权威扩展事实
- **WHEN** 一条 zhihu_ext 事实仅有 AuthorityLevel ≤ 2 的来源
- **THEN** 该事实被丢弃

### Requirement: 审核闸门 fail closed
史实核对与适宜性审核两个审核 Agent MUST 在内容审核阶段执行；任一拒绝或自身执行失败 SHALL 使整单拒绝发布（lessons.status = failed），不得降级放行。拒绝原因 MUST 记录到 generation_tasks.error。

#### Scenario: 审核拒绝
- **WHEN** 适宜性审核判定内容不适于未成年人
- **THEN** 整单标记 failed，error 含拒绝原因，不进入图形生成与发布

#### Scenario: 审核 Agent 自身故障
- **WHEN** 史实核对 Agent 调用 LLM 失败且重试耗尽
- **THEN** 整单标记 failed（fail closed），不降级为"跳过审核"

### Requirement: 五道检查顺序与规则
史实核对 SHALL 在事实抽取之后、观点聚类与问题生成**之前**执行（坏事实不得进入创作环节）；适宜性审核 SHALL 在问题生成之后对全量产物执行。结构校验阶段 SHALL 依次执行：权威与溯源（每事实挂 ≥1 来源、zhihu_ext 来源 AuthorityLevel ≥ 3）→ 结构检查（4 屏 + 3 问、每屏事实 ≤60 字、图注 ≤30 字）→ 语言检查（事实屏禁用 因此/所以/这说明/可见/我们应该；三问为「你以为→事实→追问」三段式、含问号、覆盖人物叙事/制度悖论/历史规律三型）。溯源失败 SHALL 丢弃对应事实；结构失败 MUST 拒绝；语言失败 SHALL 标注位置允许手动修改。

#### Scenario: 溯源缺失
- **WHEN** 某事实的 sources 为空
- **THEN** 该事实被丢弃后进入后续检查

#### Scenario: 结构违规
- **WHEN** 生成结果只有 2 个问题
- **THEN** 结构检查拒绝，lessons.status = failed，提示重新生成

#### Scenario: 语言违规
- **WHEN** 时间屏事实文字包含「因此」
- **THEN** 该位置被标注，lesson 仍可发布，老师可手动修改
