# 设计：课件事实屏图形渲染器

## Context

figure 数据契约由后端 `roles.FIG_SCHEMAS` 定义（生成侧）：timeline-stagger `{nodes:[{year,text}]}`、event-flow `{steps:[{time?,text}]}`（起因/结果变体不写 time 或写因果标记，渲染器须容忍缺 time）、relation-map `{center:{name,role},nodes:[{name,relation,dashed}]}`、map-schematic `{places:[{name,note,arrow}]}`。前端从未消费。

## Goals / Non-Goals

- Goals：四类图形可渲染、绢本风、畸形数据不崩、旧课件自动受益
- Non-Goals：不做交互式图形（拖拽/缩放——沙盘另有体系）；不做地图真实地理投影（map-schematic 本就是示意序）；不新增图形类型

## Decisions

### D1：单组件分发
`FigureView.vue` 接收 `type` + `data`，内部 v-if 四分支。LessonRenderer 在事实行下方嵌入。props 校验失败（类型未知/数据非对象/数组空）→ 渲染 null（文字屏兜底）。

### D2：各类型视觉映射（全部纯 CSS/SVG，主题 token 化）
- **timeline-stagger**：垂直时间轴——左轴 + 年份节点（--primary 圆点）+ 事实文本；年份排序由生成侧保证，渲染器不重排（忠实数据）
- **event-flow**：横向步进条（≤6 步）——步骤块 + 箭头连接符（→）；steps >6 截断显示前 6（防御）；无 time 字段时只显示 text
- **relation-map**：SVG 力导向简化版——中心圆（--primary 填充 + role 小字）+ 卫星节点环绕（椭圆布局）+ 连线（dashed=true 用虚线 + 关系词标在线中点）；节点 ≤8，超出截断
- **map-schematic**：横向地点链（地名块 + note 小字 + arrow 箭头指向下一地点）；places ≤4
- 节点/条目数量守卫：全类型对超长数据截断（防御 LLM 超发），畸形条目（缺 name/text）跳过

### D3：尺寸与响应式
图形容器 max-width 与 .wrap 一致；relation-map SVG viewBox 自适应（<900px 高度压缩）；移动端单列堆叠。

## Risks / Trade-offs

- SVG 关系图布局为固定椭圆（非力导向），节点多时可能拥挤 → 截断 + 可接受（KG 投影典型 4-6 节点）
- 生成侧数据质量参差（LLM 填参）→ 渲染器全字段容错，缺字段跳过不崩

## Migration Plan

纯前端新增，随 build 生效；旧课件（figure 数据已在库）立即受益。

## Open Questions

（无）
