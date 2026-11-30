# Proposal: add-creation-and-library-pages

## Why

当前工具是单页 step 状态机，生成完的课件只能靠 localStorage 续接流程才能看到，历史课件完全没有浏览入口（`GET /api/lessons` 列表接口缺失）。老师连续做多个课题时，上一个课件事实上丢失了。需要把「生成」和「浏览」拆成两个明确页面：创作（专注生成的工作台）与课件库（所有课件的浏览与再入口）。

## What Changes

- **常驻顶部导航**：「创作」「课件库」两个页面入口，延续现有手动 pathname 路由（不引入 vue-router），`/share` 分享页保持独立
- **创作页（`/`）**：现有四步流程（输入课题 → 素材确认 → 排印工序 → 预览）原样迁移，生成完成后提供「进入课件库」去向；localStorage 仅保留「刷新恢复正在进行的生成」职责
- **课件库页（`/lessons`）**：新增 `GET /api/lessons` 列表接口；卡片展示课题名/状态徽标（ready/failed/generating）/创建时间；ready 课件可复制分享链接（已导出的）；failed 课件提供「重新生成」（复用现有 generate 接口，素材已落库不重新检索）；**课件删除**（确认后级联清理关联数据，生成中的课件不可删）
- **预览挂课件库**：课件库点开课件进入预览视图（复用现有预览 UI），预览只有这一个入口；创作页生成完成跳转至课件库的这篇
- ~~**范围外**：~~ 不做课件删除 → **已并入本次变更**；不做缩略图/分组、不做账号体系

## Capabilities

### New Capabilities
- `lesson-library`: 课件库——列表接口、课件卡片（状态徽标/时间）、从库打开预览、failed 一键重试、分享链接快捷复制

### Modified Capabilities
- `teacher-workflow`: 创作页定位与导航（原单页 step 流程拆分为「创作」页面）；生成完成去向改为课件库；预览入口收敛至课件库；localStorage 职责收窄为仅恢复进行中的生成

## Impact

- **代码**：`backend/app/api/lessons.py` 新增列表接口（约 15 行）；前端 `App.vue` 拆分为创作/课件库/预览三个视图 + 手动路由（沿用 `/share` 的 pathname 判断），预览 UI 整段复用不重写
- **数据**：无表结构变更、无迁移；列表查询走现有 lessons 表
- **API**：新增 `GET /api/lessons`（列表，无鉴权，与现状一致）
- **关联变更**：不触及 lesson-pipeline / lesson-content / content-quality / rendering 能力的需求；`add-ui-design-system` 的 token 规范照常适用
