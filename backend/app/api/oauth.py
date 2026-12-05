"""知乎 OAuth（spec: zhihu-oauth，design D5，P1 功能位）：
- /api/oauth/start：state 签发（HMAC 签名无状态存，防 CSRF）+ 302 跳知乎 authorize
- /api/oauth/callback：state 校验 → code 换 token（服务端，app_key 不进前端）→ 取 zhihu_user_id
  → 绑定匿名 uuid（user_identities）→ 签发 kind=portal 会话 → 302 回门户"我的"页
- /api/oauth/logout：撤销门户会话（本机 uuid 保留，匿名进度不丢）
P0（app_id 未配置）：start 返回 503"OAuth 申请中"，门户登录按钮据此提示。
"""
import base64
import hashlib
import hmac
import json
import secrets
import time
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import RedirectResponse
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.dialects.postgresql import insert as pg_insert

from ..config import settings
from ..config_store import get_config
from ..constants import ADMIN_SESSION_DAYS
from ..db import SessionLocal
from ..models import AdminSession, UserIdentity, uid, utcnow
from .deps import bearer, require_portal_user

router = APIRouter(prefix="/api/oauth", tags=["oauth"])

_ZHIHU_AUTHORIZE = "https://openapi.zhihu.com/authorize"
_ZHIHU_TOKEN = "https://openapi.zhihu.com/access_token"  # 官方文档：POST app_id/app_key/grant_type/redirect_uri/code
_STATE_TTL = 600  # state 有效期 10 分钟


def _sign_state(payload: dict) -> str:
    """无状态 state：b64(payload).b64(hmac_sha256(payload, settings_secret))——多 worker 一致，免存表"""
    raw = json.dumps(payload, separators=(",", ":")).encode()
    body = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    sig = hmac.new(settings.settings_secret.encode(), body.encode(), hashlib.sha256).hexdigest()[:32]
    return f"{body}.{sig}"


def _verify_state(state: str) -> dict:
    try:
        body, sig = state.rsplit(".", 1)
        expect = hmac.new(settings.settings_secret.encode(), body.encode(), hashlib.sha256).hexdigest()[:32]
        if not hmac.compare_digest(sig, expect):
            raise ValueError("签名不符")
        pad = "=" * (-len(body) % 4)
        payload = json.loads(base64.urlsafe_b64decode(body + pad))
        if time.time() - payload.get("ts", 0) > _STATE_TTL:
            raise ValueError("state 过期")
        return payload
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, "state 校验失败") from e


@router.get("/start")
def oauth_start(anon_uuid: str = ""):
    """state 302 跳知乎 authorize；未配置（P0）503，门户提示"OAuth 申请中" """
    app_id = get_config("zhihu_oauth_app_id")
    redirect_uri = get_config("zhihu_oauth_redirect_uri")
    if not app_id or not redirect_uri:
        raise HTTPException(503, "知乎 OAuth 申请中，暂未开放登录")
    if not anon_uuid:
        raise HTTPException(400, "缺少匿名身份")
    state = _sign_state({"uuid": anon_uuid[:32], "nonce": secrets.token_hex(8), "ts": int(time.time())})
    # 官方文档 authorize 参数：app_id / redirect_uri / response_type（state 按标准 OAuth 附带，若平台透传则回调校验）
    query = urlencode({
        "response_type": "code",
        "app_id": app_id,
        "redirect_uri": redirect_uri,
        "state": state,
    })
    return RedirectResponse(f"{_ZHIHU_AUTHORIZE}?{query}", status_code=302)


def exchange_token(code: str) -> str:
    """code 换 token + 取 zhihu_user_id（服务端；测试 monkeypatch 此函数）。失败 fail closed。
    官方文档：POST /access_token，参数 app_id/app_key/grant_type/redirect_uri/code。"""
    app_id = get_config("zhihu_oauth_app_id")
    app_key = get_config("zhihu_oauth_app_key")
    redirect_uri = get_config("zhihu_oauth_redirect_uri")
    with httpx.Client(timeout=10) as client:
        r = client.post(_ZHIHU_TOKEN, data={
            "grant_type": "authorization_code", "code": code, "app_id": app_id,
            "app_key": app_key, "redirect_uri": redirect_uri,
        })
        r.raise_for_status()
        token = r.json().get("access_token")
        if not token:
            raise ValueError("token 响应缺失 access_token")
        # TODO(P1)：用户信息端点以申请通过后的官方文档「四、获取用户信息」为准
        #          （公开文档该节未渲染完整；此处暂用官方历史接口 people/self）
        p = client.get("https://api.zhihu.com/people/self", headers={"Authorization": f"Bearer {token}"})
        p.raise_for_status()
        zid = str(p.json().get("id") or "")
        if not zid:
            raise ValueError("用户信息响应缺失 id")
        return zid


@router.get("/callback")
def oauth_callback(code: str = "", authorization_code: str = "", state: str = ""):
    # 官方文档回调参数名为 authorization_code；兼容标准 code
    code = code or authorization_code
    if not code or not state:
        raise HTTPException(400, "缺少 code/state")
    payload = _verify_state(state)  # 不匹配/过期 → 400，不签发会话（spec: state 校验防 CSRF）
    anon_uuid = payload["uuid"]
    zhihu_user_id = exchange_token(code)

    now = utcnow()
    token = secrets.token_hex(32)
    from datetime import timedelta

    if settings.db_driver == "cloudbase":
        from ..storage_cb import sessions as cb_sessions
        # 绑定幂等（RPC ON CONFLICT DO NOTHING，唯一约束兜底并发双绑定）+ 签发门户会话
        cb_sessions.bind_identity(anon_uuid=anon_uuid, zhihu_user_id=zhihu_user_id, bound_at=now)
        cb_sessions.create_session(token=token, kind="portal", created_at=now,
                                   expires_at=now + timedelta(days=ADMIN_SESSION_DAYS))
    else:
        with SessionLocal() as s:
            # 绑定幂等（postgres-storage 规格）：PG 唯一约束兜底并发双绑定，冲突跳过
            s.execute(pg_insert(UserIdentity)
                      .values(id=uid(), anon_uuid=anon_uuid, provider="zhihu",
                              zhihu_user_id=zhihu_user_id, bound_at=now)
                      .on_conflict_do_nothing(index_elements=["anon_uuid", "provider", "zhihu_user_id"]))
            s.add(AdminSession(token=token, kind="portal", created_at=now,
                               expires_at=now + timedelta(days=ADMIN_SESSION_DAYS)))
            s.commit()
    # 302 回门户"我的"页：token 放 fragment（不进服务端日志/Referer）
    redirect_uri = get_config("zhihu_oauth_redirect_uri")
    from urllib.parse import urlsplit

    parts = urlsplit(redirect_uri)
    portal_origin = f"{parts.scheme}://{parts.netloc}"
    return RedirectResponse(f"{portal_origin}/me#token={token}&bound=1", status_code=302)


@router.post("/logout", dependencies=[Depends(require_portal_user)])
def oauth_logout(c: HTTPAuthorizationCredentials = Depends(bearer)) -> dict:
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
