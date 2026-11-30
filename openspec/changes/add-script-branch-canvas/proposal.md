# 提案：剧本杀真分支 + 管理后台分支画布

## Why

当前剧本杀的"选择"形同虚设：幕次按角色线性固定（每角色 3 幕，`nextAct()` 仅 `actNo += 1`），无论玩家每幕选哪个选项，后续幕的剧情与选项一字不差；`branches` 只是「角色:幕:选项 → 一句 ≤40 字后果文案」，结局仅按累计 fate 分三档兜底。数据契约里没有任何"跳转"表达（无 goto/exit/条件幕），导致"第一幕选不参与 → 后面幕根本不该存在"这类真实分支叙事无法呈现。教学价值因此受损——推演沦为"每幕选一句不同的话"，而非真正的历史分岔体验。

本变更做两层：**先扩数据契约与播放引擎让分支可表达、可游玩；再在管理后台做可视化画布**，让老师以"AI 线性初稿 + 画布手工设计分支"的方式编排每个选择的后续（AI 生成骨架，老师掌舵分支，兼顾史料可控性与分支自由度）。

## What Changes

- **数据契约扩展（`script_json`）**：
  - `acts[]` 增加 `id`（稳定节点标识，如 `c1-a1`，缺省由 no+character_id 推导）
  - `choices[]` 增加 `goto`：目标幕 `id` / `"ending:<结局id>"` / 缺省 = 沿用顺序下一幕（**向后兼容**：无 `goto` 的存量剧本保持现行为）
  - 分支幕（由某选择触发的非顺序幕）与顺序幕同构，仅靠 goto 指针区分
- **生成流水线适配**：`script_branch.md` 等 prompt 与校验器支持 goto 输出（初稿仍为线性链 + 可选提前终局边）；`script_checks.py` 新增分支校验——每个选择恰有一条出边、无死路（每个可达节点可到结局）、无孤儿幕（画布外不可达节点标记警告）、goto 目标存在
- **播放引擎收口**：幕推进逻辑从 portal `Play.vue` 与管理端 `Script.vue` 的各自实现收口到 `shared/engine.ts`（按 `goto` 跳转，支持提前终局）；**修复既有 bug**：portal 渲染后果文案的键错位（`branches[curAct.no]` → 应为 `cX:no:idx`，管理端第 169 行是正确写法）
- **管理后台分支画布（新页面 `/script-canvas?lesson=<id>`）**：
  - 幕节点（按角色泳道布局）+ 结局节点；每个选项一条出边
  - 点选边/选项 → 设置"这一步之后去哪"（进入某幕 / 提前进入某结局 / 恢复默认顺序）
  - 为任意选项新建分支幕：表单必填 + AI 辅助生成草案（场景文案/选项/fate delta，老师可改后入库）
  - 校验面板：死路/孤儿幕/出边缺失实时高亮；保存回写 `script_json` 并沿用既有 pending_review → 审核放行流
  - 画布仅对 `script_status=ready 或 pending_review` 的剧本开放编辑；已上架剧本保存后需重新审核
- **BREAKING**：无——契约向后兼容（缺省 goto = 现行为）；存量剧本无需迁移即可继续游玩

## Capabilities

### New Capabilities
- `script-branch-canvas`：管理后台分支画布——节点/边模型、分支幕编辑（含 AI 辅助草案）、goto 编排交互、校验面板、保存与审核联动

### Modified Capabilities
- `script-content`：数据契约增加 acts.id 与 choices.goto（向后兼容缺省语义）；分支校验规则（出边唯一/无死路/孤儿幕/goto 目标存在）；AI 生成初稿可选输出提前终局边
- `script-ui`：播放端幕推进改按 goto 跳转（引擎收口 shared/engine.ts，portal 与管理端同源）；支持提前终局路径；修复 portal 后果文案键错位 bug

## Impact

- **后端**：`backend/app/pipeline/script_runner.py`（分支初稿与校验编排）、`backend/app/pipeline/script_checks.py`（新分支校验）、`backend/app/prompts/script_*.md`（goto 输出与分支幕生成模板）、`backend/app/api/script.py`（画布保存端点：整体回写 script_json + 重校验 + 状态流转；分支幕 AI 草案端点）
- **前端（管理端）**：`frontend/src/pages/ScriptCanvas.vue`（新，画布主体）、`frontend/src/router.ts`（新路由）、`frontend/src/api.ts`（保存/草案 API）、`frontend/src/pages/Script.vue`（入口按钮 + 演练跳转引擎替换）；新增依赖 `@vue-flow/core`（节点图渲染）
- **共享**：`frontend/src/shared/engine.ts`（幕推进/结局结算引擎收口，portal 复用）
- **门户**：`portal/src/pages/Play.vue`（改用共享引擎 + 修 branches 键错位）
- **数据**：存量 `script_json` 不迁移（缺省语义兼容）；`generation_tasks` 复用既有 stage 体系（校验失败标记 failed，老师可在画布修正后手动放行）
- **不受影响**：素材采集、导读、沙盘、深度探究、上架/门户公开端点
