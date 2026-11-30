# Spec: lesson-library

## ADDED Requirements

### Requirement: 课件列表接口
`GET /api/lessons` SHALL 返回课件列表 `[{id, topic, status, created_at}]`，按 created_at 倒序，上限 50 条；超出 MUST 在响应中提示截断。接口无需鉴权（与现有 API 一致）。

#### Scenario: 拉取列表
- **WHEN** 老师打开课件库页
- **THEN** 展示所有历史课件卡片（课题名、状态徽标、创建时间），最新在前

#### Scenario: 超上限
- **WHEN** lessons 超过 50 条
- **THEN** 返回最近 50 条并带截断提示

### Requirement: 课件卡片与状态呈现
课件库 SHALL 以卡片呈现课件：ready 显示可预览入口与分享链接快捷操作（仅已导出的）；failed 显示失败状态与「重新生成」按钮；generating 显示生成中徽标。MUST NOT 提供删除入口。

#### Scenario: 打开课件
- **WHEN** 老师点击 ready 课件卡片
- **THEN** 进入该课件的预览视图（与创作页生成完成所见一致）

#### Scenario: 失败重试
- **WHEN** 老师对 failed 课件点击「重新生成」
- **THEN** 复用已落库素材触发流水线并进入进度视图，不重新检索（素材不足时由流水线自动补检索）

### Requirement: 课件删除
`DELETE /api/lessons/{id}` SHALL 级联删除该课件的 sources/generation_tasks/artifacts/llm_usage 记录与 lesson 本身；status 为 generating 时 MUST 拒绝删除（409）。已导出的分享页文件保留（历史链接仍可访问）。前端 SHALL 在确认对话框后执行删除，并从列表移除该卡片。

#### Scenario: 删除 ready 课件
- **WHEN** 老师对 ready 课件确认删除
- **THEN** lesson 与其关联记录被清除，列表刷新后不再出现

#### Scenario: 生成中不可删
- **WHEN** 老师对 generating 课件触发删除
- **THEN** 返回 409 与提示，数据不变

### Requirement: 预览唯一入口
课件预览 SHALL 仅从课件库进入（URL 形如 `/?lesson=<id>`），预览状态由 URL 驱动，刷新/回退 MUST 保持一致。创作页生成完成 SHALL 跳转至课件库的对应课件（同一入口）。

#### Scenario: 刷新预览
- **WHEN** 老师在预览视图刷新页面
- **THEN** 仍恢复到同一课件的预览
