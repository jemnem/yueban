# 任务：课前导读补齐叙事维度

## 1. 后端维度扩展
- [ ] 1.1 roles.py：DIM_ORDER 扩为 7 维；DIM_FIGURE/FIG_SCHEMAS 新增映射与按维度 schema 文案（event-flow 因果链/后果展开变体）
- [ ] 1.2 `app/prompts/fact_extract.md`：按维度组分节的抽取要求（模板占位符不变，内容分节）
- [ ] 1.3 runner.py：Stage 5/10 阈值改为 总维度 ≥6 且叙事三维 ≥2；missing 自愈判定扩到 7 维
- [ ] 1.4 checks.py：build_lesson 成屏顺序（叙事屏在事件屏后）、language_check 兼容
- [ ] 1.5 单测：7 维 happy path、叙事缺 2 项 fail、自愈补抽命中、旧 4 维 content_json 渲染兼容（build_lesson 回归）

## 2. 前端渲染
- [ ] 2.1 LessonRenderer.vue：确认新维度屏渲染（无新组件，复用 figure 机制）；事件流/时间线图形对因果链 schema 的渲染兼容
- [ ] 2.2 Create.vue 进度阶段文案如有维度描述同步
- [ ] 2.3 build + 截图：新维度屏渲染验证 + 旧课件回归

## 3. 验收
- [ ] 3.1 全量 pytest 绿（更新 test_runner_pipeline 夹具至 7 维）
- [ ] 3.2 真实课题实测一次生成：7 屏结构、叙事连贯性、时长记录
