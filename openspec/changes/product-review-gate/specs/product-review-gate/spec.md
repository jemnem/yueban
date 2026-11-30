# product-review-gate

## ADDED Requirements

### Requirement: 四类产物统一审核状态机
导读、沙盘、剧本杀、深度探究四类产物 SHALL 使用统一审核状态机（draft → generating → pending_review → approved；approved 可**撤回**回 draft、可对 approved 直接发起**带意见重生成**），复用各产物既有 status 列的值域扩展。任何产物生成完成 SHALL 进入 pending_review，不得跳过人工审核直接对用户可见。审核操作 SHALL 内嵌在产物自身的页面与入口上（每个产物按其状态展示可用操作），聚合视图仅为可选快捷入口，而非唯一路径。

#### Scenario: 新生成产物进入待审核
- **WHEN** 任一产物的生成管线执行完成
- **THEN** 该产物状态变为 pending_review，用户端不可见，管理端审核队列出现该产物

#### Scenario: 存量数据回填
- **WHEN** 迁移脚本对存量课题执行
- **THEN** 既有 ready 状态的产物被映射为 approved，行为与升级前一致

### Requirement: 已通过产物可撤回与恢复
管理员可对 approved 产物执行**撤回**（状态回 draft）：内容保留在正式列但立即对用户不可见；可对已撤回产物执行**恢复**（回到 approved，重新对用户可见）。撤回与恢复 SHALL 即时生效且不改动正式内容。

#### Scenario: 撤回已通过产物
- **WHEN** 管理员对某 approved 产物点击"撤回"
- **THEN** 产物状态变为 draft，用户端立即不可见（刷新后 404），正式内容保留

#### Scenario: 恢复已撤回产物
- **WHEN** 管理员对已撤回产物点击"恢复发布"
- **THEN** 产物状态回到 approved，用户端重新可见

### Requirement: 已通过产物可发起带意见重生成
管理员可对 approved 产物直接发起**驳回重生成**（填写意见）：系统 SHALL 生成全新草稿进入待审核；重生成与审核期间旧版 SHALL 保持对用户可见可玩，直至新草稿通过审核原子替换。同产物同时 SHALL 只允许一个在途草稿。

#### Scenario: 对已通过产物发起带意见重生成
- **WHEN** 管理员对某 approved 产物填写意见并发起"驳回重生成"
- **THEN** 系统创建在途草稿（生成中），旧版保持对用户可见可玩

#### Scenario: 新版通过后旧版替换
- **WHEN** 该重生成草稿被管理员审核通过
- **THEN** 草稿原子切换为正式内容，旧版本被替换

### Requirement: AI 审核意见仅在草稿审核时显示
AI 产出的审核意见（gate_issues / review_marks）SHALL 仅在草稿预览（pending_review）时展示，作为审核者定夺参考；approved 正式版 SHALL NOT 展示此类警示（人工通过即定夺担责）。

#### Scenario: 正式版不显示 AI 意见
- **WHEN** 管理员查看 approved 正式版内容
- **THEN** 界面不展示 AI 审核意见警示

#### Scenario: 草稿预览显示 AI 意见
- **WHEN** 管理员预览 pending_review 草稿且该草稿携带 gate_issues
- **THEN** 界面醒目展示 AI 审核意见供定夺

### Requirement: 重生成产生全新草稿而非改动正式内容
任何重生成 SHALL 不改动已生成的正式内容，而是以意见为 feedback 调用对应生成管线产出**全新草稿**，落草稿暂存（content_drafts）。重生成 SHALL 支持两种发起方式：① 对 pending_review 草稿驳回（意见回喂）；② 对 approved 正式版直接发起（带意见）。系统 SHALL 不提供四类产物的自由文本编辑，管理端仅提供只读预览（可切换正式版/草稿版）。

#### Scenario: AI 优化生成全新草稿
- **WHEN** 某已上架（approved）产物被采纳的内容优化洞察触发重生成
- **THEN** 系统生成一份全新草稿进入待审核，正式内容状态与内容纹丝不动

#### Scenario: 人工驳回草稿带意见重生成
- **WHEN** 管理员预览某草稿后驳回并填写"开场太长，压缩到三段内"
- **THEN** 该草稿标记 rejected 并记录意见，系统以该意见为 feedback 触发新的草稿生成

### Requirement: 已上线内容不被 AI 流程触及
已 approved 的正式内容 SHALL 保持可玩，直至其替换草稿被人工审核通过后原子切换。草稿被驳回 SHALL 不影响正式内容；重生成失败 SHALL 不影响正式内容。系统 SHALL 不存在"驳回正式内容"的操作。

#### Scenario: 重生成期间正式版可玩
- **WHEN** 某已上架产物存在生成中的新草稿
- **THEN** 用户端继续可玩正式版本，无任何感知

#### Scenario: 草稿失败或被驳回不影响正式版
- **WHEN** 某产物的重生成草稿任务失败或被管理员驳回
- **THEN** 正式版本保持 approved 状态继续可用，管理端显示草稿状态与重试入口

### Requirement: 课题级上架与产物级可见
上架 SHALL 为课题级单一按钮：无任何产物 approved 时按钮 SHALL 置灰不可点，至少一个产物 approved 即可上架。上架后用户侧 SHALL 仅见通过审核的产物；某产物未通过审核 SHALL NOT 阻止同课题其他已通过产物的可见与可玩。课题列表（首页进度墙/目录）的列出条件 SHALL 放宽为"课题已发布且至少一个产物 approved"，而非要求剧本杀通过。

#### Scenario: 导读通过而剧本杀未通过时可上架
- **WHEN** 课题导读产物 approved、剧本杀处于 pending_review，管理员点击上架
- **THEN** 上架成功，用户可访问该课题的导读，剧本杀入口不可用，且课题出现在列表中

#### Scenario: 无任何产物通过时上架置灰
- **WHEN** 课题所有产物均处于 pending_review 或驳回状态
- **THEN** 上架按钮置灰不可点击

#### Scenario: 剧本杀重生成不影响其他产物
- **WHEN** 已发布课题的剧本杀存在待审核草稿
- **THEN** 该课题的导读/沙盘/探究（若 approved）继续可玩

### Requirement: 在玩会话连续性
Portal 对产物数据 SHALL 在进入时一次性加载（无客户端内容缓存）。产物在进行中的会话期间产生任何草稿流转（重生成/驳回/切换）时，当前进行中的局 SHALL 不中断；刷新或重新进入时服务端闸门 SHALL 即时生效。

#### Scenario: 会话中产生新草稿
- **WHEN** 用户正在游玩的产物被触发重生成或草稿被驳回
- **THEN** 当前局继续正常进行至结束

#### Scenario: 流转后重新加载
- **WHEN** 用户在上述流转发生后刷新页面或重新进入
- **THEN** 服务端按正式内容当前状态返回，用户可继续访问 approved 的产物
