# zhihu-oauth · 知乎 OAuth 登录与身份合并（P1）

## ADDED Requirements

### Requirement: 渐进式登录（登录不是游玩门票）
登录 SHALL 为增益而非门槛：匿名玩家全功能游玩（P0 能力），登录仅在玩家主动点击入口或需要"云存档/跨设备"时发起。登录收益 MUST 明示（云存档、结局卡收藏、关注议题），授权弹窗 MUST 说明最小权限范围与"不发布内容、不做训练"承诺。

#### Scenario: 未登录不阻塞任何功能
- **WHEN** OAuth 应用尚未批准或玩家拒绝登录
- **THEN** 卡片墙、游玩、结局页、"我的"（匿名态）全部可用，无功能降级

#### Scenario: 授权页合规告知
- **WHEN** 玩家点击「知乎登录」
- **THEN** 弹窗列出权限范围（公开信息、收藏夹列表用于推荐）、用途说明与"不做训练"承诺，且提供"暂不登录"退出路径

### Requirement: OAuth 授权流（code 换 token 在服务端）
系统 SHALL 按 OAuth 2.0 授权码流程接入：`/api/oauth/start` 生成 state 并 302 跳转知乎授权页（app_id + 固定回调域名）；知乎确认后回调 `/api/oauth/callback?code&state`；服务端校验 state、以 code 换 token、获取 zhihu_user_id，签发门户会话。`app_key`/`app_secret` MUST 仅存在于服务端环境变量（云函数层），MUST NOT 出现在任何前端产物或响应中。

#### Scenario: 授权码换发会话
- **WHEN** 玩家在知乎侧确认授权，知乎回调携带有效 code 与 state
- **THEN** 服务端换 token 成功、取得 zhihu_user_id、创建门户会话，前端原位切换登录态

#### Scenario: state 校验防 CSRF
- **WHEN** 回调携带的 state 与发起时不匹配或缺失
- **THEN** 回调被拒绝，返回错误页，不签发会话

#### Scenario: 密钥不泄漏
- **WHEN** 检查门户前端构建产物与所有 API 响应
- **THEN** 不含 app_key/app_secret/client 凭证

### Requirement: 匿名身份绑定与进度合并
首次登录成功时，系统 SHALL 将当前匿名 uuid 与 zhihu_user_id 绑定（`user_identities` 表，一个知乎 ID 可绑多个设备 uuid）。绑定后该玩家后续对局与进度以 zhihu_user_id 为主键归属；既有匿名进度 SHALL 在"我的"页显示为已合并。历史 play_sessions 行不回填，报表按 user_key 归并。

#### Scenario: 换设备合并进度
- **WHEN** 玩家在设备 A 匿名玩到第 3 幕，用知乎登录；随后在设备 B 登录同一知乎账号
- **THEN** 设备 B 打开该包显示云端进度（第 3 幕），设备 B 的新 uuid 与同一 zhihu_user_id 绑定

#### Scenario: 绑定后新数据归属
- **WHEN** 已绑定玩家完局一局
- **THEN** 新 play_sessions 行的 user_id 为 zhihu_user_id 派生键，看板归并到同一玩家

### Requirement: 门户会话独立于管理端会话
门户玩家会话与管理端 AdminSession SHALL 为不同会话域（kind 字段区分），玩家会话 MUST NOT 能调用管理端 API，管理员凭证 MUST NOT 能通过门户会话校验反向通过管理端墙。

#### Scenario: 会话域隔离
- **WHEN** 持门户玩家会话 token 请求 `/api/lessons`
- **THEN** 返回 401（玩家 token 不被管理墙接受）

#### Scenario: 登出
- **WHEN** 玩家在"我的"页执行退出
- **THEN** 门户会话服务端撤销，本机 uuid 保留（匿名进度不丢）
