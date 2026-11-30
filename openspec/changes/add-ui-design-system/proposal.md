# Proposal: add-ui-design-system

## Why

MVP 文档只定义了课件本身的视觉规范（4.4）和交互线框（5.1），老师使用的工具界面没有风格定义，且"按历史课题换皮肤"的需求没有结构化的实现机制。现在需要一份统一的设计系统：公共层全局唯一，主题层按课题从预置库选择，保证工具界面与生成的课件视觉同源。

## What Changes

- 新增统一设计系统「纸面排印」：工具界面采用 **#66 Editorial Grid / Magazine** 骨架 + **#56 E-Ink / Paper** 质感（来源：ui-ux-pro-max 风格库），accent 采用课件主色 `#a3241c`
- 新增「公共层 + 主题层」双层结构：
  - 公共层（全局唯一）：6 屏结构、字号阶梯、栅格间距、宋体内容字 + 苹方 UI 字、手绘 SVG 图形语言、翻转/翻页交互
  - 主题层（每课题一换）：仅覆盖 5 个设计 token（`--bg` / `--primary` / `--secondary` / `--ornament` / `--ink`）
- 新增策展资产「主题库」：手工制作 8-12 个历史主题包（token 组 + 纹样 SVG 母题），辛亥革命样板为 1 号主题；LLM 只从库中选择，不生成样式
- lesson JSON 增加 `theme` 字段（引用主题库 id），渲染器只消费 token
- 三个工具界面（素材确认 / 生成进度 / 预览编辑）按 Editorial 化方案落地：选题卡（含 AuthorityLevel 徽标）、排印工序式进度、杂志目录式屏列表 + 课件渲染复用

## Capabilities

### New Capabilities
- `ui-design-system`: 统一视觉规范——公共层 token、工具界面风格（#66+#56）、字体与图形语言约束
- `theme-library`: 主题皮肤机制——主题包结构、策展准入规则（对比度 4.5:1）、LLM 选择约束（只选不造）、lesson JSON 的 theme 引用

### Modified Capabilities

（无——项目尚无既有 spec，本变更为首批能力定义）

## Impact

- **前端**：新增 design tokens（CSS 变量）、主题库数据文件；课件渲染组件与工具界面共用底色变量；预览区直接复用课件渲染组件
- **数据**：lesson JSON schema 增加 `theme.id` 字段；生成流水线 Stage 5（图形生成）需产出主题选择
- **生成 Agent**：新增/扩展一个选择动作（从主题库 id 列表中选一），复用"选类型+填参数"模式，不生成样式值
- **依赖**：新增 Google Fonts 或系统字体声明（Noto Serif SC / 苹方回退）；无新增第三方 UI 库
- **不影响**：后端 API 契约、知乎检索链路、五道质量检查
