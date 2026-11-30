# 需求：事实屏图形渲染

## ADDED Requirements

### Requirement: 四类图形渲染
LessonRenderer 事实屏 MUST 按 figure.type 渲染图形：timeline-stagger（垂直时间轴：年份节点 + 事实文本，按数据序呈现）、event-flow（横向步进 + 箭头，容忍缺 time 字段）、relation-map（中心人物 + 卫星节点 + 关系词连线，dashed 弱关系为虚线）、map-schematic（地点链 + note + 箭头指向）。渲染 MUST 只用 CSS/SVG 与项目主题 token，零外部依赖。

#### Scenario: 各类型正确渲染
- WHEN 课件 section 含四类 figure 数据
- THEN 各屏呈现对应图形且主题色/字体与绢本体系一致

### Requirement: 畸形数据退化
figure 数据缺失、类型未知、数据非对象或条目为空时，渲染器 MUST 静默退化为纯文字屏（不报错、不占位）。超长数据（nodes/steps/places 超 6、relation 节点超 8）MUST 截断；畸形条目（缺 name/text）MUST 跳过。

#### Scenario: 畸形数据不崩
- WHEN figure.data 为 null 或 steps 条目缺 text
- THEN 事实屏正常渲染文字部分，无图形无报错

### Requirement: 分享页继承
分享页（ShareViewer 复用 LessonRenderer）MUST 同样渲染图形，无需单独实现。

#### Scenario: 分享页图形一致
- WHEN 同一课件在预览与分享页打开
- THEN 图形渲染一致
