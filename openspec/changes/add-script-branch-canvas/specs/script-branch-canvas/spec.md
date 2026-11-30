# 需求：管理后台剧本杀分支画布

## ADDED Requirements

### Requirement: 画布视图与编排
管理后台 MUST 提供 `/script-canvas?lesson=<id>` 画布页：幕节点按角色分泳道布局、结局节点独立呈现；每个选择对应一条出边。老师 MUST 能：① 点选任意选择边设置其去向（进入指定幕 / 提前进入指定结局 / 恢复缺省顺序后继）；② 为任意选择新建分支幕（同构于顺序幕：scene/anchor_year/choices/deltas/branches 后果文案）；③ 拖拽调整节点布局且布局持久化（`script_json.canvas_layout` 可选字段）。画布 MUST 仅对 `script_status ∈ {ready, pending_review}` 的剧本开放编辑。

#### Scenario: 设置选择的去向
- WHEN 老师点选「称病推辞不出」选项的出边并选择「提前进入结局 e3」
- THEN 画布将该边连接到结局节点 e3，保存后玩家选此选项即提前终局

#### Scenario: 新建分支幕并接入
- WHEN 老师为某选择新建分支幕（表单确认后）
- THEN 画布出现新幕节点并自动把该选择的出边指向新幕，原缺省出边被替换

#### Scenario: 未就绪剧本不可编辑
- WHEN script_status 为 draft/generating/failed
- THEN 画布入口不可用或打开后提示无可用剧本

### Requirement: AI 分支幕草案
新建分支幕 MUST 支持 AI 辅助：老师输入一句意图（≤50 字），系统基于 起点幕上下文 + 该角色卡 + 共享时间线投影 生成单个分支幕草案（场景/锚点年份/2-3 个选项含 ≥1 推演标/fate delta/后果文案）。草案 MUST 仅作为可编辑草稿插入（老师确认后才进入剧本），生成与落库 MUST 过剧本杀专用适宜性闸门。

#### Scenario: 生成并采纳草案
- WHEN 老师输入意图「林则徐亲赴舒城拜访」并请求草案
- THEN 系统返回一个可编辑的分支幕草案，老师修改确认后该幕出现在画布中

#### Scenario: 草案内容过闸门
- WHEN AI 草案含红线内容
- THEN 生成被拒绝并提示原因，无内容进入画布

### Requirement: 校验面板与保存审核联动
画布 MUST 实时呈现分支校验结果：死路/悬空指针/缺出边 MUST 高亮对应节点或边并阻断保存；孤儿幕与跨角色线跳转 MUST 警告提示但不阻断。保存 MUST 整体回写 `script_json`：后端重跑全套分支校验，通过则写回并将 `script_status` 置 `pending_review`（已 ready 剧本编辑后 MUST 重新过审，学生不可见中间态）；校验失败返回 issues 供画布定位。保存 MUST 做并发冲突检测（updated_at 比对），冲突时提示刷新后再保存。

#### Scenario: 保存通过并回到审核
- WHEN 老师完成分支编排点击保存且校验通过
- THEN script_json 回写、状态置 pending_review，老师收到「待重新审核」反馈

#### Scenario: 校验失败阻断保存
- WHEN 画布存在死路或悬空 goto
- THEN 保存被拒绝，画布高亮违规元素并展示 issues

#### Scenario: 并发冲突保护
- WHEN 老师在画布停留期间剧本被其他操作更新
- THEN 保存被拒绝并提示刷新画布，不覆盖他人修改
