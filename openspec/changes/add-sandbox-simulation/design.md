## Context

- 产品 v1.1 三件套仅落地课前导读（11 阶段流水线、7 Agent、fail-closed 审核、SSE 进度、手动 pathname 路由三分支）
- 沙盘演练已有可运行交互原型 `sandbox-demo.html`（赤壁/安史之乱双数据集），渲染器已验证事件无关；demo 为全局脚本，产品中需组件化
- 约束：Agent 只产出数据不产出 SVG/CSS；溯源必须可及；推演内容与史实严格隔离（标注「推演·非史实」）；POC 无身份体系

## Goals / Non-Goals

**Goals:**
- 从已就绪课件的素材生成沙盘数据（决策点/分支/结局），挂 lesson 附属产物
- 沙盘页 `/sandbox?lesson=<id>`：棋盘、态势、选项、终局、复盘、回溯、结局收集，接入课件主题
- 三入口：课件库三态按钮、放映三问屏 CTA、分享页入口
- 键盘可操作（投屏场景）、教师模式、溯源徽标、推演水印

**Non-Goals:**
- 不做即时 LLM 推演（分支全部预生成，学生操作零等待）
- 不做学生自创原因/自由拖拽节点（只在真实关口选路径）
- 不做沙盘独立分享 token（分享页入口指向所属课件的沙盘）
- 不做深度探究（第三件套另行立项）

## Decisions

1. **沙盘挂 lesson 而非独立实体**：`lessons` 表新增 `sandbox_json TEXT NULL`、`sandbox_status TEXT`（null/draft/generating/ready/failed）。理由：沙盘从课件素材派生，随课件删除而删除，免去外键与级联；备选（独立 sandbox 表）在 POC 阶段引入不必要的关联管理。
2. **数据契约沿用 demo schema 并产品化**：`sandbox_json = { meta, palette, terrain, timeLabels, bars, realEnd, nodes, endings, review, theme, review_marks }`。差异点：节点坐标由代码按 stage 自动布局（数据可缺省 x/y），复用现有 `theme_selection` 决定 theme，`review` 两问由 LLM 生成、第三问由前端按行为动态拼。备选（前端自定义 JSON 结构）会造成 demo 与产品两套契约。
3. **生成流水线 = 3 个新 Agent + 3 道代码守卫**（复用现有 runner 模式）：
   - S1 决策点抽取：从审核后素材抽 3-4 个真实决策关口（每关 2-4 个当时真实考虑过的选项，每选项挂 `source_idx`）；代码守卫：无溯源/越界的选项直接剔除，剔除后不足 2 选项的关口 fail closed
   - S2 态势与分支：产出 bars/realEnd/deltas/endings/scene 文本；备选（全树展开）分支爆炸弃用——只预生成每选项的下一阶段情势与结局判定规则
   - S3 复盘与适宜性：生成复盘两问，payload 并入现有 `suitability_check` 闸门
   - 正史路径校验（纯代码）：按各关口 `hist:true` 选项走一遍 deltas，判定结局必须命中标记「★ 真实历史」的结局；不命中 → 回退 S2 重问一次，再失败则 fail closed
4. **生成进度用轮询而非 SSE**：`GET /api/lessons/{id}/sandbox` 返回状态+进度，前端 2s 轮询。理由：沙盘生成是低频独立任务，复用 lesson SSE 通道会与课件生成事件互相干扰；备选（扩 SSE）留待正式版。
5. **前端组件化**：demo 三文件重构为 `renderer/SandboxBoard.vue`（棋盘+态势+选项+终局）与 `renderer/sandbox/` 下纯函数模块（结算/判定）；全局状态收敛为组件内 ref；demo 文件保留为视觉基准不参与构建。入口动作：App.vue 新增 pathname 分支 `/sandbox`，课件库卡片按钮、LessonRenderer 三问屏 CTA（emit 事件由 App 处理）、ShareViewer 底部入口。
6. **教师模式**：`localStorage.xueban_teacher` 持久开关 + 沙盘页 header 内切换；关闭时 deltas 数字与正史/改写标签隐藏（学生先猜后看）。理由：演示已证明态势数字会剧透「正确答案」。
7. **键盘操作**：`1/2/3` 选中卡、`Enter` 确认焦点项、`Esc` 关终局、`Backspace` 回上一关口；焦点环样式复用选项卡 tabIndex。

## Risks / Trade-offs

- [LLM 虚构历史上不存在的选项] → S1 强制 source_idx + 权威过滤，代码剔除无据选项，不足即 fail closed；选项卡保留素材等级徽标
- [deltas 数值失衡导致结局判定失真] → 正史路径代码校验 + 各结局 rule 覆盖全部数值空间（兜底结局）；生成后回归走查 3 条典型路径
- [沙盘与课件主题视觉冲突] → 复用 resolveTheme 与 5 套已过对比度校验的主题；异常回退 default
- [推演内容被当史实传播] → 页面永久「推演·非史实」标识 + meta.title 命名规范 + sandbox_json 与 content_json 严格分离存储
- [轮询在弱网下体验差] → POC 接受；生成约 1-2 分钟，2s 轮询成本低

## Migration Plan

- 纯增量：新字段可空、新路由、新端点；旧课件 sandbox_json 为空 → 显示「生成沙盘」按钮，不影响既有流程
- 回滚：前端隐藏入口即可停用；已生成的 sandbox_json 留存无害

## Open Questions

- 无（教师模式默认关闭已定；多结局数量上限 6 由 schema 约束）
