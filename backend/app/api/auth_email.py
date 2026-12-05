"""邮箱验证码登录（spec: email-otp-login，design D1/D3）：
- 验证码生成/发信/验码全部由 CloudBase auth 托管，后端不自建；
- 前端 SDK 完成登录后携 access_token + 匿名 uuid 调本端点：
  服务端凭据校验（JWKS 本地验签）→ user_identities upsert（provider=cloudbase_email，幂等）
  → 签发 kind=portal 会话（7 天，同 oauth/callback 口径）
- 校验失败 fail closed（401），不签发会话、不建立绑定。
"""
import json
import secrets
import time
from datetime import timedelta

import jwt as pyjwt
import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, literal, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from ..config import settings
from ..constants import ADMIN_SESSION_DAYS
from ..db import SessionLocal
from ..models import AdminSession, Entitlement, PlaySession, UserIdentity, uid, utcnow
from .deps import derive_user_key

router = APIRouter(prefix="/api/auth/email", tags=["auth-email"])

_JWKS_TIMEOUT = 10  # 秒；auth 网关抖动快速失败
_JWKS_TTL = 600  # 秒；JWKS 缓存时长，kid 未命中时强制刷新

_jwks_cache: dict = {"keys": None, "fetched_at": 0.0}


def _auth_issuer() -> str:
    """用户 access_token 的签发方（已实测核实）：PG 新代网关域名，与 config.rest_base 同源推导。"""
    return f"https://{settings.cloudbase_env_id}.api.tcloudbasegateway.com"


def _fetch_jwks() -> dict:
    """拉取 CloudBase JWKS 公钥集（{issuer}/auth/v1/certs），带进程级 TTL 缓存。"""
    now = time.time()
    if _jwks_cache["keys"] and now - _jwks_cache["fetched_at"] < _JWKS_TTL:
        return _jwks_cache["keys"]
    with httpx.Client(timeout=_JWKS_TIMEOUT) as client:
        r = client.get(f"{_auth_issuer()}/auth/v1/certs")
    r.raise_for_status()
    keys = r.json().get("keys") or []
    if not keys:
        raise ValueError("JWKS 为空")
    _jwks_cache.update(keys=keys, fetched_at=now)
    return keys


def verify_cloudbase_token(access_token: str) -> str:
    """服务端校验 CloudBase 登录凭据：返回外部用户 ID（sub）。

    PG 新代环境 /auth/v1/user/me 已废弃（恒返回 SDK_UPGRADE_REQUIRED），改为
    RS256 JWT 本地验签：网关 JWKS 验签 + iss/aud/exp 校验（iss={env}.api.tcloudbasegateway.com，
    aud={env}，已用真实用户 token 实测核实），fail closed。
    测试 monkeypatch 此函数。"""
    if not settings.cloudbase_env_id:
        raise HTTPException(503, "邮箱登录未配置（缺少 cloudbase_env_id）")
    try:
        header = pyjwt.get_unverified_header(access_token)
        keys = _fetch_jwks()
        key = next((k for k in keys if k.get("kid") == header.get("kid")), None)
        if key is None:  # 换钥/缓存过期：强制刷新一次
            _jwks_cache.update(keys=None, fetched_at=0.0)
            keys = _fetch_jwks()
            key = next((k for k in keys if k.get("kid") == header.get("kid")), None)
        if key is None:
            raise ValueError("kid 未命中 JWKS")
        pubkey = pyjwt.algorithms.RSAAlgorithm.from_jwk(json.dumps(key))
        payload = pyjwt.decode(access_token, pubkey, algorithms=["RS256"],
                               issuer=_auth_issuer(), audience=settings.cloudbase_env_id,
                               options={"require": ["exp", "iss", "aud"]})
    except (pyjwt.PyJWTError, ValueError, httpx.HTTPError, KeyError):
        raise HTTPException(401, "凭据无效或已过期")
    sub = payload.get("sub")
    if not sub:
        raise HTTPException(401, "凭据无效或已过期")
    return sub


class EmailLoginBody(BaseModel):
    anon_uuid: str
    access_token: str


def _merge_anon_progress(s, anon_uuid: str, user_key: str) -> None:
    """登录并入（spec: add-account-profile-progress，design D3，SQLA 轨同事务执行）：
    play_sessions 匿名行改指派生键（无唯一约束，直接 UPDATE；重复登录无行可改，幂等）
    + entitlements 匿名行复制到派生键（同课冲突跳过，匿名行保留，id 重生成防 PK 撞）。"""
    s.execute(update(PlaySession).where(PlaySession.user_id == anon_uuid)
              .values(user_id=user_key))
    _sel = select(
        func.md5(func.concat(Entitlement.id, user_key)),
        literal(user_key), Entitlement.lesson_id, Entitlement.source, Entitlement.granted_at,
    ).where(Entitlement.user_key == anon_uuid)
    s.execute(pg_insert(Entitlement)
              .from_select(["id", "user_key", "lesson_id", "source", "granted_at"], _sel,
                           include_defaults=False)
              .on_conflict_do_nothing(index_elements=["user_key", "lesson_id"]))


@router.post("/login")
def email_login(body: EmailLoginBody) -> dict:
    anon_uuid = body.anon_uuid[:32]
    if not anon_uuid:
        raise HTTPException(400, "缺少匿名身份")
    external_id = verify_cloudbase_token(body.access_token)  # 无效 → 401，不落库
    user_key = derive_user_key(external_id)

    now = utcnow()
    token = secrets.token_hex(32)
    if settings.db_driver == "cloudbase":
        from ..storage_cb import sessions as cb_sessions
        cb_sessions.bind_identity(anon_uuid=anon_uuid, zhihu_user_id=external_id,
                                  bound_at=now, provider="cloudbase_email")
        cb_sessions.merge_anon_progress(anon_uuid=anon_uuid, user_key=user_key)
        cb_sessions.create_session(token=token, kind="portal", created_at=now,
                                   expires_at=now + timedelta(days=ADMIN_SESSION_DAYS),
                                   external_id=external_id)
    else:
        with SessionLocal() as s:
            # 绑定幂等（同 oauth/callback 口径）：唯一约束 (anon_uuid, provider, 外部ID) 兜底并发
            s.execute(pg_insert(UserIdentity)
                      .values(id=uid(), anon_uuid=anon_uuid, provider="cloudbase_email",
                              zhihu_user_id=external_id, bound_at=now)
                      .on_conflict_do_nothing(index_elements=["anon_uuid", "provider", "zhihu_user_id"]))
            _merge_anon_progress(s, anon_uuid, user_key)  # 并入与签发同事务（design D3）
            s.add(AdminSession(token=token, kind="portal", external_id=external_id,
                               created_at=now, expires_at=now + timedelta(days=ADMIN_SESSION_DAYS)))
            s.commit()
    return {"ok": True, "token": token, "kind": "portal", "user_key": user_key,
            "expires_at": (now + timedelta(days=ADMIN_SESSION_DAYS)).isoformat()}
