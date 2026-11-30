# 需求：剧本杀内容与人工审核（分支契约扩展）

## MODIFIED Requirements

### Requirement: 分支演变与按角色结局校准
每个「角色×幕×选择」组合 MUST 有演变后果；结局 MUST 按角色分组（每角色 3-4 个），每角色 MUST 恰好 1 个 real 结局（该角色史料记载的真实命运），校准器 MUST 确保该角色的正史选择序列命中其 real 结局。分支演变文本 MUST 不得篡改共享时间线的大势走向。

**分支跳转契约（向后兼容）**：`acts[]` MUST 携带稳定节点 `id`（`{character_id}-a{no}` 格式；存量数据缺省按此规则推导）；`choices[]` MUST 支持 `goto` 字段：值为目标幕 `id`、`"ending:{结局id}"`（提前终局）或缺省（= 沿用同角色线内顺序下一幕；角色最后一幕缺省 = 进入结局结算）。`goto` 指向具体结局时结算 MUST 直接采用该结局（老师显式编排优先于 fate 阈值规则）；无 goto 结局路径时沿用 evalRule 结算。生成初稿 MUST 保持线性链，仅对退出型选项（称病推辞/拒做/逃离等）允许输出提前终局边；全量分支结构由画布编排（见 script-branch-canvas）。

#### Scenario: 正史路径命中角色真实结局
- WHEN 学生扮演某角色并全部选择史料记载的真实选项
- THEN 推演结果落入该角色的 real 结局

#### Scenario: 推演分支不越界
- WHEN 学生选择推演选项
- THEN 演变后果为该人物个人命运分支，大势背景仍与共享时间线一致

#### Scenario: 缺省 goto 保持线性行为
- WHEN 剧本所有 choices 均无 goto 字段（存量剧本）
- THEN 播放行为与扩展前完全一致（顺序推进 + fate 结算）

#### Scenario: 提前终局生效
- WHEN 学生选择带 `goto: "ending:eX"` 的选项
- THEN 该幕结算后直接进入结局 eX，不再推进后续幕

#### Scenario: goto 结局优先于 fate 规则
- WHEN 某路径经 goto 到达指定结局
- THEN 结算采用该指定结局，即使 fate 分值满足其他结局的规则条件

## ADDED Requirements

### Requirement: 分支结构校验
`script_checks.py` MUST 在落库/画布保存时执行分支结构校验（fail-closed）：① 每个选择恰有一条出边（显式 goto 或缺省顺序后继）；② 无死路——从任一角色首幕出发，所有可达路径均能抵达某结局；③ goto 目标必须存在（幕 id 或该剧本结局 id）；④ 正史路径校准在分支结构下保持成立。孤儿幕（无任何入边可达）MUST 产出警告（不阻断保存）。

#### Scenario: 死路被拦截
- WHEN 画布保存的剧本中某幕的所有选择均指向不存在的目标
- THEN 保存被拒绝并返回 issues 列表，指明违规节点

#### Scenario: 孤儿幕仅警告
- WHEN 某分支幕暂无任何选择指向它
- THEN 保存允许通过，但返回孤儿幕警告供老师在画布上确认

#### Scenario: goto 目标不存在
- WHEN 某选项 goto 指向已被删除的幕 id
- THEN 保存被拒绝并提示悬空指针
