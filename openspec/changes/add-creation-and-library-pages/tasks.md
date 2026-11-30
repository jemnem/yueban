# Tasks: add-creation-and-library-pages

## 1. 后端列表接口

- [x] 1.1 `backend/app/api/lessons.py` 新增 `GET /api/lessons`：返回 `{lessons: [{id, topic, status, created_at}], truncated}`，created_at 倒序上限 50

## 2. 前端路由与导航

- [x] 2.1 `App.vue` pathname 路由扩展为三支：`/share`（不动）/ `/lessons`（课件库）/ 其余（创作页）；顶部常驻导航（创作 | 课件库），active 态按 pathname，分享页不渲染导航
- [x] 2.2 创作页 onMounted 优先级调整：`/share` > `?lesson=<id>`（载入课件直接进预览）> localStorage 恢复（仅生成中进度）

## 3. 课件库页

- [x] 3.1 课件库视图：拉取列表渲染卡片（课题名/状态徽标/创建时间），按 created_at 倒序；truncated 时显示提示
- [x] 3.2 ready 卡片：点击进预览（`/?lesson=<id>`）；已导出课件提供分享链接快捷操作（调现有 export 接口幂等获取或缓存）
- [x] 3.3 failed 卡片：「重新生成」按钮 → `POST /api/lessons/{id}/generate`（不带 source_ids）→ 跳创作页进度视图；generating 卡片显示生成中徽标
- [x] 3.4 后端 `DELETE /api/lessons/{id}`：generating 拒绝（409）；级联清理 sources/generation_tasks/artifacts/llm_usage + lesson
- [x] 3.5 前端删除按钮（非 generating 卡片）：ElMessageBox 确认后删除并刷新列表；`api.ts` 加 deleteLesson

## 4. 创作页收尾

- [x] 4.1 生成完成（SSE ready）改为跳转 `/?lesson=<id>`，移除预览内联渲染（预览 UI 整段迁至课件库子状态）
- [x] 4.2 localStorage 职责收窄：仅存 lessonId 供进度恢复；预览/课件库浏览不依赖 localStorage

## 5. 验证

- [x] 5.1 手动走查：生成一个课题 → 自动落到课件库预览；刷新预览不丢；库页打开历史课件；failed 课件重试进进度页
- [x] 5.2 确认 `?lesson=` 打开、生成中刷新恢复、`/share` 页三者互不干扰
