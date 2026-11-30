# 设计：剧本杀——关键小人物的选择推演

## Context

四件套第四产物。与沙盘共享素材库/事实时间线/KG；差异在角色颗粒度（小人物 vs 阵营）与推演单位（个人命运 vs 大势指标）。人工审核是本产物的核心闸门（用户明确要求：生成后先人工审核再进下一步）。依赖 upgrade-material-acquisition 的 minor_figures 素材项（本设计假设其就绪；素材不足时小人物挖掘 fail-closed）。

## Goals / Non-Goals

- Goals：小人物选择推演体验；与沙盘/导读零矛盾（共享时间线锚定）；直答学生内容的双重闸门（AI 强化适宜性 + 老师人工审核）
- Non-Goals：不做多人联机；不做自由文本输入（选择为选项制，避免学生适宜性负担）；不做全角色全分支穷举（每角色主线 3-4 幕、每幕 2-3 选项，组合爆炸不做）

## Decisions

### D1：数据契约（script_json 顶层）

> **修订（2026-11-24，用户实测反馈：所有角色玩到相同选择）**：剧情线按角色组织——acts 每条带 `character_id`，每个角色一条**专属剧情线**（≥3 幕），幕景从该角色的处境/信息差出发；结局按角色分组（每角色 3-4 个，恰好 1 个 real=该角色史料真实命运）。守卫新增跨角色差异化校验。角色挖掘同步强化：主角级大人物（钦差/统帅/皇帝等最高层级主导者）判非小人物剔除。

```json
{
  "meta": {"title": "…", "era_note": "…", "intro": "…"},
  "timeline": [{"no": 1, "year": "755", "event": "…", "source_idx": [0]}],
  "characters": [{ "id": "c1", "name": "颜杲卿", "identity": "常山太守", "status": "小人物",
                   "situation": "处境", "knows": "信息差", "facts": [..],
                   "real_choice": "史料记载的实际选择", "source_idx": [..] }],
  "acts": [{ "character_id": "c1", "no": 1, "anchor_year": "755", "title": "…", "scene": "…",
             "choices": [{"label": "…", "seal": "留", "plausible": false, "outcome_hint": "…", "source_idx": [..]}] }],
  "branches": { "c1:1:0": "…后续情势…" },
  "endings": [{"id": "e1", "character_id": "c1", "title": "…", "sub": "…", "real": true, "rule": "…", "tone": "…"}]
}
```

- `acts[].character_id`：剧情线归属角色；每角色 ≥3 幕，全部幕锚定共享时间线
- 每角色剧情线：每幕 ≥1 史料选项（plausible=false）+ ≤2 推演选项（plausible=true）；**不同角色的剧情线（场景/选项/困境）必须明显不同**——守卫做差异化校验
- `endings[].character_id`：结局按角色分组，每角色恰好 1 个 real（其史料真实命运），校准按角色分别进行（正史选择序列命中该角色 real 结局）
- `timeline` 从 lesson.content_json 的 时间/经过 维度事实投影（与沙盘/导读零矛盾的机制保障），不重新生成

### D2：流水线（stage 400+，沿用 runner 模式）

- S1 小人物挖掘（400）：输入事实库 + KG 实体 + 素材摘要；输出候选小人物（身份/处境/选择/结局 + source_idx）；判别 Agent 校验"史料有据、非架空"（fail-closed：无据候选剔除；不足 3 人 → fail，提示素材缺口）
- S2 角色卡与幕次（401）：角色卡（含信息差设定——只基于该人物视角素材）+ 幕次锚定共享时间线 + 每幕选择点（含 ≥1 史料选项 + ≤2 推演选项）
- S3 分支与结局（402）：branches 演变文本 + 结局池（rule 表达式复用沙盘 rule 语法；恰好 1 个 real 结局 = 史料记载的真实命运路径，校准器确保正史选择序列命中 real——机制照搬 sandbox_checks.calibrate_to_real）
- S4 强化适宜性审核（403）：suitability_check 之上叠加剧本杀专用红线（台词与情节不得美化叛乱/屠杀、不得侮辱历史人物、推演分支不得篡改正史结局走向、未成年扮演视角的暴力尺度）——fail-closed + 带反馈重问 1 次
- 落库（404）：script_json + script_status="pending_review"（**不是 ready**）

### D3：人工审核流（核心闸门）

- 状态机：`draft → generating → pending_review → (ready | failed)`；打回 → 重新生成（审核意见作为 feedback 回喂 S2，1 次；再打回 → failed，仅允许手动重试）
- API：`GET /api/lessons/{id}/script`（含 pending_review 态数据）、`POST /api/lessons/{id}/script/review`（body: `{action: "approve"|"reject", note?}`）
- 审核界面（老师）：逐幕预览（与演练同渲染）、每角色"真实选择/推演选项"对照、引用抽查（复制链接，浏览器核验——403 拦不住人）、审核意见输入
- 学生可见性：`pending_review` 时学生端不出现剧本杀入口；`ready` 才可见

### D4：演练交互（/script?lesson=）

- 选角色页（角色卡墙：身份/处境/信息差，史料徽标）→ 幕次推进（时间线锚点显示）→ 每幕选择（选项卡 + 推演标 + 键盘 1/2/3）→ 分支演变文本浮现 → 终局：个人结局 + **真实历史结局对照**（"史实中他做了什么、结局如何"）+ 复盘问题（复用沙盘 review 模式：必然与偶然）
- 回溯重选：回到任意幕重选（与沙盘一致）；「推演·非史实」水印常驻
- 主题 token 接入；<900px 折叠（与 inquiry 同策略）

### D5：与沙盘的复用边界

复用：rule 表达式语法与校准器、ProgressOverlay、适宜性闸门框架、stage 落库/恢复。不复用：沙盘 bars/terrain（剧本杀无指标体系）、decision_points 抽取（沙盘关口≠剧本杀选择点，但 S1 可参考素材中沙盘已抽的关口做交叉提示）。

## Risks / Trade-offs

- 小人物素材不足（知乎内容对冷门小人物覆盖有限）→ S1 fail-closed + 采集层 minor_figures 缺失提示老师在采集阶段就补；生成端提示明确
- LLM 编造小人物 → 判别 Agent "史料有据"校验 + 每角色强制 source_idx + 老师人工审核兜底
- 强化适宜性误伤（历史台词含暴力描述被拦）→ 红线只拦"美化/宣扬"，史实描述放行；reject 反馈回喂重写
- 幕次与沙盘时间线矛盾 → timeline 为投影非生成，结构性杜绝

## Migration Plan

S1-S4 流水线与契约先行 → 审核流 → 演练页 → 入口。全程功能开关不必要（新产物无存量数据）。

## Open Questions

- 结局 rule 是否需要比沙盘更细的个人属性（如"忠/存/名"三指标）——实现 S3 时按真实数据定
- 审核意见回喂是否需要多轮（首版 1 次，体验后定）
