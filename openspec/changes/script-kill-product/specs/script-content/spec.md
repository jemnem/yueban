# 需求：剧本杀内容与人工审核

## ADDED Requirements

### Requirement: 小人物挖掘（史料有据校验）
系统 MUST 从共享事实库、KG 实体与素材摘要中挖掘关键小人物候选，并经判别 Agent 校验「史料有据、非架空」：每个入选角色 MUST 含 身份/处境/史料记载的实际选择与结局/source_idx。有据角色不足 3 人 MUST fail-closed（提示素材缺口）。

#### Scenario: 候选无据被剔除
- WHEN 挖掘候选无法给出 source_idx 或被判别为架空人物
- THEN 该候选被剔除，不进入角色卡

#### Scenario: 有据角色不足
- WHEN 校验后入选角色 < 3
- THEN 流水线失败，错误信息提示素材缺口与建议

### Requirement: 角色卡与专属剧情线
系统 MUST 生成 ≥4 张角色卡（身份/处境/信息差/史料真实选择/source_idx）。**剧情线按角色组织**：acts 每条带 character_id，每个角色一条专属剧情线（≥3 幕），幕景从该角色的处境与信息差出发；不同角色的剧情线（场景/选项/困境）MUST 明显不同（守卫做差异化校验）。幕次 MUST 锚定共享时间线（从课件 时间/经过 维度事实投影，MUST NOT 重新生成）。每幕选择点 MUST 含 ≥1 个史料记载选项（plausible=false）；合理推演选项 MUST 标注 plausible=true。角色挖掘 MUST 剔除主角级大人物（钦差/统帅/皇帝等最高层级主导者）。

#### Scenario: 各角色剧情线互不相同
- WHEN 剧本生成完成
- THEN 每个角色拥有专属剧情线，任两角色的幕景与选择集合不得完全一致

#### Scenario: 主角级人物被挖掘层剔除
- WHEN 小人物挖掘返回钦差大臣等最高层级主导者
- THEN 判别标记非小人物并剔除

#### Scenario: 幕次锚定共享时间线
- WHEN 幕次结构生成
- THEN 每幕 anchor_year 与共享时间线节点一致，无与课件事实矛盾的时序

#### Scenario: 推演选项打标
- WHEN 选择点包含史料未记载的推演选项
- THEN 该选项 plausible=true 且 UI 呈现「推演」标

### Requirement: 分支演变与按角色结局校准
每个「角色×幕×选择」组合 MUST 有演变后果；结局 MUST 按角色分组（每角色 3-4 个），每角色 MUST 恰好 1 个 real 结局（该角色史料记载的真实命运），校准器 MUST 确保该角色的正史选择序列命中其 real 结局。分支演变文本 MUST 不得篡改共享时间线的大势走向。

#### Scenario: 正史路径命中角色真实结局
- WHEN 学生扮演某角色并全部选择史料记载的真实选项
- THEN 推演结果落入该角色的 real 结局

#### Scenario: 推演分支不越界
- WHEN 学生选择推演选项
- THEN 演变后果为该人物个人命运分支，大势背景仍与共享时间线一致

### Requirement: 强化适宜性闸门
剧本落库前 MUST 通过剧本杀专用适宜性审核（fail-closed + 带反馈重问 1 次）：台词与情节不得美化叛乱/屠杀、不得侮辱历史人物、不得渲染超出教学尺度的暴力细节、推演分支不得改写正史结局走向。

#### Scenario: 红线内容被拦
- WHEN 角色台词美化屠杀行为
- THEN 审核拒绝并带反馈重问；再拒则流水线失败

### Requirement: 人工审核流
生成完成 MUST 进入 `pending_review`，对学生不可见。老师 MUST 能在审核界面逐幕审阅（内容/台词/分支合理性/引用抽查——复制链接浏览器核验）并执行：放行（approve → ready）或打回（reject → 以审核意见为反馈重新生成 1 次；再次打回 → failed，仅可手动重试）。

#### Scenario: 老师放行
- WHEN 老师审核通过
- THEN script_status 置 ready，学生端出现剧本杀入口

#### Scenario: 老师打回重生成
- WHEN 老师附审核意见打回
- THEN 流水线以意见为 feedback 重跑角色卡与幕次（1 次），产物重新进入 pending_review

#### Scenario: 未审核不可见
- WHEN script_status 为 pending_review
- THEN 学生端（演练页/课件库/预览）不出现剧本杀入口
