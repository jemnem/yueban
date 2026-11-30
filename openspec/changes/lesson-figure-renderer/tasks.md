# 任务：课件事实屏图形渲染器


## 1. 渲染器
- [x] 1.1 `frontend/src/renderer/FigureView.vue`：props {type, data}；四分支渲染（timeline-stagger 垂直轴 / event-flow 步进条 / relation-map SVG 椭圆布局 / map-schematic 地点链）；全字段容错 + 数量截断（6/6/8/4）+ 畸形跳过
- [x] 1.2 LessonRenderer.vue 事实屏嵌入 FigureView（数据校验失败 → 不渲染）
- [x] 1.3 样式全用主题 token；scoped

## 2. 验证
- [x] 2.1 `npm run build` 绿
- [x] 2.2 截图验证四类图形：合成含四类 figure 的课件数据实测（timeline/event-flow/relation-map 含 dashed/map-schematic），各一张截图
- [x] 2.3 旧课件回归（真实 ready 课件预览正常）+ 分享页图形一致性截图
- [x] 2.4 畸形数据用例（null figure / 缺 text 条目）截图确认退化为文字屏
