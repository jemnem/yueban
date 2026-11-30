# Spec: rendering

## ADDED Requirements

### Requirement: 六屏结构渲染
LessonRenderer SHALL 按 lesson JSON 渲染 6 屏（封面/01 时间/02 地点/03 人物/04 事件/05 三问），每屏 100vh，支持翻转卡片与顺序翻页。渲染器 MUST 只消费 design tokens 与 lesson JSON，不感知课题名称。

#### Scenario: 完整渲染
- **WHEN** 渲染一份 ready 的 lesson JSON
- **THEN** 6 屏依次可翻页查看，封面含四要素速览条，05 屏为黑底大字三问

### Requirement: SVG 图形组件库
图形 SHALL 由参数化 SVG 组件渲染：timeline-stagger（双排交错时间轴）、map-schematic（示意方位块 + 编号箭头）、relation-map（中心 + 四角实线/虚线）、event-flow（纵向事件流），共 4+1 种（含方位块）。组件 MUST 使用 2px 线条、无渐变、无第三方图表库。渲染异常时该屏 SHALL 降级为纯文字版。

#### Scenario: 时间屏图形
- **WHEN** 时间屏 figure.type 为 timeline-stagger
- **THEN** 由对应 SVG 组件按 figure.data 渲染双排交错时间轴

#### Scenario: 图形异常降级
- **WHEN** 某屏 SVG 渲染抛出异常
- **THEN** 该屏降级为纯文字版，其余屏不受影响

### Requirement: 主题 token 消费
渲染器 MUST 通过主题层 token（--bg/--primary/--secondary/--ornament/--ink）取色与纹样；theme 缺省或 id 无效时 SHALL 回退 default 主题。公共层 token（字体/字号/间距/结构）MUST NOT 随主题变化。

#### Scenario: 应用主题
- **WHEN** lesson JSON 的 theme.id 指向有效主题包
- **THEN** 渲染结果使用该主题的底色/主色/辅色/墨色/纹样，版式结构不变

#### Scenario: 无效主题回退
- **WHEN** theme.id 不存在于主题库
- **THEN** 按 default 主题渲染，不报错

### Requirement: 分享静态页与放映模式独立运行
分享页 SHALL 为纯静态包（lesson JSON + 渲染器 + 主题包），脱离后端可运行（课堂离线投屏）。放映模式为同一渲染器的全屏入口。

#### Scenario: 离线放映
- **WHEN** 断网环境下打开分享页
- **THEN** 课件完整可浏览、可翻页、可进入放映模式
