"""认证依赖：Bearer 会话 token。kind 区分会话域——admin=管理端 / portal=玩家门户，互斥校验：
玩家 token 不被管理墙接受（spec: zhihu-oauth 会话域隔离），管理 token 也不通过门户校验。"""
from fastapi import Depends, HTTPException, status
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
