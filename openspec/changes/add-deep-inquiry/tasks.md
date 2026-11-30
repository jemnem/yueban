## 1. 后端：模型与 API
- [x] 1.1 models.py：lessons 增 inquiry_json/inquiry_status 字段（轻量迁移照抄 sandbox）+ 新表 InquiryCard（lesson_id, student_name, stance, claim, evidence_json, created_at）
- [x] 1.2 api/lessons.py：POST/GET /api/lessons/{id}/inquiry（生成/状态，含守卫阶段）、POST /api/lessons/{id}/inquiry/cards（提交：红线双检 + 适宜性）、GET /api/inquiry/cards/{id}（查看）；分享 export 带上学生论证卡

## 2. 后端：生成流水线
- [x] 2.1 agents/roles.py：inquiry_package Agent（立场 2-4 个 + 每素材归属 + 一句话证据摘要；无据素材归未分组）
- [x] 2.2 pipeline/inquiry_runner.py：调 Agent + 守卫（立场数、溯源）+ 适宜性审核 + 落库 inquiry_json/inquiry_status；S 落库全程保护（照抄 sandbox_runner 教训：单会话 commit）
- [x] 2.3 api 提交校验：红线双检（≥1 条 against 且回应非空）+ argument_check 匹配提示（非阻塞）+ 学生文本适宜性闸门

## 3. 前端
- [x] 3.1 pages/InquiryBoard.vue：Step1 立场选择 / Step2 双栏论证构建（证据卡堆筛选、加入并标注支持/反对、三段式脚手架）/ Step3 论证卡；红线交互（按钮禁用 + 缺失原因）；移动端单栏
- [x] 3.2 renderer/InquiryCard.vue：论证卡渲染（立场/主张/证据链/反面回应/引用清单/权威徽标）
- [x] 3.3 App.vue：/inquiry 路由分支 + 进度轮询 + 课件库三态按钮；SandboxBoard 终局面板 CTA；ShareViewer 入口与论证卡查看

## 4. 收尾
- [x] 4.1 移除 SandboxBoard 的吸附诊断 console.log（地图布局验证已完成：标尺条/锚定/海陆分色均正常）

## 5. 验收
- [x] 5.1 端到端：生成证据卡包 → 学生选立场、纳证（含反证）、回应 → 提交被红线拦截 → 补齐后提交成功 → 分享链接可查看论证卡
- [x] 5.2 回归：课前导读/沙盘/既有分享不受影响

## 8. 用户指示修订（2026-11-20）
- [x] 8.1 深度探究 v2：按用户指示去掉学生填写环节，改为「选角度 → 知乎直答检索社区讨论 → LLM 融合证据卡生成深度分析 → 持久化」
- [x] 8.2 知乎直答集成（zhida-fast-1p5 快速模型；深度思考 zhida-thinking-1p5 可选但 1-2 分钟较慢）
- [x] 8.3 分析生成改 SSE 流式（stage/delta/done 事件 + 前端逐字渲染），替换同步 POST
- [x] 8.4 已生成分析列表与视角切换（InquiryCard 表持久化，created_at 倒序）
- [x] 8.5 全部素材入卡修复 + 索引对齐 + Source 查询稳定排序（材料缺失问题）
- [x] 8.6 原文可见性：500 字完整摘录 + 「查看原文 ↗」链接（官方 API 上限即 500 字摘要，页面抓取被 403 反爬拦截）
