# Tasks: add-ui-design-system

## 1. 公共层 Token 基础设施

- [x] 1.1 创建 design tokens 文件（CSS 变量）：公共层（--font-content 宋体栈 / --font-ui 苹方栈 / 字号阶梯 / 栅格间距）
- [x] 1.2 创建主题层 token 槽位（--bg / --primary / --secondary / --ornament / --ink），默认值 = 晚清近代主题
- [x] 1.3 引入字体栈：优先系统字体（Songti SC / PingFang SC），Noto Serif SC 作为 web 字体回退声明

## 2. 主题库（theme-library）

- [x] 2.1 定义主题包 JSON 结构（id / 5 token / ornament 引用）并落 `themes/` 数据目录
- [x] 2.2 从辛亥革命样板提取 token，制作 1 号主题"晚清近代"（含至少 1 个纹样 SVG 母题）
- [x] 2.3 编写入库校验脚本：5 token 完整性 + 正文/底色对比度 ≥ 4.5:1 检测
- [x] 2.4 渲染器接入主题：只消费 token，theme 缺省 `default` 时向后兼容

## 3. 生成流水线接入主题选择

- [x] 3.1 Stage 5 增加主题选择动作：LLM 输入课题/课标要点，从主题库 id 列表输出 theme.id（JSON 模式）
- [x] 3.2 降级处理：库外 id / 解析失败 → 使用 default 主题，流水线不中断
- [x] 3.3 lesson JSON schema 增加 `theme.id` 字段，落库与渲染链路贯通

## 4. 工具界面改造（纸面排印）

- [ ] 4.1 课题输入页：Editorial 栅格布局，纸白底 + 暗红 accent，衬线大标题
- [ ] 4.2 素材确认页：选题卡组件（衬线标题 + 作者署名行 + 赞数 + AuthorityLevel 徽标）
- [ ] 4.3 生成进度页：排印工序文案逐项勾选，瞬时切换无淡入淡出，无装饰性 loader
- [ ] 4.4 预览编辑页：左侧屏列表（杂志目录样式）+ 右侧预览区复用课件渲染组件（注入主题 token）
- [ ] 4.5 交互规范落实：cursor-pointer、hover 反馈（150-300ms 过渡）、focus 可见、prefers-reduced-motion 降级

## 5. 课件交互统一

- [ ] 5.1 每屏 100vh 版式与卡片翻转（约 400ms）从样板组件化为可复用交互
- [ ] 5.2 键盘翻页支持 + prefers-reduced-motion 降级为瞬时切换
- [ ] 5.3 地点屏示意方位块 SVG 组件（无地理投影），并入 4 种图形组件库

## 6. 验收核对

- [ ] 6.1 视觉核对：工具界面与课件预览同屏，底色/字体无割裂感（人工确认）
- [ ] 6.2 用辛亥革命数据跑完整流水线，产出带 theme.id 的 lesson JSON 并正确渲染
- [ ] 6.3 对照 specs 的每个 Scenario 逐条核对通过
