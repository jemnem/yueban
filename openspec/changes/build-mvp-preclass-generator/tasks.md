# Tasks: build-mvp-preclass-generator

## 1. 基础设施与数据层（对应 W1）

- [x] 1.1 FastAPI 骨架（uvicorn :8000 + .env 加载 + 前端构建产物静态托管）+ Vue 3/Vite 项目初始化
- [x] 1.2 SQLAlchemy 模型：lessons / sources / generation_tasks / artifacts / llm_usage 五张表 + 唯一约束；SQLite WAL 开启
- [x] 1.3 FastAPI 项目骨架（api / pipeline / agents / tools 四层目录）+ OpenAPI

## 2. 外部工具层（对应 W1）

- [x] 2.1 zhihu_client：开放平台 search API 封装（Bearer + 时间戳）、AuthorityLevel 解析（缺失按 1）、content_hash 去重落库、额度计数
- [x] 2.2 llm_client：httpx + OpenAI 兼容协议、JSON 模式、temperature 0.2、重试 2 次、用量记录 llm_usage
- [x] 2.3 curriculum.json：部编版历史课目 + 课标要点（人工整理，口径需人工确认）

## 3. 生成流水线与 Agent（对应 W2）

- [x] 3.1 Stage 0 课题锚点：课题 → curriculum 候选内匹配 → 课标要点；失败中止
- [x] 3.2 Agent 素材筛选（AuthorityLevel ≥3 优先 + 赞数排序；降级兜底）
- [x] 3.3 Agent 事实抽取：双轨事实 {text, track, sources}；教材冲突修正/丢弃；重试 1 次后中止
- [x] 3.4 Agent 观点聚类（3-6 立场）与 Agent 问题生成（3 问两段式 + 类型覆盖；模板兜底）
- [x] 3.5 Agent 图形规划（选类型 + 填参数 + 选 theme.id；无效 theme 降级 default）
- [x] 3.6 审核闸门：史实核对 + 适宜性审核，fail closed，拒绝原因落 error
- [x] 3.7 Stage 7 三道规则检查（权威溯源 / 结构 / 语言）+ lesson JSON 落库
- [x] 3.8 Pipeline 编排：阶段状态机落 generation_tasks、BackgroundTasks 执行、SSE 进度端点、启动时 running/pending 清理（选项 A）、并发 429

## 4. 渲染器与课件（对应 W3）

- [x] 4.1 SVG 组件库：timeline-stagger / map-schematic（方位块）/ relation-map / event-flow，2px 线条无渐变；渲染异常降级纯文字
- [x] 4.2 LessonRenderer：6 屏结构 + 翻转卡片（400ms）+ 键盘翻页 + prefers-reduced-motion 降级
- [x] 4.3 主题 token 接入：消费 --bg/--primary/--secondary/--ornament/--ink，无效 theme 回退 default

## 5. 工具界面（对应 W3-W4，视觉遵循 add-ui-design-system）

- [x] 5.1 课题输入页：Editorial 栅格、衬线标题、常见课题快捷入口
- [x] 5.2 素材确认页：选题卡（署名行 + 赞数 + AuthorityLevel 徽标），勾选/跳过
- [x] 5.3 生成进度页：排印工序逐项勾选，瞬时切换
- [x] 5.4 预览编辑页：左侧屏列表（杂志目录）+ 右侧复用 LessonRenderer

## 6. 编辑、分享与放映（对应 W4）

- [x] 6.1 PATCH 单屏编辑/重生成端点 + 前端联动（不联动 questions）
- [ ] 6.2 确认导出：记录确认行为，生成分享静态页（lesson JSON + 渲染器 + 主题包打包，token 高熵）
- [ ] 6.3 放映模式：全屏翻页入口（预览与分享页均可进入）

## 7. 验收核对（对应 W4 末）

- [ ] 7.1 curl 全链路：创建课题 → 触发生成 → SSE 进度 → 完整 lesson JSON（含 3 问与 theme.id）
- [ ] 7.2 浏览器全链路：输入课题 → 素材勾选 → 进度 → 6 屏预览 → 编辑 → 分享页离线可放映
- [ ] 7.3 失败路径抽查：知乎空结果不耗 LLM、审核拒绝 fail closed、重启后任务标记 failed
- [ ] 7.4 对照 specs 六个能力的全部 Scenario 逐条核对
- [ ] 7.5 邀请 3 位老师试用并收集人工度量数据（免修改导出率 / 耗时 / 复用意愿）
