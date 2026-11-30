# Spec: teacher-workflow

## ADDED Requirements

### Requirement: 课题输入与素材确认
老师 SHALL 可输入历史课题短语并触发检索；检索结果以选题卡呈现（衬线标题、作者署名、赞数、AuthorityLevel 徽标），老师 MUST 可勾选/取消素材后触发生成，或跳过勾选由系统自动选择。

#### Scenario: 手动勾选素材
- **WHEN** 老师取消勾选某条素材并点击「开始生成」
- **THEN** 流水线仅使用被勾选的素材

#### Scenario: 自动选择
- **WHEN** 老师不做勾选直接生成
- **THEN** 系统按 AuthorityLevel ≥ 3 优先、赞数排序自动选择

### Requirement: 生成进度可见
生成期间（约 2 分钟）前端 SHALL 展示分步工序进度，每阶段完成即时勾选，避免无反馈等待。

#### Scenario: 阶段推进
- **WHEN** 流水线 Stage 2 完成、Stage 3 开始
- **THEN** 进度界面第 2 项打勾并显示计数，第 3 项进入进行中状态

### Requirement: 预览与编辑
老师 SHALL 可逐屏预览课件、对单屏重生成、直接编辑文案；编辑完成后 MUST 显式点击「确认」才可导出（确认行为被记录）。

#### Scenario: 确认后导出
- **WHEN** 老师点击「确认」并导出
- **THEN** 记录一次确认行为，产出分享链接与放映模式入口

### Requirement: 放映模式
放映模式 SHALL 为全屏翻页视图（每屏 100vh，键盘/点击翻页），从分享页或预览进入，MUST 尊重 prefers-reduced-motion。

#### Scenario: 课堂投屏
- **WHEN** 老师进入放映模式并按方向键
- **THEN** 课件在 6 屏间顺序翻页，翻转动画约 400ms（reduced-motion 时瞬时切换）

### Requirement: POC 指标人工度量
系统 SHALL 在导出时记录确认行为，供 POC 三项指标（免修改导出率、生成耗时、复用率）人工统计；MUST NOT 引入账号体系或埋点系统。

#### Scenario: 耗时统计
- **WHEN** 一份教案从创建到导出
- **THEN** created_at 与导出时间差可人工查得，无需身份信息
