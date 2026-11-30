# Spec: teacher-workflow

## MODIFIED Requirements

### Requirement: 课题输入与素材确认
老师 SHALL 可输入历史课题短语并触发检索；检索结果以选题卡呈现（衬线标题、作者署名、赞数、AuthorityLevel 徽标），老师 MUST 可勾选/取消素材后触发生成，或跳过勾选由系统自动选择。此流程位于「创作」页面（顶部导航入口），与课件库页并列；创作页生成的课件完成后 SHALL 跳转至课件库对应课件的预览。

#### Scenario: 手动勾选素材
- **WHEN** 老师取消勾选某条素材并点击「开始生成」
- **THEN** 流水线仅使用被勾选的素材

#### Scenario: 自动选择
- **WHEN** 老师不做勾选直接生成
- **THEN** 系统按 AuthorityLevel ≥ 3 优先、赞数排序自动选择

#### Scenario: 生成完成去向
- **WHEN** 流水线全部阶段通过（SSE ready）
- **THEN** 创作页跳转至 `/?lesson=<id>` 预览该课件（与课件库点开入口一致）

### Requirement: 生成进度可见
生成期间（约 2 分钟）前端 SHALL 展示分步工序进度，每阶段完成即时勾选，避免无反馈等待。进度状态 SHALL 随刷新恢复（localStorage 记录进行中的 lessonId）；已进入预览/课件库浏览的流程 MUST NOT 依赖 localStorage 续接（URL 驱动）。

#### Scenario: 阶段推进
- **WHEN** 流水线 Stage 2 完成、Stage 3 开始
- **THEN** 进度界面第 2 项打勾并显示计数，第 3 项进入进行中状态

#### Scenario: 生成中刷新
- **WHEN** 老师在进度视图刷新页面且任务仍在运行
- **THEN** 恢复进度视图并继续接收 SSE

## REMOVED Requirements

### Requirement: 预览与编辑
**Reason**: 老师实际使用中不做单屏修改，目录/单屏编辑/重生成 UI 增加噪音；POC 简化为整课预览
**Migration**: 预览入口由 lesson-library 的「预览唯一入口」承接

### Requirement: 放映模式
**Reason**: 工具端预览页不提供放映/导出操作；放映入口仅保留在分享页（分享页原有能力不变）
**Migration**: 分享页 `▶ 开始放映` 与 Esc 退出维持原状

## ADDED Requirements

### Requirement: 课件预览
课件预览 SHALL 仅从课件库进入（URL 形如 `/?lesson=<id>`），整课逐屏纯渲染浏览，页面上不提供导出/放映/编辑等操作（老师要新课题时通过顶部导航「创作」进入）。

#### Scenario: 预览纯渲染
- **WHEN** 老师从课件库点开 ready 课件
- **THEN** 全屏逐屏浏览课件内容，页面无操作按钮

