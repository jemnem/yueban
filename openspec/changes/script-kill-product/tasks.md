# 任务：剧本杀——关键小人物的选择推演

> 依赖：upgrade-material-acquisition（minor_figures 素材项）先行或并行；lesson-dimensions-narrative（时间线投影源）建议先行。

## 1. 数据契约与模型
- [ ] 1.1 models.py：lesson 加 script_json / script_status（含 pending_review 态）；init_db 轻量迁移
- [ ] 1.2 pipeline/script_schema.py 或 checks 内定义 script_json 结构守卫（角色 ≥4、幕 ≥4、每幕 ≥1 史料选项、结局恰好 1 real、timeline 投影校验）
- [ ] 1.3 单测：schema 守卫各拒绝路径

## 2. 生成流水线（stage 400+）
- [ ] 2.1 `pipeline/script_runner.py` 骨架：stage 落库/失败兜底/单会话保护（沿用 sandbox_runner 模式）
- [ ] 2.2 S1 小人物挖掘：roles.script_dig_minor_figures（候选 + 判别"史料有据"）；<3 人 fail；单测含无据剔除
- [ ] 2.3 S2 角色卡与幕次：roles.script_plan_acts（角色卡 + 信息差 + 幕次锚定 timeline 投影 + 选择点含史料/推演选项）；timeline 投影函数（从 content_json 时间/经过维度）
- [ ] 2.4 S3 分支与结局：roles.script_branch_endings；正史路径校准器（复用 sandbox_checks.calibrate_to_real 模式）+ 单测
- [ ] 2.5 S4 强化适宜性闸门：roles.script_suitability（剧本杀红线 prompt 模板 `script_suitability.md`）+ 带反馈重问 1 次
- [ ] 2.6 落库 → script_status="pending_review"
- [ ] 2.7 流水线集成测试（mock LLM）：happy path / 小人物不足 fail / 适宜性两拒 fail / 正史校准命中

## 3. 审核流
- [ ] 3.1 API：GET script（含 pending_review 数据）、POST script/review（approve/reject + note）；reject → 以意见为 feedback 重跑 S2-S4（1 次封顶）
- [ ] 3.2 API：POST script 生成受理 + GET progress（SSE/轮询沿用）；startup 中断恢复覆盖 400 段
- [ ] 3.3 状态机测试：pending_review 学生不可见（API 返回态校验）、打回重生成 1 次封顶、approve → ready
- [ ] 3.4 路由快照测试同步

## 4. 演练页（前端）
- [ ] 4.1 router.ts 加 /script；pages/Script.vue：选角色页（卡墙 + 史料徽标）
- [ ] 4.2 幕次推进 + 选择点（推演标 + 键盘 1/2/3）+ 分支演变浮现
- [ ] 4.3 终局页：个人结局 vs 真实历史对照 + 复盘问题；回溯重选
- [ ] 4.4 常驻「推演 · 非史实」水印；主题 token 接入；<900px 折叠

## 5. 审核界面与入口
- [ ] 5.1 老师审核界面：逐幕预览（复用演练渲染）、真实/推演对照区、引用复制抽查、意见输入、放行/打回
- [ ] 5.2 Library.vue 四态按钮 + Create.vue 预览入口 + 生成进度弹窗
- [ ] 5.3 pending_review 态学生端不可见的界面逻辑

## 6. 验收
- [ ] 6.1 全量 pytest 绿；路由快照同步
- [ ] 6.2 真实课题端到端：生成 → 老师审核（放行/打回各一次）→ 学生推演一轮 → 截图记录（选角/选择/终局对照/审核界面）
- [ ] 6.3 与沙盘一致性抽查：同一课题下幕次时间线与沙盘/导读无矛盾
