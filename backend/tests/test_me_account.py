"""账号化进度与个人资料（spec: add-account-profile-progress）：
登录并入（改指+复制、幂等、两设备合流）、派生键解析（Bearer 覆盖/匿名回落/旧会话回落）、
me/summary 聚合、profile 昵称端点（fail closed + 校验）。
复用 test_auth_email 的 JWKS mock 口径（测试 RSA 密钥签发真实 JWT）。"""
import json
import time

import jwt as pyjwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app.api import auth_email
from app.db import SessionLocal
from app.main import app
from app.models import AdminSession, Entitlement, Lesson, PlaySession, UserProfile

client = TestClient(app)  # 不进上下文：跳过 startup 清理

_DERIVED = "cb:cb-uid-1"


# ---------- JWKS mock（与 test_auth_email 同款口径） ----------
_TEST_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_TEST_KID = "test-kid"
_TEST_ENV = "test-env"
_TEST_ISS = f"https://{_TEST_ENV}.api.tcloudbasegateway.com"


def _mock_jwks(monkeypatch):
    jwk = json.loads(pyjwt.algorithms.RSAAlgorithm.to_jwk(_TEST_KEY.public_key()))
    jwk.update(kid=_TEST_KID, alg="RS256")
    monkeypatch.setattr(auth_email, "_fetch_jwks", lambda: [jwk])
    monkeypatch.setattr(auth_email.settings, "cloudbase_env_id", _TEST_ENV)


def _make_token(sub="cb-uid-1"):
    now = int(time.time())
    payload = {"sub": sub, "email": "t@x.com", "iss": _TEST_ISS, "aud": _TEST_ENV,
               "iat": now, "exp": now + 600}
    return pyjwt.encode(payload, _TEST_KEY, algorithm="RS256", headers={"kid": _TEST_KID})


def _login(anon_uuid):
    return client.post("/api/auth/email/login",
                       json={"anon_uuid": anon_uuid, "access_token": _make_token()})


def _lesson(lesson_id="l1", topic="观沧海"):
    with SessionLocal() as s:
        s.add(Lesson(id=lesson_id, topic=topic, is_published=True, status="approved",
                     script_status="approved", sandbox_status="approved", inquiry_status="approved",
                     script_json={"acts": []}, content_json={"sections": []},
                     sandbox_json={"nodes": []}))
        s.commit()


def _play(key, lesson_id="l1", verified=False, act_no=None, created_at=None, char_id=""):
    with SessionLocal() as s:
        seq = [{"act_no": act_no, "choice_idx": 1}] if act_no is not None else []
        s.add(PlaySession(lesson_id=lesson_id, session_type="script", user_id=key,
                          abandon_node="" if verified else "act-2",
                          verified=verified, decision_seq=seq or None,
                          character_id=char_id, created_at=created_at))
        s.commit()


def _visit(key, lesson_id="l1", st="guide", done=True):
    """非剧本产物会话行（guide/sandbox/inquiry）：done=True 即「读完」（abandon_node 空）。"""
    with SessionLocal() as s:
        s.add(PlaySession(lesson_id=lesson_id, session_type=st, user_id=key,
                          abandon_node="" if done else "node-2",
                          verified=(st == "script" and done)))
        s.commit()


def _set_last(key, lesson_id="l2"):
    """直接落「上次玩的课件」档案（模拟 play 数据接口成功返回时的服务端自记）。"""
    from datetime import datetime, timezone
    with SessionLocal() as s:
        s.merge(UserProfile(user_key=key, last_lesson_id=lesson_id,
                            last_played_at=datetime.now(timezone.utc)))
        s.commit()


# ---------- 登录并入（design D3） ----------

def test_login_merges_anon_progress(monkeypatch):
    _mock_jwks(monkeypatch)
    _lesson()
    _play("a" * 32, verified=True)
    with SessionLocal() as s:
        s.add(Entitlement(user_key="a" * 32, lesson_id="l1", source="free"))
        s.commit()
    r = _login("a" * 32)
    assert r.status_code == 200
    body = r.json()
    assert body["user_key"] == _DERIVED
    with SessionLocal() as s:
        sess = s.get(AdminSession, body["token"])
        assert sess.external_id == "cb-uid-1"
        # 游玩行改指派生键（匿名名下清空）；权益行复制（匿名行保留）
        assert s.query(PlaySession).filter_by(user_id=_DERIVED).count() == 1
        assert s.query(PlaySession).filter_by(user_id="a" * 32).count() == 0
        keys = {e.user_key for e in s.query(Entitlement).filter_by(lesson_id="l1").all()}
        assert keys == {"a" * 32, _DERIVED}


def test_login_merge_idempotent(monkeypatch):
    _mock_jwks(monkeypatch)
    _lesson()
    _play("b" * 32, verified=True)
    _login("b" * 32)
    _login("b" * 32)  # 第二次登录：无行可改/冲突跳过
    with SessionLocal() as s:
        assert s.query(PlaySession).filter_by(user_id=_DERIVED).count() == 1
        assert s.query(Entitlement).filter_by(user_key=_DERIVED).count() == 0


def test_login_merge_two_devices(monkeypatch):
    _mock_jwks(monkeypatch)
    _lesson("l1")
    _lesson("l2", "敦煌")
    _play("c" * 32, lesson_id="l1", verified=True)
    _login("c" * 32)  # 设备 A
    _play("d" * 32, lesson_id="l2", verified=True)
    _login("d" * 32)  # 设备 B
    with SessionLocal() as s:
        lids = {r[0] for r in s.query(PlaySession.lesson_id).filter_by(user_id=_DERIVED).all()}
        assert lids == {"l1", "l2"}


# ---------- 派生键解析（design D2） ----------

def test_progress_uses_derived_key_with_bearer(monkeypatch):
    _mock_jwks(monkeypatch)
    _lesson()
    _play("e" * 32)
    tok = _login("e" * 32).json()["token"]
    # 派生键下的完局行（另一设备登录后产生的档案）
    _play(_DERIVED, verified=True)
    r = client.get("/api/play/progress", headers={
        "Authorization": f"Bearer {tok}", "X-User-Key": "e" * 32})
    assert r.status_code == 200
    assert r.json() == {"progress": {"l1": True}}


def test_progress_anonymous_fallback(monkeypatch):
    _mock_jwks(monkeypatch)
    _lesson()
    _play("f" * 32, verified=True)
    r = client.get("/api/play/progress", headers={"X-User-Key": "f" * 32})
    assert r.json() == {"progress": {"l1": True}}


def test_legacy_session_without_external_id_falls_back(monkeypatch):
    _mock_jwks(monkeypatch)
    _lesson()
    _play("9" * 32, verified=True)
    with SessionLocal() as s:
        s.add(AdminSession(token="x" * 64, kind="portal", external_id=""))
        s.commit()
    r = client.get("/api/play/progress", headers={
        "Authorization": "Bearer " + "x" * 64, "X-User-Key": "9" * 32})
    assert r.json() == {"progress": {"l1": True}}  # 回落匿名口径，不误归派生键


# ---------- me/summary（spec: portal-progress-stats——产物覆盖完局口径） ----------

def test_summary_empty():
    r = client.get("/api/me/summary", headers={"X-User-Key": "0" * 32})
    assert r.json() == {"finished_count": 0, "active_count": 0, "total_count": 0, "recent": None}


def test_summary_counts_and_recent():
    """完局=已上架产物全覆盖（剧本杀 verified + 导读/探究访问 + 沙盘关口走完）；
    recent 读 user_profiles 档案（上次玩的课件），char_id/act_no 取该课件最近一局剧本杀。"""
    _lesson("l1", "观沧海")
    _lesson("l2", "敦煌")
    # l1：四产物全覆盖 → 完局
    _play("1" * 32, lesson_id="l1", verified=True)
    _visit("1" * 32, "l1", "guide")
    _visit("1" * 32, "l1", "sandbox")
    _visit("1" * 32, "l1", "inquiry")
    # l2：只玩过剧本杀（未完局）→ 进行中；档案指向 l2（带角色 → 续读直达）
    _play("1" * 32, lesson_id="l2", act_no=2, char_id="char-a")
    _set_last("1" * 32, "l2")
    r = client.get("/api/me/summary", headers={"X-User-Key": "1" * 32})
    body = r.json()
    assert body["finished_count"] == 1
    assert body["active_count"] == 1
    assert body["total_count"] == 2  # 分母 = 上架课件数（与卷宗架目录口径一致）
    assert body["recent"]["lesson_id"] == "l2"
    assert body["recent"]["title"] == "敦煌"
    assert body["recent"]["char_id"] == "char-a"
    assert body["recent"]["act_no"] == 2


def test_summary_all_finished_no_recent():
    _lesson()
    _play("2" * 32, verified=True)
    _visit("2" * 32, "l1", "guide")
    _visit("2" * 32, "l1", "sandbox")
    r = client.get("/api/me/summary", headers={"X-User-Key": "2" * 32})
    assert r.json() == {"finished_count": 1, "active_count": 0, "total_count": 1, "recent": None}


def test_play_data_records_last_lesson(monkeypatch):
    """进入课件数据接口成功 → 服务端覆盖写「上次玩的课件」档案（仅登录派生键）。"""
    _mock_jwks(monkeypatch)
    _lesson("l1")
    tok = _login("5" * 32).json()["token"]
    assert client.get("/api/play/l1", headers={"Authorization": f"Bearer {tok}"}).status_code == 200
    with SessionLocal() as s:
        prof = s.get(UserProfile, _DERIVED)
        assert prof.last_lesson_id == "l1" and prof.last_played_at is not None
    # 匿名（无派生键）不落档案
    client.get("/api/play/l1", headers={"X-User-Key": "6" * 32})
    with SessionLocal() as s:
        assert s.get(UserProfile, "6" * 32) is None


# ---------- profile（design D4） ----------

def test_profile_requires_portal_session():
    assert client.get("/api/me/profile").status_code == 401
    assert client.put("/api/me/profile", json={"nickname": " wesley "}).status_code == 401


def test_profile_roundtrip(monkeypatch):
    _mock_jwks(monkeypatch)
    tok = _login("7" * 32).json()["token"]
    assert client.get("/api/me/profile",
                      headers={"Authorization": f"Bearer {tok}"}).json() == {"nickname": None}
    r = client.put("/api/me/profile", json={"nickname": " wesley "},
                   headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 200 and r.json() == {"nickname": "wesley"}
    # 再读 + 覆写
    assert client.get("/api/me/profile",
                      headers={"Authorization": f"Bearer {tok}"}).json() == {"nickname": "wesley"}
    client.put("/api/me/profile", json={"nickname": "小明"},
               headers={"Authorization": f"Bearer {tok}"})
    with SessionLocal() as s:
        assert s.get(UserProfile, _DERIVED).nickname == "小明"  # upsert 不产生第二行


def test_profile_validation(monkeypatch):
    _mock_jwks(monkeypatch)
    tok = _login("8" * 32).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}
    assert client.put("/api/me/profile", json={"nickname": ""}, headers=h).status_code == 422
    assert client.put("/api/me/profile", json={"nickname": "字" * 13}, headers=h).status_code == 422
    assert client.put("/api/me/profile", json={"nickname": "a\tb"}, headers=h).status_code == 422
