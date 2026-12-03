"""管理端认证：用户名+密码登录签发会话 token；登出撤销当前 token。"""
import hashlib
import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel

from ..config import settings
from ..constants import ADMIN_SESSION_DAYS
from ..db import SessionLocal
from ..models import AdminSession, utcnow
from .deps import bearer, require_admin

router = APIRouter(prefix="/api/auth", tags=["auth"])

# 登录爆破防护（P1 修复批次；spec: add-admin-portal-isolation 增加可配与可关）：
# 进程内滑动窗口失败计数（单 worker 部署约定，见 runner.py 并发上限同款限制）
import os

_LOGIN_MAX_FAILURES = int(os.getenv("AUTH_RATELIMIT_MAX", "10"))  # 窗口内最大失败次数，0=关闭限流
_LOGIN_WINDOW_SECONDS = int(os.getenv("AUTH_RATELIMIT_WINDOW_S", "300"))  # 5 分钟窗口
_LOCKOUT_SECONDS = int(os.getenv("AUTH_RATELIMIT_LOCKOUT_S", "600"))  # 触发后锁定 10 分钟
_login_failures: list[float] = []
_lockout_until = 0.0


class LoginBody(BaseModel):
    username: str
    password: str


def _hash(password: str, salt_hex: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), 100_000).hex()


@router.post("/login")
def login(body: LoginBody) -> dict:
    global _lockout_until
    import time as _time

    now = _time.time()
    if _LOGIN_MAX_FAILURES > 0 and now < _lockout_until:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "尝试过于频繁，请 10 分钟后再试")
    ok = (
        secrets.compare_digest(body.username, settings.admin_username)
        and settings.admin_password_salt
        and secrets.compare_digest(_hash(body.password, settings.admin_password_salt), settings.admin_password_hash)
    )
    if not ok:
        # 不区分用户名/密码哪个错，避免给攻击者探测信息
        if _LOGIN_MAX_FAILURES > 0:
            while _login_failures and _login_failures[0] < now - _LOGIN_WINDOW_SECONDS:
                _login_failures.pop(0)
            _login_failures.append(now)
            if len(_login_failures) >= _LOGIN_MAX_FAILURES:
                _lockout_until = now + _LOCKOUT_SECONDS
                _login_failures.clear()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "用户名或密码错误")
    _login_failures.clear()
    now_dt = utcnow()
    expires = now_dt + timedelta(days=ADMIN_SESSION_DAYS)
    token = secrets.token_hex(32)
    if settings.db_driver == "cloudbase":
        from ..storage_cb import sessions as cb_sessions
        cb_sessions.create_session(token=token, kind="admin", created_at=now_dt, expires_at=expires)
    else:
        with SessionLocal() as s:
            s.add(AdminSession(token=token, created_at=now_dt, expires_at=expires))
            s.commit()
    return {"token": token, "expires_at": expires.isoformat()}


@router.post("/logout", dependencies=[Depends(require_admin)])
def logout(c: HTTPAuthorizationCredentials = Depends(bearer)) -> dict:
    if settings.db_driver == "cloudbase":
        from ..storage_cb import sessions as cb_sessions
        cb_sessions.delete_session(c.credentials)
    else:
        with SessionLocal() as s:
            row = s.get(AdminSession, c.credentials)
            if row:
                s.delete(row)
                s.commit()
    return {"ok": True}
