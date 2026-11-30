# Proposal: build-mvp-preclass-generator

## Why

知乎学伴 MVP（v1.1 文档）需要完整落地：基于知乎社区的真实历史讨论，用 AI Agent 流水线为中学历史课生成 6 屏「课前导读」课件（四要素事实 + 3 个反直觉问题），供老师课前投屏使用。这是产品验证核心假设（老师用一次后是否愿意用第二次）的全部载体。

## What Changes

- **生成流水线**：8 阶段 Pipeline（课题锚点 → 素材采集 → 事实抽取 → 观点聚类 → 问题生成 → 图形生成 → 内容审核 → 结构校验落库），FastAPI BackgroundTasks 执行，进度 SSE 可查
- **知乎数据接入**：知乎开放平台官方 API 检索，记录 AuthorityLevel（1-4），素材落库去重（content_hash）
- **Agent 层**：7 个角色（素材筛选/事实抽取/观点聚类/问题生成/图形规划/史实核对/适宜性审核），LLM 走 OpenAI 兼容协议 JSON 模式
- **内容质量体系**：教材锚点（部编版课标要点为事实基准）+ 双轨事实标注（textbook/zhihu_ext）+ 五道检查（史实核对、适宜性审核、权威与溯源、结构、语言），审核闸门 fail closed
- **内容数据模型**：lesson JSON（结构化中间产物，非 HTML），fact 带 track 与 sources；主题引用 `theme.id`（缺省 default）
- **数据层**：SQLite（WAL + SQLAlchemy ORM，V1 可迁 PG）五张表（lessons/sources/generation_tasks/artifacts/llm_usage）
- **API 层**：课题创建/生成触发/SSE 进度/单屏编辑与重生成/分享导出
- **前端**：工具界面（输入 → 素材确认 → 进度 → 预览编辑）+ 课件渲染（6 屏翻转）+ 分享页（只读静态）+ 放映模式；视觉按 `add-ui-design-system` 变更的「纸面排印」设计系统实现
- **运行方式**：直接运行（uvicorn + 前端构建产物静态托管），2 核 4G 单机；容器化延后
- **范围外（文档已定）**：无身份体系（POC 人工度量指标）、无 PDF 导出、不做断点续跑（选项 A：重启即标记 failed，老师重新生成）

## Capabilities

### New Capabilities
- `lesson-pipeline`: 生成流水线——8 阶段编排、状态机、进度上报、失败降级与重试
- `zhihu-ingestion`: 知乎素材接入——官方 API 检索、AuthorityLevel 记录、去重落库、素材不足处理
- `content-quality`: 内容质量控制——教材锚点匹配、双轨事实、五道检查、审核 fail closed
- `lesson-content`: lesson 内容模型——JSON schema（meta/sections/questions/theme）、单屏重生成语义、版本化留待 V1
- `teacher-workflow`: 老师工作流——课题输入、素材勾选、生成进度、预览编辑、分享导出、放映模式
- `rendering`: 课件渲染——6 屏翻转组件、SVG 图形组件库（4+1 种）、静态分享页、放映模式

### Modified Capabilities

- `ui-design-system`: 工具界面与课件渲染在本 MVP 中实现，须遵循该能力的 token 与风格规范（该变更先行或并行实施，本变更引用其产物）
- `theme-library`: 流水线接入主题选择动作（Stage 5 输出 theme.id、降级 default）——该变更定义主题包与准入，本变更消费

## Impact

- **新增代码库**：FastAPI 后端（api/编排/agent/工具四层）+ Vue 3 前端（工具界面/渲染器/放映/分享）
- **数据**：SQLite（挂载卷）五张表 + 对象存储（SVG/分享页）；lesson JSON schema 为前后端契约
- **外部依赖**：知乎开放平台 API（含额度）、LLM 服务（OpenAI 兼容）、部编版教材知识点库（人工整理，W1 交付）
- **关联变更**：`add-ui-design-system`（设计系统与主题库机制）需先行或并行完成，本变更消费其 token 与主题包产物
- **运行**：uvicorn + 静态托管，环境变量经 .env（DATABASE_URL / LLM_* / ZHIHU_API_* / MAX_CONCURRENT_GENERATIONS）
- **度量**：POC 三指标（免修改导出率 ≥50%、生成耗时 ≤5 分钟、复用率 ≥60%）人工度量，不埋点
