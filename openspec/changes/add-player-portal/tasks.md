# add-player-portal · 任务清单

> 阶段标注：P0 = 匿名门户（本变更核心，无外部依赖）；P1 = OAuth（依赖知乎应用批准 + 线上回调域名）。
> 依赖顺序：后端先行（1-4）→ 渲染层提取（5）→ 门户 SPA（6-8）→ 冒烟与收尾（9）→ P1（10）。

## 1. 数据模型与上架链路（后端）

- [x] 1.1 `models.py`：Lesson 加 `is_published`(bool) / `published_at`(str) 两列；建 `UserIdentity`、`Entitlement` 表；`AdminSession` 加 `kind` 列（admin/portal，默认 admin）
- [x] 1.2 `deps.py`：`require_admin` 校验 kind=admin；新增 `require_portal_user` 校验 kind=portal，两者互斥
- [x] 1.3 管理端 API：课件库行内"上架/下架"（PATCH is_published，校验 script_status=ready 才允许上架）+ 列表返回 is_published
- [x] 1.4 pytest：上架/下架状态机（ready+上架可见、未上架不可见、下架即时 404）、会话 kind 互斥、entitlements 建表迁移；现有测试全绿

## 2. 公开目录与游玩投影 API（后端）

- [x] 2.1 `api/catalog.py`：`GET /api/catalog` 公开端点——已上架包卡片墙字段（题名/时代/钩子/题材/时长/锁门密度/四折可用性），白名单构造响应
- [x] 2.2 `api/play.py`：`GET /api/play/{lesson_id}` 公开端点——折一剧本杀白名单投影（剔除 plausible/review_marks/内部字段），按 user_key 完局 play_sessions 记录动态决定是否下发折二/三/四数据（服务端裁剪）
- [x] 2.3 pytest：catalog 不含内部字段；play 投影字段断言（响应不含 plausible/review_marks）；未完局不下发 sandbox/inquiry/content；完局后全下发；未上架 404；无凭证可达（公开）
- [x] 2.4 登录墙回归：确认 `/api/catalog`、`/api/play/*` 匿名 200/404，`/api/lessons`、`/api/settings`、`/api/stats/dashboard` 匿名仍 401

## 3. 权益校验（后端）

- [x] 3.1 `entitlements` 校验逻辑："上架包默认免费，行存在按行"，接入 play 投影端点的放行判定；管理端课件库显示"免费（数据期）"标识
- [x] 3.2 pytest：无行放行、有行优先、行数据不泄漏到公开响应

## 4. OAuth 端点骨架（后端，P1 功能位）

- [x] 4.1 `api/oauth.py`：`GET /api/oauth/start`（state 生成+302 跳知乎 authorize，app_id/回调域名从配置中心读）+ `GET /api/oauth/callback`（state 校验、code 换 token、取 zhihu_user_id、uuid 绑定 user_identities、签发 kind=portal 会话）+ `POST /api/oauth/logout`
- [x] 4.2 配置中心加 `zhihu_oauth_app_id`/`zhihu_oauth_app_key`/`zhihu_oauth_redirect_uri` 三项（进白名单，密钥类加密落库）
- [x] 4.3 pytest：state 不匹配拒绝；模拟换 token 成功签发 portal 会话；portal 会话不能过管理墙；绑定后新会话 user 归属 zhihu_user_id

## 5. 渲染层提取（前端，admin 保持全绿）

- [x] 5.1 把 Script 状态机/`evalRule`/主题 resolver、SandboxBoard、LessonRenderer、InquiryBoard、beacon.ts 提取到 `frontend/src/shared/`（admin 改 import 指向 shared）
- [x] 5.2 admin `npm run build` 全绿 + 现有页面冒烟（提取零回归证明）

## 6. Portal SPA 骨架（前端，P0）

- [x] 6.1 建仓库顶层独立 `portal/` 目录（独立 package.json/vite 构建，alias `@shared` → `../frontend/src/shared`）：路由 /（卡片墙）→ /pkg/{id}（四折卷宗）→ /play/{id}（竖屏游玩）→ /end（结局页）→ /me（我的），移动优先 + PC 断点
- [x] 6.2 卡片墙页：拉 /api/catalog 渲染卡片（题名/时代/钩子/标签/免费标），微局入口占位
- [x] 6.3 四折卷宗详情页：折一入局可点；折二/三/四锁定态（按服务端投影判定，不前端猜测）；开卷按需拉数据
- [x] 6.4 竖屏游玩页：shared 引擎 + 移动壳（笺条大按钮、选后朱批代价反馈、时间轴只点已过节点），完局解锁折二三四
- [x] 6.5 结局页：题跋结局卡 + 真实历史对照 + 三钩子位（知乎登录/添加桌面/分享，后两者占位 toast）+ 重开入口
- [x] 6.6 "我的"页：匿名 uuid 态 + 本机进度 + 登录收益说明 + 登录按钮（P0 点击提示"OAuth 申请中"）；登录态 UI 就绪（P1 激活）
- [x] 6.7 埋点接入：channel=web，开局/每步决策/完局/弃坑/分享点击全链路进 play_sessions；页脚匿名采集隐私说明

## 7. 验证与收尾（P0）

- [x] 7.1 前端双构建绿（portal build + admin build），pytest 全绿
- [x] 7.2 端到端冒烟（浏览器）：匿名 首页→详情→玩到结局→解锁折三沙盘→看板 channel=web 出现该局；管理端下架后门户 404
- [x] 7.3 剧透审计：游玩请求响应断言不含 plausible/review_marks（自动化测试覆盖 + 手工抽查）

## 8. P1 OAuth 激活（外部依赖就绪后）

- [ ] 8.1 CloudBase 部署拿到线上固定域名（若未部署，先独立完成静态托管最小部署）
- [ ] 8.2 知乎开放平台创建 OAuth 应用（个人中心直建或邮件申请，回调域名填线上），等待批准
- [ ] 8.3 批准后配置中心填 app_id/app_key/redirect_uri，"我的"页登录按钮激活，真实走通授权→绑定合并→云存档
- [ ] 8.4 合规检查：授权弹窗最小范围/用途/不做训练文案；隐私说明更新

## 9. 文档

- [x] 9.1 管理端使用说明补"上架/下架"；门户 README（双构建启动方式、渠道埋点说明）
