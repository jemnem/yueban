## 1. 后端契约与校验（先行，向后兼容）

- [x] 1.1 `script_runner.py`/数据读取侧：acts 落库时写入稳定 `id`（`{character_id}-a{no}`）；读取端对存量剧本缺省推导 id（无迁移）
- [x] 1.2 `script_checks.py` 新增分支结构校验：出边唯一 / 无死路 / goto 目标存在（fail-closed）+ 孤儿幕与跨线跳转警告；补单测（含存量无 goto 剧本零回归用例）
- [x] 1.3 正史路径校准适配分支结构：沿 plausible=false 选择走 goto 边必须命中 real 结局，补单测
- [x] 1.4 `script_branch.md` prompt 扩展：退出型选项可选输出 `goto: "ending:x"`；校验器接受并核对目标结局存在

## 2. 播放引擎收口与双端改造

- [x] 2.1 `frontend/src/shared/engine.ts` 扩展：`advance(script, charId, actNo, choiceIdx)`（goto 跳转 + 缺省后继）与 `settle()`（goto 结局优先 → evalRule 兜底）单一来源
- [x] 2.2 portal `Play.vue` 改用共享引擎推进/结算；修复后果文案键错位（`branches[curAct.no]` → `branches[`${charId}:${act.no}:${idx}`]`）
- [x] 2.3 管理端 `Script.vue` 改用共享引擎（保留演练/回溯现有交互）
- [x] 2.4 回归：虎门销烟存量剧本在双端顺序通关行为不变；手动构造带 goto 的剧本验证提前终局与分支差异（管理端可临时改 script_json 验证）

## 3. 画布后端端点

- [x] 3.1 `PUT /api/lessons/{id}/script/canvas`：整体回写 script_json（acts/branches/endings/canvas_layout）+ updated_at 冲突检测 + 重跑全套校验；通过 → 落库且 script_status=pending_review，失败 → 返回 issues 列表
- [x] 3.2 `POST /api/lessons/{id}/script/canvas/draft-act`：AI 分支幕草案（起点幕 + 选择 + 意图 → 单幕草案），过剧本杀专用适宜性闸门，fail-closed
- [x] 3.3 端点挂 require_admin；补 API 单测（校验失败 400 带 issues、冲突 409、闸门拒绝）

## 4. 管理后台画布页

- [x] 4.1 引入 `@vue-flow/core` 依赖；新增路由 `/script-canvas` 与 `ScriptCanvas.vue` 页面骨架（泳道自动布局 + 结局节点 + 自定义幕节点/选择边样式）
- [x] 4.2 边编排交互：点选选项边 → 弹层设置去向（某幕 / 某结局 / 恢复缺省）；跨线跳转警告样式
- [x] 4.3 新建分支幕流程：表单 + AI 草案请求 + 编辑确认后插入画布
- [x] 4.4 校验面板：死路/悬空/缺出边高亮阻断，孤儿幕警告；保存（整体回写 + pending_review 反馈 + 409 冲突提示）
- [x] 4.5 `Script.vue` 与课件库入口按钮（script_status 门控），canvas_layout 持久化

## 5. 端到端验收

- [x] 5.1 虎门销烟端到端：画布打开 → 「称病推辞」接提前终局 → 新建分支幕 → 保存 → pending_review → 审核放行
- [x] 5.2 门户游玩验证两条路径分叉：提前终局路径 + 正常线性路径；后果文案键修复后显示具体分支文案
- [x] 5.3 回归既有能力：素材采集/导读/沙盘/深度探究不受影响；`vue-tsc` 与后端 pytest 通过
