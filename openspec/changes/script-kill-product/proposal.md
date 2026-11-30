# 提案：剧本杀——关键小人物的选择推演（第四件套）

## Why

产品四件套的收官产物。与沙盘（大人物/阵营之"势"）互补，剧本杀回答"**处在这个历史位置的小人物怎么办**"：学生扮演事件中的关键小人物，在每一幕的关键选择中亲历历史演变。共享同一素材库与事实时间线（与沙盘/导读互不矛盾是硬约束），并在既有 GenerationTask stage 体系上新增第四条派生流水线。

产品差异定位（与沙盘对照）：
- 视角：小人物（如安史之乱中的颜杲卿、被胁迫出战的哥舒翰）而非阵营
- 决策：个人在具体处境下的选择（逃/留/从/叛），带信息差（角色只知道他当时知道的）
- 演变：每个选择沿**共享时间线**推演个人命运分支；分支合理推演必须打标（非史实）
- 史料约束：角色的真实选择与结局必须有据；可选行动优先取史料记载过的真实选项

## What Changes

- **剧本杀数据契约**：`script_json`——角色卡列表（≥4 角色：身份/处境/已知信息/可选行动）、幕次结构（≥4 幕，锚定共享时间线）、每幕选择点与分支后果、结局池
- **生成流水线（stage 400+）**：S1 小人物挖掘（从事实库 + KG 实体筛候选，判别 Agent 校验"史料有据、非架空"）→ S2 角色卡与幕次规划 → S3 分支后果与结局池（正史分支校验：真实选择路径必须落真实结局，沿用沙盘校准机制）→ S4 适宜性审核（**剧本杀专用强化闸门**：角色台词、暴力情节、历史评价红线）→ 落库
- **人工审核流（本产物的核心闸门）**：生成完成 → `pending_review` 状态 → 老师在审核界面逐幕审阅（内容、台词、分支合理性、引用抽查——复制链接浏览器核验）→ 放行 `ready` / 打回重生成（可附审核意见回喂重新生成 1 次）→ 未审核剧本对学生不可见
- **前端**：`/script?lesson=<id>` 演练页（选角色 → 幕次推进 → 选择点 → 命运分支 → 结局对照史实）；课件库/预览页入口；生成进度弹窗；老师审核界面
- 依赖：`upgrade-material-acquisition` 的 minor_figures 需求项（小人物素材供给）；`lesson-dimensions-narrative` 的时间线（幕次锚点，非硬依赖）
- **BREAKING**：无（纯新增产物，models 加 script_json/script_status 字段，轻量迁移）

## Capabilities

### New Capabilities
- `script-content`：剧本杀数据契约（角色卡/幕次/选择点/分支/结局 schema）、生成流水线（小人物挖掘、史料有据校验、正史分支校准、强化适宜性闸门）、人工审核流（pending_review → 放行/打回）
- `script-ui`：剧本杀演练页交互（选角、幕次推进、选择、分支演变、结局对照）、老师审核界面、入口与进度

### Modified Capabilities
（无——既有三产物与素材采集不变）

## Impact

- **后端**：`backend/app/pipeline/script_runner.py`（新，stage 400+）、`backend/app/agents/roles.py`（小人物挖掘/角色卡/分支规划角色）、`backend/app/models.py`（script_json/script_status）、`backend/app/api/`（生成/进度/审核放行端点）、`backend/app/prompts/`（新模板）
- **前端**：`frontend/src/pages/Script.vue`（演练页）、`frontend/src/renderer/` 或页内审核组件（老师审核流）、`frontend/src/pages/Library.vue`（入口按钮）、`frontend/src/router.ts`（/script 路由）
- **复用**：主题 token 体系、ProgressOverlay、适宜性闸门框架（sandbox_checks 的正史路径校验模式）、GenerationTask stage 恢复机制
- **不受影响**：既有三产物、素材采集、分享机制
