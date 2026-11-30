# 剧本杀上架与玩家门户 · 使用说明

> 适用版本：V0.1（数据期）。上架入口位于管理端「课件库」。

## 一、上架前必读

玩家能否看到一包剧本杀，由两个条件共同决定（**缺一不可**）：

| 条件 | 说明 | 在哪看 |
| --- | --- | --- |
| 剧本杀过审 | `script_status = ready` | 课件库状态列 / 剧本杀页 |
| 管理端上架 | `is_published = true` | 课件库操作列「上架」按钮 |

- 未过审的包点「上架」会报错：`剧本杀未过审（script_status≠ready），不可上架`。
- **下架即时生效**：玩家目录与游玩数据接口同时 404，无需通知玩家。
- 删除课件会同时从玩家侧消失（无下架步骤，直接生效）。

## 二、上架 / 下架操作

1. 进入 **课件库**，找到剧本杀状态为「ready」的课件行。
2. 操作列点 **上架** → 该行出现「免费（数据期）」标识，玩家门户即刻可见。
3. 下架：同位置点 **下架** → 标识消失，门户即时不可见。

## 三、权益（V0.1 数据期）

- 所有上架包对玩家**隐式免费**，不出现任何付费拦截。
- 课件库中已上架包显示 **免费（数据期）** 标识。
- 数据库已建 `entitlements` 表（user_key × lesson_id × source），V0.2 支付接入时只需改后端放行判定（`backend/app/api/play.py` 的 `_check_entitlement`），门户与管理端零重构。

## 四、玩家门户（web）

- 独立前端：仓库顶层 `portal/`（与 `frontend/` 管理端、`backend/` 平级）。
- 玩家可见性 = 上架 + 过审；深折（揭底/沙盘/导读）由服务端按**完局记录**裁剪下发，前端置灰只是兜底。
- 知乎 OAuth 登录为 P1 功能位：配置中心补齐 `zhihu_oauth_app_id / app_key / redirect_uri` 后开放；未配置时门户登录按钮提示「OAuth 申请中」。
- 埋点：门户游玩自动以 `channel=web` 上报（与管理端 `admin` 区分），统计页可直接看完局率 / 弃坑节点分布。

## 五、相关接口（自检用）

```bash
# 玩家目录（匿名可达）
curl http://localhost:8000/api/catalog

# 游玩投影（x-user-key 为玩家匿名 uuid）
curl -H "x-user-key: <uuid>" http://localhost:8000/api/play/<lesson_id>

# 上架/下架（需管理端会话）
curl -X PATCH -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{"is_published": true}' \
  http://localhost:8000/api/lessons/<lesson_id>/publish
```
