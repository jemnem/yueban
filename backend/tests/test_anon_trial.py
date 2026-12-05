"""匿名权益分层 · 体验卷（spec: add-anon-trial-entitlement）：
匿名仅可达 is_trial=true 的上架课件（play 入口 403 TRIAL_LOCKED）；登录用户全量放行；
伪造/无效 Bearer 按匿名 fail closed；catalog 与课件库列表透出 is_trial；PATCH 仅上架课件可设。
复用 test_portal.py 的播种夹具（make_published 默认 is_trial=True，本文件显式传 False 测拦截）。"""
import pytest
from fastapi.testclient import TestClient

from app.api.deps import require_admin
from app.db import SessionLocal
from app.main import app
from app.models import AdminSession, Lesson, uid, utcnow

from test_portal import _admin_token, make_lesson, make_published

client = TestClient(app)


@pytest.fixture(autouse=True)
def auth_wall():
    """体验卷配置端点需要真实 require_admin（conftest 全局放行了它）。"""
    app.dependency_overrides.pop(require_admin, None)
    yield
    app.dependency_overrides[require_admin] = lambda: None


def _set_trial(lid: str, val: bool) -> None:
    with SessionLocal() as s:
        s.get(Lesson, lid).is_trial = val
        s.commit()


def _portal_token_with_ext(ext: str = "trial-user-1") -> str:
    """带 external_id 的 portal 会话（resolve_auth_state 据此判 is_member）。"""
    token = "p" * 62 + "tx"
    with SessionLocal() as s:
        s.add(AdminSession(token=token, kind="portal", external_id=ext,
                           created_at=utcnow(),
                           expires_at=utcnow().replace(year=utcnow().year + 1)))
        s.commit()
    return token


# ---------- catalog 透出 is_trial ----------

def test_catalog_card_includes_is_trial():
    lid = make_published()
    card = next(p for p in client.get("/api/catalog").json()["packages"] if p["lesson_id"] == lid)
    assert card["is_trial"] is True  # make_published 默认体验卷


# ---------- play 入口体验卷校验 ----------

def test_anon_play_trial_allowed():
    lid = make_published(is_trial=True)
    r = client.get(f"/api/play/{lid}", headers={"x-user-key": "u1"})
    assert r.status_code == 200


def test_anon_play_non_trial_locked():
    lid = make_published(is_trial=False)
    r = client.get(f"/api/play/{lid}", headers={"x-user-key": "u1"})
    assert r.status_code == 403
    assert r.json()["detail"]["code"] == "TRIAL_LOCKED"


def test_anon_without_user_key_locked_too():
    """连 x-user-key 都不带（干净匿名访客）同样拦截"""
    lid = make_published(is_trial=False)
    assert client.get(f"/api/play/{lid}").status_code == 403


def test_logged_in_user_full_access():
    """有效 portal 会话（external_id → 派生键）对非体验卷放行"""
    lid = make_published(is_trial=False)
    tok = _portal_token_with_ext()
    r = client.get(f"/api/play/{lid}", headers={
        "Authorization": f"Bearer {tok}", "x-user-key": "whatever"})
    assert r.status_code == 200


def test_invalid_bearer_treated_as_anon():
    """伪造/无效 Bearer fail closed：按匿名执行体验卷校验，不可绕过"""
    lid = make_published(is_trial=False)
    r = client.get(f"/api/play/{lid}", headers={
        "Authorization": "Bearer forged-token", "x-user-key": "u1"})
    assert r.status_code == 403


def test_unpublished_still_404_before_trial_check():
    """未上架课件先 404（上架校验先于体验卷校验）"""
    lid = make_lesson()  # 未上架
    assert client.get(f"/api/play/{lid}", headers={"x-user-key": "u1"}).status_code == 404


# ---------- 管理端体验卷配置 ----------

def test_patch_trial_requires_published():
    """未上架课件不可设为体验卷（spec: player-entitlement delta）"""
    lid = make_lesson()
    h = {"Authorization": f"Bearer {_admin_token()}"}
    r = client.patch(f"/api/lessons/{lid}", json={"is_trial": True}, headers=h)
    assert r.status_code == 400


def test_patch_trial_toggle_roundtrip():
    lid = make_published(is_trial=False)
    h = {"Authorization": f"Bearer {_admin_token()}"}
    # 开启体验卷 → catalog is_trial=true
    r = client.patch(f"/api/lessons/{lid}", json={"is_trial": True}, headers=h)
    assert r.status_code == 200 and r.json()["is_trial"] is True
    card = next(p for p in client.get("/api/catalog").json()["packages"] if p["lesson_id"] == lid)
    assert card["is_trial"] is True
    assert client.get(f"/api/play/{lid}", headers={"x-user-key": "u1"}).status_code == 200
    # 取消 → 匿名立即被拦（已开始的会话不追溯由进度端点天然满足）
    r = client.patch(f"/api/lessons/{lid}", json={"is_trial": False}, headers=h)
    assert r.status_code == 200 and r.json()["is_trial"] is False
    assert client.get(f"/api/play/{lid}", headers={"x-user-key": "u1"}).status_code == 403


def test_lessons_list_includes_is_trial():
    lid = make_published(is_trial=True)
    h = {"Authorization": f"Bearer {_admin_token()}"}
    rows = client.get("/api/lessons", headers=h).json()["lessons"]
    row = next(r for r in rows if r["id"] == lid)
    assert row["is_trial"] is True
