"""CloudBase PG HTTP 网关客户端（PostgREST 兼容 REST）。

背景：CloudBase PG SHARED 实例不支持 TCP 直连（无 DATABASE_URL 通路），
后端经 `https://<envId>.api.tcloudbasegateway.com/v1/rdb/rest/<table>` 访问，
鉴权 `Authorization: Bearer <API Key>`（service_role：绕过 RLS，仅限后端持有）。

契约来源：CloudBase 官方 HTTP API 文档（postgresql-development-cloudbase skill
references/http-api.md）。只使用文档公开的路径与参数，不猜测未公开端点。

已知边界（设计约束，逐表迁移时必须遵守）：
- 无跨语句事务：多步写操作必须下沉为 PG RPC 函数（/v1/rdb/rest/rpc/<fn>），
  由数据库保证原子性；单行单语句操作天然原子。
- PostgREST 过滤语法：eq./neq./gt./gte./lt./lte./like./in.(...) 等，
  与 SQLAlchemy 表达式不是一一对应，复杂组合查询走视图/RPC。
"""
import httpx

from ..config import settings


class CloudbasePgError(RuntimeError):
    """网关返回非 2xx 或配置缺失。status_code 供上层映射限流(429)/权限(401/403)错误。"""

    def __init__(self, message: str, status_code: int = 0):
        super().__init__(message)
        self.status_code = status_code


_client: httpx.Client | None = None
_http_timeout: float = 15.0


def set_timeout(seconds: float) -> None:
    """调整网关 HTTP 超时（批量写入/大数据量场景调大；已有客户端会重建）。"""
    global _client, _http_timeout
    _http_timeout = seconds
    if _client is not None:
        _client.close()
        _client = None


def _http() -> httpx.Client:
    global _client
    if _client is None:
        _client = httpx.Client(timeout=_http_timeout)
    return _client


def _request(
    method: str,
    path: str,
    *,
    params: dict[str, str] | None = None,
    json: list | dict | None = None,
    prefer: str | None = None,
) -> httpx.Response:
    if not settings.cloudbase_env_id or not settings.cloudbase_api_key:
        raise CloudbasePgError("缺少 CLOUDBASE_ENV_ID / CLOUDBASE_API_KEY 配置（backend/.env）")
    headers = {
        "Authorization": f"Bearer {settings.cloudbase_api_key}",
        "Content-Type": "application/json",
    }
    if prefer:
        headers["Prefer"] = prefer
    url = f"{settings.cloudbase_rdb_base_url}/{path}"
    resp = _http().request(method, url, params=params, json=json, headers=headers)
    if resp.status_code >= 400:
        raise CloudbasePgError(
            f"{method} {path} -> HTTP {resp.status_code}: {resp.text[:300]}",
            resp.status_code,
        )
    return resp


def _filters(filters: dict[str, str] | None) -> dict[str, str]:
    params: dict[str, str] = dict(filters or {})
    return params


def select(
    table: str,
    *,
    filters: dict[str, str] | None = None,
    columns: str = "*",
    order: str | None = None,
    limit: int | None = None,
) -> list[dict]:
    """查询行。filters 值用 PostgREST 操作符（如 {"key": "eq.foo"}）。"""
    params = _filters(filters)
    params["select"] = columns
    if order:
        params["order"] = order
    if limit is not None:
        params["limit"] = str(limit)
    resp = _request("GET", table, params=params)
    if resp.status_code == 200:
        data = resp.json()
        return data if isinstance(data, list) else [data]
    return []


def insert(table: str, rows: list[dict]) -> list[dict]:
    """插入行，回传服务端生成的完整行（含默认值列）。"""
    resp = _request("POST", table, json=rows, prefer="return=representation")
    if resp.status_code in (200, 201):
        data = resp.json()
        return data if isinstance(data, list) else [data]
    return []


def update(table: str, *, filters: dict[str, str], payload: dict) -> list[dict]:
    """按过滤条件更新，回传更新后的行（representation）。"""
    resp = _request(
        "PATCH", table, params=_filters(filters), json=payload, prefer="return=representation"
    )
    if resp.status_code == 200:
        data = resp.json()
        return data if isinstance(data, list) else [data]
    return []


def delete(table: str, *, filters: dict[str, str]) -> int:
    """按过滤条件删除，返回删除行数（Prefer: return=representation 计数）。"""
    resp = _request(
        "DELETE", table, params=_filters(filters), prefer="return=representation"
    )
    if resp.status_code == 200:
        data = resp.json()
        return len(data) if isinstance(data, list) else (1 if data else 0)
    return 0


def rpc(fn: str, args: dict | None = None):
    """调用 PG 函数（POST /v1/rdb/rest/rpc/<fn>）。

    多步写/原子操作（占坑防重放、计数自增、幂等绑定等）一律下沉为
    数据库函数，由单语句保证原子性——REST 无跨语句事务，不得在网关层拼装。
    返回 JSON 结果：标量（ RETURNS boolean/int/void → null）或行集。
    """
    resp = _request("POST", f"rpc/{fn}", json=args or {})
    if resp.status_code in (200, 201) and resp.content:
        return resp.json()
    return None
