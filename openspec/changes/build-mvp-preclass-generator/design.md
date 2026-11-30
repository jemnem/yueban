# Design: build-mvp-preclass-generator

## Context

产品文档 v1.1 已定：MVP 为「课前导读」生成器，8 阶段流水线、7 个 Agent、五道质量检查、教材锚点双轨事实、知乎开放平台 API（AuthorityLevel）、无身份体系（POC）、无 PDF、不做断点续跑（选项 A）。设计系统与主题库机制由关联变更 `add-ui-design-system` 定义，本变更消费其产物（design tokens、主题包）。

技术选型已定（文档 13 节）：Vue 3 + Vite + TS + Element Plus（工具界面）+ Tailwind + 原生 SVG（课件渲染）；FastAPI + Python 3.11；SQLite（WAL）+ SQLAlchemy ORM（V1 迁 PG 只改连接串）；BackgroundTasks；LLM 走 OpenAI 兼容协议；POC 直接运行不做容器化。

## Goals / Non-Goals

**Goals:**
- 端到端跑通：老师输入课题 → 素材确认 → 2 分钟生成 → 预览编辑 → 分享/放映
- 内容契约落地：6 屏结构、四要素 ≤60 字/屏、三问两段式、禁词规则、每事实挂源
- 质量体系落地：教材锚点、双轨事实、五道检查（审核 fail closed）
- POC 三指标可人工度量（免修改导出率 ≥50%、耗时 ≤5 分钟、复用率 ≥60%）

**Non-Goals:**
- 身份体系/账号/权限（POC 阶段 API 不做鉴权，分享页靠 token 熵）
- PDF 导出（V1 再议）
- 断点续跑（选项 A：启动时将 running 任务标记 failed）
- 主题库完整策展（8-12 主题是 V1 内容工作；本期只有 default/晚清近代 1 个主题包，来自关联变更）
- 沙盘演练 / 深度探究 / 多学科

## Decisions

### D1: 流水线编排——进程内 Pipeline + 阶段状态机 + SSE 进度

`GenerationPipeline.build(topic)` 按序执行 8 个 Stage；每个 Stage 状态 `pending/running/done/failed` 落 `generation_tasks` 表（lesson_id+stage 唯一）；进度通过 SSE（`GET /api/lessons/{id}/progress`）推送 stage 事件。

- **为什么进程内而非任务队列**：POC 单机、MAX_CONCURRENT_GENERATIONS=3、任务时长 ~2 分钟；BackgroundTasks 够用。第 4 个并发请求返回 429 + 提示稍后再试（不做排队）。
- **选项 A 的落法**：应用启动时执行一次性清理：`UPDATE generation_tasks SET status='failed', error='restarted' WHERE status IN ('running','pending')`，对应 lessons 标记 failed。不自动重跑。

### D2: Agent 层——7 角色统一封装，LLM 调用走单一 client

每个 Agent = prompt 模板 + JSON 输出校验（pydantic）+ 重试策略（1-2 次带错误回喂）+ 降级策略。LLM client 统一：httpx、temperature 0.2、JSON 模式、重试 2 次、用量记录到 llm_usage 表。

| Agent | 降级 | 闸门属性 |
|---|---|---|
| 素材筛选 | AuthorityLevel ≥ 3 按赞数排序兜底 | — |
| 事实抽取 | 重试 1 次后中止（阶段 failed） | — |
| 观点聚类 | 重试 1 次后中止 | — |
| 问题生成 | 预置问题模板兜底 | — |
| 图形规划 | 默认布局 + default 主题 | — |
| 史实核对 | **fail closed**：失败 → 整单拒绝 | 安全闸门 |
| 适宜性审核 | **fail closed**：失败 → 整单拒绝 | 安全闸门 |

- **关键约束（沿用文档 10.3）**：LLM 不画 SVG、不生成颜色/样式——只选类型、填参数、选 theme.id。

### D3: 教材锚点——本地 JSON 知识点库 + 检索前置

部编版初高中历史课目（课名 + 课标要点）人工整理为 `curriculum.json`（~100+ 课，量 1-2 天人力）。Stage 0 用 LLM 做课题 → 课目匹配（候选列表内选择，非开放生成），输出课标要点作为事实基准。

- **为什么本地 JSON 而非向量检索**：课目数量小、结构固定，候选内选择即可，POC 不引入 embedding 基建。
- **数据来源需人工确认**（教材版本口径），这是唯一非代码交付物。

### D4: 双轨事实与审核的执行顺序（v1.2：史实核对前移）

Stage 2 事实抽取输出 `{"text", "track": "textbook|zhihu_ext", "sources": [...]}`，附 era 确定性过滤；**Stage 3 史实核对紧随抽取**——坏事实在进入聚类/提问等创作环节前就被定向剔除（对照课标要点，剔除后无有效事实才 fail closed），避免污染后续生成；Stage 7 适宜性审核最后审全量产物（问题+事实一起审），fail closed；Stage 8 顺序跑权威溯源 → 结构 → 语言检查。审核失败的处理按文档 15 节。

- **为什么史实核对前移**（评审发现）：提问/聚类会引用事实，若核对放在最后，坏事实已污染创作产物，剔除事实也无法修复问题层。"先净原料，后审成品"。

### D5: 前端三断面复用同一渲染器

`LessonRenderer`（Vue 3 组件树，组合式 API）是唯一课件渲染实现，三个入口复用：①编辑预览区 ②分享页（`/api/share/{token}` 只读静态包：lesson JSON + 渲染器打包）③放映模式（全屏，离线可用）。渲染器只消费 token + lesson JSON，不感知课题名。工具界面表单/列表类控件用 Element Plus，其 CSS 变量对齐设计 token（EP 主色/圆角/边框映射到 --primary/--radius-ui 等）；课件渲染不用组件库。

- **为什么静态分享页而非 API 拉取**：课堂离线投屏是硬需求（文档 10.5）；静态包脱离后端运行。

### D6: API 语义——PATCH 单屏只改该屏，不联动三问

`PATCH /api/lessons/{id}/sections/{no}`：`{"regenerate": true}` 重跑该屏的抽取+图形（局部）；`{"text": ...}` 直接编辑。**三问屏不自动联动**——事实变化对三问的影响由老师显式重新生成整份或单独重生成 05 屏触发。lesson JSON 整体替换保存（无版本表，POC 接受覆盖）。

- **为什么**：联动语义已在探讨中裁决为后置（"等做了以后再说"）；POC 用"整份重生成"覆盖联动需求。

### D7: 知乎接入——官方 API client 封装

`zhihu_client`：调开放平台 search API（Bearer token + 时间戳头），解析 `AuthorityLevel`（1-4，缺失按最低档）、赞数、作者、URL、摘要；结果缓存落 sources 表，content_hash 去重；额度计数（内存计数 + 环境变量上限，超限拒绝并提示）。检索无结果 → 提示换关键词、不消耗 LLM；素材 <8 条 → 提示补充或宽松检索重试。

## Risks / Trade-offs

- [LLM 抽取四要素不全或 JSON 不合规] → pydantic 校验 + 带错误回喂重试 1-2 次；仍失败则阶段 failed，已完阶段保留
- [知乎 API 额度耗尽] → 额度计数超限直接拒绝并提示；缓存命中不消耗额度
- [教材知识点库质量决定锚点可靠性] → 人工整理 + 人工确认口径；W1 可验证产出（课题能匹配课目）
- [无鉴权 API 被误用/滥用] → POC 内网/受控部署；lesson_id 用 UUID 不可枚举；share token 高熵
- [审核 fail closed 导致生成失败率上升] → 记录拒绝原因到 generation_tasks.error，供 prompt 迭代；不做自动绕过
- [BackgroundTasks 并发限制粗糙（进程内计数）] → 429 提示可接受；真排队需求留待 V1 换 ARQ
- [中文宋体渲染在投影设备差异] → 系统字体栈优先（Songti SC），分享静态页同样依赖端侧字体；可接受

## Migration Plan

全新构建，无存量迁移：
1. FastAPI 骨架（uvicorn + .env）+ WAL 开启 + SQLAlchemy 模型（W1）
2. 知乎 client + curriculum.json + LLM client（W1）
3. Agent 1-3 + Pipeline 编排 + SSE（W2）→ curl 可拿完整 lesson JSON
4. SVG 组件库（4+1 种）+ LessonRenderer + 工具界面（W3）→ 浏览器可见 6 屏
5. 编辑/重生成 + 分享/放映 + 启动清理逻辑（W4）→ 老师试用
- 回滚：无状态依赖，停进程即回退；SQLite 文件整体备份/重建

## Open Questions

- curriculum.json 的教材版本口径（部编版初中 7-9 年级 + 高中纲要？）需人工确认后再整理
- 知乎 API 额度的具体数值待开通后确认，环境变量占位
- SVG 纸纹肌理实现（SVG filter vs 静态贴图）实现时定，倾向 filter
