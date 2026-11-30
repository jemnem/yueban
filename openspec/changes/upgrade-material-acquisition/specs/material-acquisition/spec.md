# 需求：清单驱动的素材采集

## ADDED Requirements

### Requirement: 需求清单契约
系统 MUST 维护静态需求清单（代码内常量），每项含：id、描述、隶属产物、判定要点、缺失时定向检索 query 模板。首版 MUST 覆盖 9 项：dims_basic、causation、decision_points、factions、stances、minor_figures、timeline_nodes、concrete_details、controversy。

#### Scenario: 清单可用于采集与裁决
- WHEN 采集编排启动或覆盖度检查执行
- THEN 清单项作为直答研读 prompt 的作答要求与覆盖度裁决的判定依据被使用

### Requirement: 直答研读（模式可选）
系统 MUST 在采集环节调用知乎直答 1 次（模型由老师选择：`zhida-fast-1p5` 默认 / `zhida-thinking-1p5` 可选），按需求清单逐项产出研读综述（以【】分节）与参考文章列表（标题 + 链接）。研读失败或超时 MUST 降级为纯检索路径并明确提示老师，不阻塞采集。

#### Scenario: 深度模式研读完成
- WHEN 老师选择深度模式并启动采集
- THEN 直答 thinking 模型被调用，研读综述与引用列表被解析并进入引用反查

#### Scenario: 直答失败降级
- WHEN 直答调用抛异常或超时
- THEN 采集继续（仅检索路径），界面提示「直答研读失败，已降级为关键词检索」

### Requirement: 引用反查与候选池合并
系统 MUST 对直答引用执行反查：以标题关键词调用检索 API，结果与引用按 URL 归一化匹配（剥离 utm 参数；zhuanlan/answer 按 id 全等）。命中 → 并入候选池（origin=zhida_verified，带全套元数据）；未命中 → 不进候选池，仅在研读报告中标记「直答引用 · 未验证」。候选池 MUST 与关键词检索结果去重合并。

#### Scenario: 引用命中并入候选池
- WHEN 直答引用的 URL 与检索结果归一化后匹配
- THEN 该文章以带元数据候选进入候选池且不与检索结果重复

#### Scenario: 未验证引用不进池
- WHEN 直答引用无法通过反查确认存在
- THEN 该引用不出现在勾选候选中，仅在研读报告中带「未验证」标记展示

### Requirement: 覆盖度检查与定向补采
系统 MUST 在候选池就绪后运行覆盖度检查（判别 Agent）：对照需求清单逐项裁决 satisfied/missing，satisfied 项必须引用真实素材 idx（越界 idx 被代码守卫剔除，非法 verdict 按 missing 处理）。missing 项 MUST 触发定向检索补采（每项 1 次检索额度）并复查，最多 2 轮。

#### Scenario: 清单项缺失触发补采
- WHEN 覆盖度检查判定 minor_figures 缺失
- THEN 以该项 missing_query 执行定向检索，新素材并入候选池并复查

#### Scenario: 补采轮次封顶
- WHEN 补采已进行 2 轮仍有清单项缺失
- THEN 停止补采，采集报告如实列出缺失项与建议补法

### Requirement: 缺失兜底与老师决策
补采后仍缺失时，系统 MUST 在覆盖度报告中列出：缺失项、建议老师补充的方向；老师 MUST 能通过自定义素材贴入兜底，或对非基础项选择「带缺口继续」。dims_basic 缺失时 MUST 建议阻止进入生成（白名单机制）。

#### Scenario: 老师贴入素材补齐缺口
- WHEN 老师按建议添加自定义素材并重新检查
- THEN 对应清单项在下一轮覆盖度检查中可转为 satisfied

#### Scenario: 基础项缺失被劝阻
- WHEN dims_basic 经 2 轮补采仍缺失且老师未补齐
- THEN 采集报告明确建议不要进入生成

### Requirement: 需求项关联审阅与剔除
覆盖度报告中每个需求项 MUST 可展开查看**关联素材**（coverage evidence 固化为 Source 行 id，非快照序号），每条关联素材 MUST 提供：标题/作者/赞数/权威等级、复制链接、**剔除**操作（Source.excluded 标记，可随重新核查恢复语义为"仅剔除不删行"）。剔除后老师 MUST 能触发**重新核查**（POST acquire/recheck：对未剔除素材重跑覆盖度检查，1 次 LLM 调用，更新报告）。生成 MUST 默认使用全部未剔除素材（source_ids 可选；缺省=全部未剔除，≥1 守卫保留）；被剔除素材 MUST NOT 进入流水线。

#### Scenario: 按需求项审阅并剔除
- WHEN 老师展开「关键小人物」项并剔除其中一条泛历史长文
- THEN 该素材被标记 excluded，重新核查后该项裁决与关联列表更新

#### Scenario: 剔除导致缺口
- WHEN 重新核查后某项由 satisfied 变 missing
- THEN 报告提示该项缺失与建议补法，老师可贴自定义素材或带缺口继续（白名单规则同前）

#### Scenario: 直接生成
- WHEN 老师点击直接生成且未手动勾选
- THEN 流水线使用全部未剔除素材（≥1 守卫），剔除素材不参与

### Requirement: 采集进度与报告呈现
采集环节 MUST 以弹窗展示阶段进度（研读 → 反查合并 → 覆盖度检查 → 补采），完成后展示覆盖度报告（清单逐项勾/叉、缺失建议、研读综述可展开、引用验证状态徽标）。老师 MUST 能在候选勾选时区分来源（检索 / 直答验证）。

#### Scenario: 采集完成进入勾选
- WHEN 采集编排完成
- THEN 弹窗关闭，覆盖度报告与候选池勾选界面呈现，来源徽标可见
