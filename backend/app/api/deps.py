"""认证依赖：Bearer 会话 token。kind 区分会话域——admin=管理端 / portal=玩家门户，互斥校验：
玩家 token 不被管理墙接受（spec: zhihu-oauth 会话域隔离），管理 token 也不通过门户校验。
另含进度身份键解析（resolve_user_key，spec: add-account-profile-progress D2）：portal 会话
派生键 cb:<外部ID> 为登录用户唯一进度身份，匿名回落 x-user-key。"""
from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from ..config import settings
from ..db import SessionLocal
from ..models import AdminSession, utcnow

bearer = HTTPBearer(auto_error=False)

_UNAUTHORIZED = HTTPException(status.HTTP_401_UNAUTHORIZED, "需要管理端凭证")


def _session_ok(token: str, kind: str) -> bool:
    """token 有效且属于 kind 域。按 db_driver 分发（cloudbase 走 REST）。"""
    if settings.db_driver == "cloudbase":
        from ..storage_cb import sessions as cb_sessions
        return cb_sessions.session_valid(token, kind)
    with SessionLocal() as s:
        row = s.get(AdminSession, token)
        # timestamptz 取回 aware UTC，与 utcnow()（aware）直接比较
        return bool(row) and row.kind == kind and row.expires_at > utcnow()


def _require_kind(c: HTTPAuthorizationCredentials | None, kind: str, exc: HTTPException) -> None:
    if not c or not _session_ok(c.credentials, kind):
        raise exc


def require_admin(c: HTTPAuthorizationCredentials | None = Depends(bearer)) -> None:
    _require_kind(c, "admin", _UNAUTHORIZED)


def require_portal_user(c: HTTPAuthorizationCredentials | None = Depends(bearer)) -> None:
    _require_kind(c, "portal", HTTPException(status.HTTP_401_UNAUTHORIZED, "需要门户会话"))


def portal_user_key(c: HTTPAuthorizationCredentials | None = Depends(bearer)) -> str:
    """门户会话 → 派生键（profile/me 端点用）：无有效会话或会话行无外部ID → 401（fail closed）。
    external_id 为空的旧会话行（本变更前签发）同样 401，前端重新登录即可。"""
    if not c:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "需要门户会话")
    token = c.credentials
    if settings.db_driver == "cloudbase":
        from ..storage_cb import sessions as cb_sessions
        ext = cb_sessions.portal_external_id(token)
        if ext:
            return derive_user_key(ext)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "需要门户会话")
    with SessionLocal() as s:
        row = s.get(AdminSession, token)
        if (row and row.kind == "portal" and row.expires_at > utcnow()
                and row.external_id):
            return derive_user_key(row.external_id)
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "需要门户会话")


def derive_user_key(external_id: str) -> str:
    """派生进度键（design D1）：同一外部ID跨设备跨会话恒定。"""
    return f"cb:{external_id}"


def resolve_user_key(
    x_user_key: str = Header(default=""),
    c: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> str:
    """进度身份键解析（design D2）：有效 portal 会话且会话行含外部ID → 派生键；
    否则原样返回 x-user-key（匿名请求零变化；解析失败一律回落，公开端点不被伪造 Bearer 打断）。"""
    user_key, _is_member = resolve_auth_state(x_user_key, c)
    return user_key


def resolve_auth_state(
    x_user_key: str = Header(default=""),
    c: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> tuple[str, bool]:
    """进度键 + 是否登录会话（spec: add-anon-trial-entitlement D2，体验卷权益判定用）。
    Bearer 为有效 portal 会话（且会话行含外部ID）→ (派生键, True)；
    无/伪造/无效 Bearer 一律按匿名处理 → (x-user-key 原样, False)——fail closed，不可绕过。"""
    if not c:
        return x_user_key, False
    token = c.credentials
    if settings.db_driver == "cloudbase":
        from ..storage_cb import sessions as cb_sessions
        ext = cb_sessions.portal_external_id(token)
        return (derive_user_key(ext), True) if ext else (x_user_key, False)
    with SessionLocal() as s:
        row = s.get(AdminSession, token)
        if (row and row.kind == "portal" and row.expires_at > utcnow()
                and row.external_id):
            return derive_user_key(row.external_id), True
    return x_user_key, False
