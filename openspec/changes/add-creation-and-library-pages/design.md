# Design: add-creation-and-library-pages

## Context

- 前端无路由库（package.json 仅 vue + element-plus），`App.vue`（约 270 行）内含 step 状态机（input/sources/progress/preview）与 `/share` pathname 手动路由先例
- 后端 lessons 表已有 topic/status/created_at/updated_at 字段；`POST /api/lessons` 创建、`GET /api/lessons/{id}` 详情、`POST /api/lessons/{id}/generate` 触发生成（`source_ids=null` 时复用已落库素材）——重试无需新接口
- localStorage key `xueban_current` 当前承担完整流程续接（含 step/lessonId），是「课件找不到」问题的根源之一

## Goals / Non-Goals

**Goals:**
- 创作页与课件库页分离，常驻导航切换；历史课件可浏览、可重开预览、失败可重试
- 预览 UI 单一实现、单一入口（课件库）；创作完成跳转至课件库对应课件
- 最小改动：预览/进度等大段 UI 整体复用，不引依赖、不动流水线

**Non-Goals:**
- 不做删除、不做缩略图、不做搜索/筛选排序（列表小，按 created_at 倒序即可）
- 不做 generating 状态的实时刷新刷新轮询（列表页打开时是一次性快照；进行中的生成在创作页看进度）
- 不引入 vue-router / pinia

## Decisions

### D1：手动 pathname 路由，三分支
`App.vue` 现有 `/share` 判断扩展为三支：`/share` → 分享页（不动）；`/lessons` → 课件库；其余 → 创作页。导航切换用 `location.href` 跳转（全量刷新，POC 无所谓）。不引 vue-router：三个静态路径用 hash 都不需要，手动判断 ~10 行，比新增依赖+迁移模板划算。

### D2：列表接口一次快照
`GET /api/lessons` 返回 `{id, topic, status, created_at}` 按 created_at 倒序、上限 50 条。前端进页面拉一次；generating 的课件显示"生成中"徽标但不做轮询刷新（要刷新手动刷新页面）——进度观察属于创作页职责。

### D3：预览状态由 lessonId 驱动，入口统一
预览视图（现有 step='preview' 那段 UI）改为课件库的子状态：库页点卡片 → `location.href = '/?lesson=<id>'`，创作页 onMounted 检测 `?lesson=` 参数 → 载入该 lesson → 直接进预览。这样：
- 预览可分享/刷新/回退（URL 即状态），localStorage 的 step 续接职责随之消失，只保留「生成中刷新恢复进度」（lessonId 仍存）
- 创作页生成完成（SSE ready）→ 跳转 `/?lesson=<id>`，与库点开是同一条路，代码不重复

### D4：失败重试 = 复用 generate
课件库 failed 卡片「重新生成」按钮 → `POST /api/lessons/{id}/generate`（body 不带 source_ids，复用已落库素材）→ 跳创作页进度视图。素材被审核删光导致 failed 的场景，重试会走 runner 的自动补检索（`kg-based-material-generation` 已实现），不需要库页做任何特殊处理。

### D5：导航高亮按 pathname
header 两个链接按当前 pathname 加 active 态；`/share` 分享页不渲染导航（纯只读页保持干净）。

## Risks / Trade-offs

- [手动路由日后页面增多会膨胀] → 三页面规模下可控；超 4 个页面再引 vue-router
- [列表无分页，>50 截断] → POC 数据量小；截断时页面提示"仅显示最近 50 条"
- [`?lesson=` 与生成中流程冲突] → 创作页 onMounted 优先级：`/share` > `?lesson=` > localStorage 恢复；生成中打开 `?lesson=` 会打断 SSE——接受，POC 单老师使用

## Migration Plan

1. 后端：lessons.py 加 GET 列表（独立可发布）
2. 前端：App.vue 拆视图（创作/库/预览挂库）+ 导航
3. 无数据迁移、无破坏性 API 变更；旧 localStorage key 保留兼容（有生成中任务仍能恢复）
回滚 = 还原代码，无状态残留。

## Open Questions

- 无
