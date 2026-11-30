# Spec: theme-library

## ADDED Requirements

### Requirement: 主题包结构与准入
主题库 SHALL 由手工策展的主题包组成，每个主题包包含：唯一 id、5 个 token 值（`--bg`、`--primary`、`--secondary`、`--ornament`、`--ink`）与纹样 SVG 母题。主题包入库前 MUST 通过人工核对：用真实课堂数据渲染观感确认，且正文文字与底色对比度 ≥ 4.5:1。

#### Scenario: 主题包入库校验
- **WHEN** 一个新主题包提交入库
- **THEN** 校验包含完整 5 个 token 与至少 1 个纹样母题，且对比度检测 ≥ 4.5:1，否则拒绝入库

#### Scenario: 1 号主题来自样板
- **WHEN** 主题库初始化
- **THEN** 包含"晚清近代"1 号主题，其 token 从辛亥革命样板课件提取

### Requirement: LLM 只从主题库选择
生成流水线 SHALL 包含主题选择动作：输入课题与课标要点，输出主题库中存在的 `theme.id`。LLM MUST NOT 生成颜色值、字体或样式；输出的 id MUST 属于主题库，否则降级为默认主题。

#### Scenario: 正常选择
- **WHEN** 流水线 Stage 5 执行主题选择
- **THEN** 输出为库内存在的 theme.id，lesson JSON 记录该 id

#### Scenario: 无效输出降级
- **WHEN** 主题选择输出为库外 id 或解析失败
- **THEN** 使用默认主题，流水线不中断

### Requirement: lesson JSON 记录主题引用
lesson JSON MUST 包含 `theme` 字段记录所选主题 id，缺省值为 `default`。渲染器 SHALL 仅消费主题包的 token 值渲染，不感知课题名称。

#### Scenario: 渲染器消费 token
- **WHEN** 课件渲染一份含 theme 字段的 lesson JSON
- **THEN** 渲染器按主题包 token 值设置底色/主色/辅色/墨色/纹样，组件结构不变

#### Scenario: 旧数据兼容
- **WHEN** 渲染不含 theme 字段的 lesson JSON
- **THEN** 按缺省主题 `default` 渲染，不报错
