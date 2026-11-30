# public-catalog · 公开目录与游玩数据 API

## ADDED Requirements

### Requirement: 上架状态管理
系统 SHALL 以 `is_published`（与 `published_at`）作为玩家侧可见性开关，与 `script_status`（主编审核）正交。玩家可见的充分必要条件为 `is_published=true AND script_status=ready`。管理端课件库 SHALL 提供上架/下架操作。

#### Scenario: 审核通过但未上架
- **WHEN** 课题 `script_status=ready` 且 `is_published=false`，匿名请求 `GET /api/catalog`
- **THEN** 响应不含该课题；管理端课件库该行显示"未上架"并可执行上架

#### Scenario: 上架后进目录
- **WHEN** 管理员在课件库对 ready 课题执行上架
- **THEN** `is_published` 置真、`published_at` 写入，`GET /api/catalog` 随即返回该包卡片数据

#### Scenario: 下架即时生效
- **WHEN** 已上架课题被管理员下架，随后匿名请求其目录项或游玩数据
- **THEN** `GET /api/catalog` 不再返回该包，`GET /api/play/{lesson_id}` 返回 404

### Requirement: 公开目录端点
`GET /api/catalog` SHALL 为公开端点（不挂管理端登录墙），仅返回已上架包的卡片墙字段：题名、时代、钩子语、题材/时长/锁门密度标签、四折可用性标识。响应 MUST NOT 含内部字段（review_marks、prompt 版本、生成状态等）。

#### Scenario: 匿名拉取目录
- **WHEN** 无凭证请求 `GET /api/catalog`
- **THEN** 返回 200 与已上架包列表，每项仅含展示字段，不含任何内部字段

### Requirement: 游玩数据投影端点
`GET /api/play/{lesson_id}` SHALL 为公开端点，按玩家视角返回四折投影：折一剧本杀数据经白名单裁剪（剔除史实标记与内部字段）；折二复盘数据、折三沙盘、折四案卷与证据卡仅在该 user_key 存在完局 play_sessions 记录时下发。未上架或不存在 → 404。

#### Scenario: 未完局请求深折数据被拒
- **WHEN** 未完局的匿名玩家请求 `GET /api/play/{id}`，检查响应
- **THEN** 折一数据可用（白名单投影），响应中不含 sandbox/inquiry/content 数据体

#### Scenario: 完局后深折数据下发
- **WHEN** 该匿名 uuid 已有该包完局记录，请求 `GET /api/play/{id}`
- **THEN** 响应包含复盘揭示数据、沙盘 JSON、案卷 content_json 与证据卡 inquiry_json

#### Scenario: 白名单构造防剧透
- **WHEN** 对任意状态（完局与否）的 `GET /api/play/{id}` 响应做字段断言
- **THEN** 响应折一部分不含 `plausible`、`review_marks`、暗旗计数等内部字段

### Requirement: 门户会话与登录墙边界
公开端点集合 SHALL 固定为：`/api/catalog`、`/api/play/*`、`/api/stats/session`、`/api/oauth/*`、旧分享读端点；其余管理端点维持登录墙。新公开端点 MUST 与既有登录墙共存且不改管理端鉴权行为。

#### Scenario: 管理端鉴权不受影响
- **WHEN** 门户上线后，无凭证请求 `/api/lessons`、`/api/settings`、`/api/stats/dashboard`
- **THEN** 依然返回 401，行为与门户上线前一致
