"""邮箱验证码登录端点（spec: email-otp-login 任务 3.3）：
凭据校验 mock（有效签发/无效 401）、绑定幂等、新设备新绑定行、会话域隔离回归。
auth_wall 夹具恢复真实 require_admin（conftest 全局放行了它）。"""
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.deps import require_admin
from app.api.oauth import _sign_state  # noqa: F401  保留口径参照（本文件用不上 state）
from app.db import SessionLocal
from app.main import app
from app.models import AdminSession, UserIdentity
from app.api import auth_email

client = TestClient(app)  # 不进上下文：跳过 startup 清理


@pytest.fixture(autouse=True)
def auth_wall():
    """会话域隔离用例需要真实校验；其余用例保持全局放行不变。"""
    app.dependency_overrides.pop(require_admin, None)
    yield
    app.dependency_overrides[require_admin] = lambda: None


# ---------- 凭据校验（verify_cloudbase_token：JWKS 本地验签，design D3） ----------
import json

import jwt as pyjwt
from cryptography.hazmat.primitives.asymmetric import rsa

_TEST_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_TEST_KID = "test-kid"
_TEST_ENV = "test-env"
_TEST_ISS = f"https://{_TEST_ENV}.api.tcloudbasegateway.com"


def _mock_jwks(monkeypatch):
    jwk = json.loads(pyjwt.algorithms.RSAAlgorithm.to_jwk(_TEST_KEY.public_key()))
    jwk.update(kid=_TEST_KID, alg="RS256")
    monkeypatch.setattr(auth_email, "_fetch_jwks", lambda: [jwk])
    monkeypatch.setattr(auth_email.settings, "cloudbase_env_id", _TEST_ENV)


def _make_token(sub="cb-uid-1", **overrides):
    now = int(time.time())
    payload = {"sub": sub, "email": "t@x.com", "iss": _TEST_ISS, "aud": _TEST_ENV,
               "iat": now, "exp": now + 600, **overrides}
    return pyjwt.encode(payload, _TEST_KEY, algorithm="RS256", headers={"kid": _TEST_KID})


def test_verify_token_valid_returns_sub(monkeypatch):
    _mock_jwks(monkeypatch)
    assert auth_email.verify_cloudbase_token(_make_token()) == "cb-uid-1"


def test_verify_token_expired_401(monkeypatch):
    _mock_jwks(monkeypatch)
    tok = _make_token(exp=int(time.time()) - 10)
    with pytest.raises(Exception) as ei:
        auth_email.verify_cloudbase_token(tok)
    assert getattr(ei.value, "status_code", 500) == 401


def test_verify_token_bad_signature_401(monkeypatch):
    _mock_jwks(monkeypatch)
    other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    tok = pyjwt.encode({"sub": "x", "iss": _TEST_ISS, "exp": int(time.time()) + 600},
                       other_key, algorithm="RS256", headers={"kid": _TEST_KID})
    with pytest.raises(Exception) as ei:
        auth_email.verify_cloudbase_token(tok)
    assert getattr(ei.value, "status_code", 500) == 401


def test_verify_token_bad_issuer_401(monkeypatch):
    _mock_jwks(monkeypatch)
    tok = _make_token(iss="https://evil.example.com")
    with pytest.raises(Exception) as ei:
        auth_email.verify_cloudbase_token(tok)
    assert getattr(ei.value, "status_code", 500) == 401


def test_verify_token_unconfigured_503(monkeypatch):
    monkeypatch.setattr(auth_email.settings, "cloudbase_env_id", "")
    with pytest.raises(Exception) as ei:
        auth_email.verify_cloudbase_token("tok")
    assert getattr(ei.value, "status_code", 500) == 503


# ---------- 端点：签发 / 幂等 / 隔离 ----------

def _login(anon_uuid, token=None):
    return client.post("/api/auth/email/login",
                       json={"anon_uuid": anon_uuid, "access_token": token or _make_token()})


def test_login_issues_portal_session_and_binds(monkeypatch):
    _mock_jwks(monkeypatch)
    r = _login("e" * 32)
    assert r.status_code == 200
    body = r.json()
    assert body["kind"] == "portal"
    with SessionLocal() as s:
        row = s.get(AdminSession, body["token"])
        assert row and row.kind == "portal"
        ident = s.query(UserIdentity).filter_by(anon_uuid="e" * 32, provider="cloudbase_email").one()
        assert ident.zhihu_user_id == "cb-uid-1"
    # 门户会话不能过管理墙（会话域隔离）
    assert client.get("/api/lessons", headers={"Authorization": f"Bearer {body['token']}"}).status_code == 401


def test_login_invalid_credential_401_no_binding(monkeypatch):
    _mock_jwks(monkeypatch)
    r = _login("f" * 32, token="garbage-token")
    assert r.status_code == 401
    with SessionLocal() as s:
        assert s.query(UserIdentity).filter_by(anon_uuid="f" * 32).count() == 0
        assert s.query(AdminSession).count() == 0


def test_login_binding_idempotent(monkeypatch):
    _mock_jwks(monkeypatch)
    r1 = _login("1" * 32)
    r2 = _login("1" * 32)
    assert (r1.status_code, r2.status_code) == (200, 200)
    assert r1.json()["token"] != r2.json()["token"]  # 会话刷新
    with SessionLocal() as s:
        # 重复登录不重复插行
        assert s.query(UserIdentity).filter_by(anon_uuid="1" * 32).count() == 1


def test_login_new_device_same_email_new_row(monkeypatch):
    _mock_jwks(monkeypatch)
    assert _login("2" * 32).status_code == 200
    assert _login("3" * 32).status_code == 200
    with SessionLocal() as s:
        rows = s.query(UserIdentity).filter_by(provider="cloudbase_email",
                                               zhihu_user_id="cb-uid-1").all()
        assert {r.anon_uuid for r in rows} == {"2" * 32, "3" * 32}  # 多 uuid 归同一外部 ID
