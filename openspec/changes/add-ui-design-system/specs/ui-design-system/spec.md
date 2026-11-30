# Spec: ui-design-system

## ADDED Requirements

### Requirement: 公共层设计 token 全局唯一
系统 SHALL 定义一组全局 CSS 变量（design tokens）作为公共层，包含内容字体（宋体系）、UI 字体（苹方/system-ui）、字号阶梯、栅格与间距。公共层 token MUST NOT 被任何主题覆盖。任何界面（工具界面或课件渲染）MUST 通过引用 token 取值，不得硬编码这些值。

#### Scenario: 界面取用字体
- **WHEN** 工具界面或课件组件渲染文字
- **THEN** 字体、字号均来自公共层 CSS 变量，组件内无硬编码 font-family

#### Scenario: 主题不能覆盖公共层
- **WHEN** 任一主题包被应用
- **THEN** 公共层 token（字体、字号、间距、结构）保持不变，仅主题层 5 个 token 发生变化

### Requirement: 工具界面采用纸面排印风格
老师使用的工具界面（课题输入、素材确认、生成进度、预览编辑）SHALL 采用「纸面排印」风格：#66 Editorial Grid / Magazine 骨架 + #56 E-Ink / Paper 质感，底色为纸白，accent 为暗红 `#a3241c`。工具界面 MUST NOT 提供暗色模式，MUST NOT 使用荧光黄、粉/紫色系。

#### Scenario: 素材确认页选题卡
- **WHEN** 老师进入素材确认步骤
- **THEN** 每条候选素材以"选题卡"呈现：衬线标题、作者署名行、赞数与 AuthorityLevel 徽标并列展示

#### Scenario: 生成进度为排印工序样式
- **WHEN** 生成任务进行中
- **THEN** 进度以工序文案逐项勾选呈现，状态切换为瞬时切换（无淡入淡出动画），无装饰性 loader

#### Scenario: 预览区复用课件渲染组件
- **WHEN** 老师进入预览编辑步骤
- **THEN** 右侧预览区渲染与最终课件使用同一 Vue 组件树，注入当前主题 token

### Requirement: 图形语言统一为手绘 SVG
所有课件图形 MUST 使用手绘 SVG（2px 线条、无渐变、无图表库），由参数化组件渲染。地图屏 SHALL 使用示意方位块（简单 SVG），不做真实地理投影。

#### Scenario: 图形组件渲染
- **WHEN** 课件任一屏渲染配图
- **THEN** 图形由 SVG 组件按参数生成，线条粗细为 2px，不含渐变填充

#### Scenario: 地点屏简化
- **WHEN** 课题包含地理要素（如"02 地点"屏）
- **THEN** 渲染为示意方位块 SVG，不调用任何地理数据或投影

### Requirement: 交互规范统一
课件 MUST 采用统一交互：每屏 100vh、卡片翻转（约 400ms）、键盘翻页；系统 MUST 尊重 `prefers-reduced-motion`。工具界面状态切换 SHALL 为瞬时切换。

#### Scenario: 用户偏好减少动效
- **WHEN** 用户系统开启 prefers-reduced-motion
- **THEN** 翻转与翻页动画降级为瞬时切换
