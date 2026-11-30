"""认证依赖：Bearer 会话 token。kind 区分会话域——admin=管理端 / portal=玩家门户，互斥校验：
玩家 token 不被管理墙接受（spec: zhihu-oauth 会话域隔离），管理 token 也不通过门户校验。"""
from datetime import datetime, timezone

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from ..db import SessionLocal
from ..models import AdminSession, utcnow

bearer = HTTPBearer(auto_error=False)

_UNAUTHORIZED = HTTPException(status.HTTP_401_UNAUTHORIZED, "需要管理端凭证")


def _require_kind(c: HTTPAuthorizationCredentials | None, kind: str, exc: HTTPException) -> None:
    if not c:
        raise exc
    with SessionLocal() as s:
        row = s.get(AdminSession, c.credentials)
        # timestamptz 取回 aware UTC，与 utcnow()（aware）直接比较
        if not row or row.kind != kind or row.expires_at <= utcnow():
            raise exc


def require_admin(c: HTTPAuthorizationCredentials | None = Depends(bearer)) -> None:
    _require_kind(c, "admin", _UNAUTHORIZED)


def require_portal_user(c: HTTPAuthorizationCredentials | None = Depends(bearer)) -> None:
    _require_kind(c, "portal", HTTPException(status.HTTP_401_UNAUTHORIZED, "需要门户会话"))
