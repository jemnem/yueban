## Why

产品文档定义的三件套（课前导读 / 沙盘演练 / 深度探究）目前只落地了第一件。沙盘演练是验证「学生是否愿意深入思考」的核心载体：把历史事件拆成真实决策关口，学生选路径、看态势推演、对照真实历史，用亲手实验回应「历史是必然还是偶然」。交互原型（sandbox-demo.html，赤壁 + 安史之乱双数据集）已验证可行，需要接入产品。

## What Changes

- 新增「沙盘演练」生成能力：从已就绪课件的素材派生决策点 / 分支 / 结局数据（新 Agent + fail-closed 审核），产物挂在 lesson 上（sandbox_json）
- 新增沙盘页路由 `/sandbox?lesson=<id>`：可拖拽缩放棋盘、态势栏、决策选项卡、终局对比、复盘三问、回溯重选、结局收集
- 三个入口：课件库卡片三态按钮（生成/推演中/进入）、放映三问屏 CTA「带着答案进沙盘」、分享页入口
- 沙盘页接入课件主题 token（与课前导读同色同字体）；键盘操作（1/2/3 选选项）；选项带素材溯源徽标；教师模式开关（隐藏/显示态势增减）；永久「推演·非史实」水印
- **BREAKING**：无（全部为新增能力，既有课件数据不受影响）

## Capabilities

### New Capabilities
- `sandbox-content`：沙盘数据契约（决策点/选项/结局 schema）、生成流水线（决策点抽取 Agent、fail-closed 守卫、适宜性审核）、正史路径校验（正史路径必须落入「真实历史」结局）
- `sandbox-ui`：沙盘页 UI 交互（棋盘渲染、态势栏、选项卡、终局面板、复盘、回溯、结局收集册、教师模式、键盘操作、主题接入）
- `sandbox-entry`：三个入口的交互（课件库三态按钮、放映末屏 CTA、分享页入口）与生成进度

### Modified Capabilities
（无——既有 lesson 生成流水线、素材流、分享机制的需求不变，沙盘为纯新增附属能力）

## Impact

- **后端**：`backend/app/pipeline/`（新增 sandbox 生成阶段，复用 Source/适宜性闸门）、`backend/app/agents/roles.py`（新增决策点抽取等角色）、`backend/app/models.py`（lesson 增 sandbox_json、sandbox_status 字段）、`backend/app/api/lessons.py`（POST/GET sandbox 端点、SSE 进度复用）
- **前端**：`frontend/src/renderer/`（新增 SandboxBoard.vue + sandbox 渲染逻辑，重构自 sandbox-demo）、`frontend/src/App.vue`（路由 /sandbox、课件库按钮、放映 CTA）、`frontend/src/pages/ShareViewer.vue`（沙盘入口）
- **设计系统**：复用 theme-resolver 与 5 套主题 token，无新增 token
- **不受影响**：既有课前导读生成流水线、素材采集审核流、分享 token 机制
