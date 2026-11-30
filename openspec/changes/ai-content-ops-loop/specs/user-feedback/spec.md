# user-feedback

## ADDED Requirements

### Requirement: 用户可提交局后反馈
Portal 端在内容结束页（剧本/沙盘/探究结算卡片处）SHOULD 展示反馈组件，用户可提交 1-5 星评分和不超过 200 字的自由文字建议。提交接口 SHALL 为公开接口（无需管理员身份），匿名用户标识（X-User-Key）可选携带。

#### Scenario: 成功提交反馈
- **WHEN** 用户在某课题结束页选择 4 星并填写"想要更多宋朝题材"，点击提交
- **THEN** 系统 写入 user_feedback 表（lesson_id、user_key、rating=4、comment），返回成功

#### Scenario: 同一用户对同一课题重复提交
- **WHEN** 同一 user_key 对同一 lesson_id 再次提交反馈
- **THEN** 系统 拒绝写入（幂等），返回"已提交过反馈"

#### Scenario: 非法输入静默丢弃
- **WHEN** 提交请求缺少 lesson_id、rating 超出 1-5、comment 超过 200 字或字段类型错误
- **THEN** 系统 不写入、不报错（与 stats beacon 同策略静默丢弃），返回 2xx

### Requirement: 管理端可查看反馈
管理端 SHALL 能查看反馈列表（按课题聚合条数与平均分，可展开查看原文），供洞察与人工参考。

#### Scenario: 管理员查看反馈概览
- **WHEN** 管理员在运营中心打开反馈面板
- **THEN** 系统 按课题返回反馈条数、平均星级与最近评论原文
