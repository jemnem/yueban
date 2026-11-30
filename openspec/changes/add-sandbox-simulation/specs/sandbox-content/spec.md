## ADDED Requirements

### Requirement: 沙盘数据契约
系统 MUST 将沙盘数据存为 lesson 的附属产物（sandbox_json），结构包含 meta、palette、terrain、timeLabels、bars、realEnd、nodes、endings、review、theme、review_marks 字段。节点坐标可缺省，由渲染代码按 stage 自动布局。

#### Scenario: 生成完成落库
- WHEN 沙盘流水线通过全部守卫与审核
- THEN lesson.sandbox_status 置为 ready 且 sandbox_json 包含上述全部字段

#### Scenario: 推演与史实隔离
- WHEN 沙盘数据渲染或被访问
- THEN 沙盘内容与课前导读 content_json 完全分离，页面永久展示「推演 · 非史实」标识

### Requirement: 决策点抽取与溯源守卫
沙盘生成 MUST 从该课件已审核素材中抽取 3-4 个决策关口，每个关口含 2-4 个「当时真实考虑过」的选项，每个选项 MUST 标注至少一个 source_idx。

#### Scenario: 无据选项被剔除
- WHEN Agent 返回的选项缺少合法 source_idx（空/越界）
- THEN 该选项被代码直接剔除，不进入产物

#### Scenario: 关口不足 fail closed
- WHEN 剔除后某关口剩余选项不足 2 个，或关口数不足 3 个
- THEN 沙盘生成标记失败并提示更换素材，不产出半成品

### Requirement: 正史路径校验
系统 MUST 在落库前以纯代码按各关口正史选项（hist=true）走一遍 deltas 并执行结局判定，判定结果 MUST 命中标记为「★ 真实历史」的结局。

#### Scenario: 正史路径偏离真实历史
- WHEN 正史路径的数值判定未命中「★ 真实历史」结局
- THEN 请求 Agent 修正 deltas/endings 重问一次；再失败则 fail closed

#### Scenario: 结局规则全覆盖
- WHEN 学生以任意路径到达终局
- THEN 结局判定按序首条命中，兜底结局 rule 恒真，任何数值组合都有结局

### Requirement: 适宜性审核
沙盘全部文本（选项、情势、结局、复盘问题）MUST 通过现有适宜性审核闸门（fail closed）后方可落库。

#### Scenario: 拦截硬伤
- WHEN 审核判定美化侵略、违背公序良俗或与教材结论相悖
- THEN 沙盘生成失败，保留已完成阶段产物

### Requirement: 分支预生成
沙盘 MUST 预生成每个选项的下一阶段情势与结局判定规则；学生操作时不调用 LLM。

#### Scenario: 学生选择零等待
- WHEN 学生在关口做出选择
- THEN 情势更新、态势变化与路径绘制全部由本地数据即时完成
