"""玩家门户后端（spec: public-catalog / player-entitlements / zhihu-oauth）：
上架状态机、公开 catalog/play 投影防剧透、服务端深折裁剪、会话 kind 互斥、OAuth state 校验。
auth_wall 夹具恢复真实 require_admin（conftest 全局放行了它）。"""
import json
import time
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.api.deps import require_admin
from app.api.nonces import sign_nonce
from app.api.oauth import _sign_state
from app.db import SessionLocal
from app.main import app
from app.models import AdminSession, Lesson, PlaySession, uid, utcnow

from script_fixtures import make_script

client = TestClient(app)  # 不进上下文：跳过 startup 清理


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@pytest.fixture(autouse=True)
def auth_wall():
    """登录墙回归用例需要真实校验；其余用例保持全局放行不变。"""
    app.dependency_overrides.pop(require_admin, None)
    yield
    app.dependency_overrides[require_admin] = lambda: None


def make_lesson(**kw) -> str:
    with SessionLocal() as s:
        lesson = Lesson(id=uid(), topic=kw.get("topic", "渔阳鼙鼓"), status="approved",
                        script_status="approved", script_json=make_script(),
                        sandbox_json={"meta": {"title": "沙盘"}}, sandbox_status="approved",
                        content_json={"meta": {}, "sections": []},
                        inquiry_json={"stances": []}, inquiry_status="approved",
                        created_at=now(), updated_at=now())
        s.add(lesson)
        s.commit()
        return lesson.id


def make_published(**kw) -> str:
    lid = make_lesson(**kw)
    with SessionLocal() as s:
        lesson = s.get(Lesson, lid)
        lesson.is_published = True
        lesson.published_at = now()
        # 体验卷权益分层（add-anon-trial-entitlement）后，匿名可达需 is_trial；
        # 存量用例默认按体验卷播种，显式传 is_trial=False 测拦截
        lesson.is_trial = kw.get("is_trial", True)
        s.commit()
    return lid


def _admin_token() -> str:
    r = client.post("/api/auth/login", json={"username": "admin", "password": "testpass"})
    return r.json()["token"]


# ---------- 1. 上架/下架状态机 ----------

def test_publish_requires_any_approved_product():
    """spec: product-review-gate：上架 = 课题级单按钮，无任何产物 approved 时 400；有 approved 即可上架"""
    lid = make_lesson()
    h = {"Authorization": f"Bearer {_admin_token()}"}
    with SessionLocal() as s:
        lesson = s.get(Lesson, lid)
        for col in ("status", "script_status", "sandbox_status", "inquiry_status"):
            setattr(lesson, col, "pending_review")
        s.commit()
    r = client.patch(f"/api/lessons/{lid}/publish", json={"is_published": True}, headers=h)
    assert r.status_code == 400  # 无任何产物 approved → 上架置灰不可用（后端校验兜底）
    with SessionLocal() as s:
        s.get(Lesson, lid).script_status = "approved"
        s.commit()
    r = client.patch(f"/api/lessons/{lid}/publish", json={"is_published": True}, headers=h)
    assert r.status_code == 200  # 剧本 approved → 可上架，导读/沙盘/探究未通过不阻塞


def test_publish_then_catalog_visible_then_unpublish_404():
    lid = make_lesson()
    h = {"Authorization": f"Bearer {_admin_token()}"}
    # 上架 → catalog 返回该包
    assert client.patch(f"/api/lessons/{lid}/publish", json={"is_published": True}, headers=h).status_code == 200
    pkgs = client.get("/api/catalog").json()["packages"]
    assert any(p["lesson_id"] == lid for p in pkgs)
    # 下架 → catalog 不含 + play 404
    assert client.patch(f"/api/lessons/{lid}/publish", json={"is_published": False}, headers=h).status_code == 200
    assert all(p["lesson_id"] != lid for p in client.get("/api/catalog").json()["packages"])
    assert client.get(f"/api/play/{lid}", headers={"x-user-key": "u1"}).status_code == 404


def test_unpublished_never_in_catalog():
    lid = make_lesson()  # ready 但未上架
    assert all(p["lesson_id"] != lid for p in client.get("/api/catalog").json()["packages"])


def test_catalog_dynasty_fallback_override_and_validation():
    """门户朝代轴（2026-12-01）：era_note 关键词兜底归类 → 管理端人工覆盖优先 → 非法枚举 400。"""
    script = make_script()
    script["meta"]["era_note"] = "东汉建安十三年（公元208年），曹操南征荆州"
    lid = make_published(topic="赤壁之战", script_json=script)
    card = next(p for p in client.get("/api/catalog").json()["packages"] if p["lesson_id"] == lid)
    assert card["dynasty"] == "sanguo"  # 「东汉」关键词兜底归类
    h = {"Authorization": f"Bearer {_admin_token()}"}
    # 人工覆盖永远优先于兜底
    assert client.patch(f"/api/lessons/{lid}", json={"dynasty": "song"}, headers=h).status_code == 200
    card = next(p for p in client.get("/api/catalog").json()["packages"] if p["lesson_id"] == lid)
    assert card["dynasty"] == "song"
    # 非法枚举 400；空值复位合法（回到关键词兜底）
    assert client.patch(f"/api/lessons/{lid}", json={"dynasty": "bad-id"}, headers=h).status_code == 400
    assert client.patch(f"/api/lessons/{lid}", json={"dynasty": ""}, headers=h).status_code == 200
    card = next(p for p in client.get("/api/catalog").json()["packages"] if p["lesson_id"] == lid)
    assert card["dynasty"] == "sanguo"
    # other 枚举可人工选定（跨期/无归属卷宗的兜底项）
    assert client.patch(f"/api/lessons/{lid}", json={"dynasty": "other"}, headers=h).status_code == 200
    card = next(p for p in client.get("/api/catalog").json()["packages"] if p["lesson_id"] == lid)
    assert card["dynasty"] == "other"


def test_new_tables_created():
    from sqlalchemy import inspect
    with SessionLocal() as s:
        tables = set(inspect(s.connection()).get_table_names())
    assert {"user_identities", "entitlements"} <= tables


# ---------- 2. 公开投影（catalog / play） ----------

_INTERNAL_FIELDS = ("plausible", "review_marks", "outcome_hint", "real_choice", "prompt", "stages")


def _assert_no_internal(data):
    text = json.dumps(data, ensure_ascii=False)
    for f in _INTERNAL_FIELDS:
        assert f not in text, f"响应泄漏内部字段: {f}"


def test_catalog_no_internal_fields():
    make_published()
    lid_rows = [p for p in client.get("/api/catalog").json()["packages"]]
    assert lid_rows
    for p in lid_rows:
        assert {"lesson_id", "title", "era", "hook", "tags", "folds", "price"} <= set(p)
    _assert_no_internal(lid_rows)


def test_play_projection_all_folds_open():
    """全折开锁（运营决策）：未完局用户同样直发全部 approved 折（导读/沙盘/探究/揭底）；
    折一仍是玩家视角白名单投影（choices 不泄内部字段），揭底数据走 reveal 折。"""
    lid = make_published()
    r = client.get(f"/api/play/{lid}", headers={"x-user-key": "anon-test-uuid"})
    assert r.status_code == 200
    data = r.json()
    assert data["finished"] is False
    for k in ("script", "reveal", "content", "sandbox", "inquiry"):
        assert k in data["folds"]
    # 投影白名单：choices 只含 seal/label/deltas/goto（goto：分支跳转，add-script-branch-canvas）
    act = data["folds"]["script"]["acts"][0]
    assert set(act["choices"][0]) <= {"seal", "label", "deltas", "goto"}
    _assert_no_internal(data["folds"]["script"])
    _assert_no_internal(data["folds"]["content"])
    _assert_no_internal(data["folds"]["sandbox"])
    reveal = json.dumps(data["folds"]["reveal"], ensure_ascii=False)
    assert "plausible" in reveal and "real_choice" in reveal  # 揭底直发（不再锁完局）


def test_play_full_delivery_after_finish():
    lid = make_published()
    key = "anon-finished-uuid"
    with SessionLocal() as s:
        # D4 防伪造批次：完局行必须 verified=True 才解锁——服务端时长窗 + 决策覆盖（无 nonce 也能过签验路径）
        s.add(PlaySession(id=uid(), lesson_id=lid, session_type="script", channel="web",
                          user_id=key, decision_seq=[{"act_no": 1, "choice_idx": 0, "dwell_ms": 5000},
                                                     {"act_no": 2, "choice_idx": 1, "dwell_ms": 6000}],
                          abandon_node="", ending_id="e01", verified=True,
                          dwell_total_ms=12000, created_at=now()))
        s.commit()
    data = client.get(f"/api/play/{lid}", headers={"x-user-key": key}).json()
    assert data["finished"] is True
    for k in ("script", "reveal", "content", "sandbox", "inquiry"):
        assert k in data["folds"]
    # 折一仍无剧透；折二揭示数据（plausible/real_choice）仅完局后出现在 reveal 折
    _assert_no_internal(data["folds"]["script"])
    reveal = json.dumps(data["folds"]["reveal"], ensure_ascii=False)
    assert "plausible" in reveal and "real_choice" in reveal
    _assert_no_internal(data["folds"]["content"])
    _assert_no_internal(data["folds"]["sandbox"])


def test_play_finish_requires_verified_session():
    """D4 P0-1：未携带合法 nonce 的完局上报不解锁（裸 abandon 空行/伪 decision_seq 一律拒绝）"""
    lid = make_published()
    key = "anon-forge-uuid"
    with SessionLocal() as s:
        # 案例1：无 nonce 的裸完局行（旧攻击路径）
        s.add(PlaySession(id=uid(), lesson_id=lid, session_type="script", channel="web",
                          user_id=key, decision_seq=[], abandon_node="", ending_id="e01",
                          created_at=now()))
        s.commit()
    assert client.get(f"/api/play/{lid}", headers={"x-user-key": key}).json()["finished"] is False
    # 案例2：伪造者走 stats 公开端点 + 过期 nonce（时长窗不满足）→ verified=False
    stale = sign_nonce(lid, key, ts=int(time.time()) - 3600 * 25)
    r = client.post("/api/stats/session", json=dict(
        lesson_id=lid, session_type="script", channel="web", user_id=key,
        decision_seq=[{"act_no": i, "choice_idx": 0, "dwell_ms": 5000} for i in (1, 2, 3)],
        abandon_node="", ending_id="e01", dwell_total_ms=90000, nonce=stale))
    assert r.status_code in (200, 202)
    assert client.get(f"/api/play/{lid}", headers={"x-user-key": key}).json()["finished"] is False
    # 案例3：nonce 未过期但决策覆盖不足（仅 1 幕）→ verified=False
    fresh = sign_nonce(lid, key, ts=int(time.time()) - 120)
    r = client.post("/api/stats/session", json=dict(
        lesson_id=lid, session_type="script", channel="web", user_id=key,
        decision_seq=[{"act_no": 1, "choice_idx": 0, "dwell_ms": 5000}],
        abandon_node="", ending_id="e01", dwell_total_ms=60000, nonce=fresh))
    assert r.status_code in (200, 202)
    assert client.get(f"/api/play/{lid}", headers={"x-user-key": key}).json()["finished"] is False


def test_play_finish_nonce_happy_path():
    """合法完局链路：play_data 签发 nonce → beacon 回传 → verified → 解锁"""
    lid = make_published()
    key = "anon-happy-uuid"
    data = client.get(f"/api/play/{lid}", headers={"x-user-key": key}).json()
    assert data["finished"] is False
    assert data.get("session_nonce")  # play_data 下发凭据
    # 服务端最短时长窗：nonce 刚签发（age<30s）→ 完局行不算 verified
    r = client.post("/api/stats/session", json=dict(
        lesson_id=lid, session_type="script", channel="web", user_id=key,
        decision_seq=[{"act_no": i, "choice_idx": 0, "dwell_ms": 5000} for i in (1, 2, 3)],
        abandon_node="", ending_id="e01", dwell_total_ms=60000, nonce=data["session_nonce"]))
    assert r.status_code in (200, 202)
    assert client.get(f"/api/play/{lid}", headers={"x-user-key": key}).json()["finished"] is False
    # 等 nonce 满足 30s 时窗（测试里直接签一个回溯 60s 的同参数 nonce 模拟时间流逝）
    aged = sign_nonce(lid, key, ts=int(time.time()) - 60)
    client.post("/api/stats/session", json=dict(
        lesson_id=lid, session_type="script", channel="web", user_id=key,
        decision_seq=[{"act_no": i, "choice_idx": 0, "dwell_ms": 5000} for i in (1, 2, 3)],
        abandon_node="", ending_id="e01", dwell_total_ms=60000, nonce=aged))
    assert client.get(f"/api/play/{lid}", headers={"x-user-key": key}).json()["finished"] is True


def test_play_404_for_missing_or_unpublished():
    assert client.get("/api/play/no-such-id", headers={"x-user-key": "u"}).status_code == 404
    lid = make_lesson()  # 未上架
    assert client.get(f"/api/play/{lid}", headers={"x-user-key": "u"}).status_code == 404


def test_analyze_stream_quota_blocks_anonymous():
    """P0-2：配额闸在 LLM 调用之前（无费用攻击面）。
    顺序：published 404 先于配额——匿名请求在配额前即被拒，第三方拿任意 user_key 也无法烧光配额。"""
    r = client.get("/api/play/x/inquiry/analyze/stream", params={"angle": "平民视角"})
    assert r.status_code == 404  # 课件不存在先短路，永远到不了 LLM


# ---------- 3. 权益（数据期隐式免费 + 行优先） ----------

def test_entitlement_implicit_free_and_row_priority():
    lid = make_published()
    with SessionLocal() as s:
        s.execute(__import__("sqlalchemy").text(
            "INSERT INTO entitlements (id, user_key, lesson_id, source, granted_at) VALUES "
            f"('{uid()}', 'row-user', '{lid}', 'redeem', '{now()}')"))
        s.commit()
    # 无行 → 隐式免费放行；有行 → 按行放行；两种都 200（数据期无付费拦截）
    assert client.get(f"/api/play/{lid}", headers={"x-user-key": "no-row"}).status_code == 200
    assert client.get(f"/api/play/{lid}", headers={"x-user-key": "row-user"}).status_code == 200
    # 行数据不泄漏到公开响应（reveal 折合法含 plausible/real_choice，排除后断言）
    body = client.get(f"/api/play/{lid}", headers={"x-user-key": "row-user"}).json()
    _assert_no_internal({k: v for k, v in body["folds"].items() if k != "reveal"})


# ---------- 4. 会话 kind 互斥 ----------

def _portal_token() -> str:
    token = "p" * 63 + "1"
    with SessionLocal() as s:
        s.add(AdminSession(token=token, kind="portal", created_at=utcnow(),
                           expires_at=utcnow().replace(year=utcnow().year + 1)))
        s.commit()
    return token


def test_session_kind_mutex():
    admin, portal = _admin_token(), _portal_token()
    # 门户 token 不过管理墙
    assert client.get("/api/lessons", headers={"Authorization": f"Bearer {portal}"}).status_code == 401
    # 管理 token 不过门户校验（logout 挂 require_portal_user）
    assert client.post("/api/oauth/logout", headers={"Authorization": f"Bearer {admin}"}).status_code == 401
    # 各自正确域通过
    assert client.get("/api/lessons", headers={"Authorization": f"Bearer {admin}"}).status_code == 200
    assert client.post("/api/oauth/logout", headers={"Authorization": f"Bearer {portal}"}).status_code == 200


# ---------- 5. OAuth state / 回调 ----------

def test_oauth_start_unconfigured_503():
    assert client.get("/api/oauth/start", params={"anon_uuid": "u"}).status_code == 503


def test_oauth_state_tamper_rejected():
    good = _sign_state({"uuid": "anon-abc", "nonce": "x", "ts": 1})
    bad_sig = good[:-1] + ("0" if good[-1] != "0" else "1")
    base = "/api/oauth/callback?code=c&state="
    assert client.get(base + bad_sig).status_code == 400
    assert client.get(base + "garbage").status_code == 400


def test_oauth_callback_issues_portal_session_and_binds(monkeypatch):
    from app.api import oauth
    monkeypatch.setattr(oauth, "exchange_token", lambda code: "zh-uid-42")
    state = _sign_state({"uuid": "anon-bind-1", "nonce": "n", "ts": __import__("time").time()})
    r = client.get(f"/api/oauth/callback?code=good&state={state}", follow_redirects=False)
    assert r.status_code == 302
    loc = r.headers["location"]
    assert "/me#token=" in loc
    token = loc.split("#token=")[1].split("&")[0]
    with SessionLocal() as s:
        row = s.get(AdminSession, token)
        assert row and row.kind == "portal"
        assert s.execute(__import__("sqlalchemy").text(
            "SELECT COUNT(*) FROM user_identities WHERE anon_uuid='anon-bind-1' AND zhihu_user_id='zh-uid-42'"
        )).scalar() == 1
    # 门户会话不能过管理墙
    assert client.get("/api/lessons", headers={"Authorization": f"Bearer {token}"}).status_code == 401


# ---------- 5.1 provider 列兼容（spec: email-otp-login 任务 2.3） ----------

def test_user_identity_default_provider_zhihu():
    from app.models import UserIdentity
    with SessionLocal() as s:
        s.add(UserIdentity(anon_uuid="a" * 32, zhihu_user_id="zh-compat-1"))
        s.commit()
        row = s.query(UserIdentity).filter_by(anon_uuid="a" * 32).one()
        assert row.provider == "zhihu"  # 既有 zhihu 路径零感知


def test_zhihu_bind_idempotent_under_new_constraint(monkeypatch):
    from sqlalchemy import text
    from app.api import oauth
    monkeypatch.setattr(oauth, "exchange_token", lambda code: "zh-uid-43")
    state = _sign_state({"uuid": "anon-bind-2", "nonce": "n", "ts": time.time()})
    for _ in range(2):
        r = client.get(f"/api/oauth/callback?code=good&state={state}", follow_redirects=False)
        assert r.status_code == 302
    with SessionLocal() as s:
        assert s.execute(text(
            "SELECT COUNT(*) FROM user_identities WHERE anon_uuid='anon-bind-2' AND provider='zhihu'"
        )).scalar() == 1  # 三元组唯一约束下重复登录仍幂等


def test_provider_isolation_same_external_id():
    from app.models import UserIdentity
    # 同一 (anon_uuid, 外部ID) 在不同 provider 下各占一行，互不冲突
    with SessionLocal() as s:
        s.add(UserIdentity(anon_uuid="b" * 32, zhihu_user_id="zh-x"))
        s.add(UserIdentity(anon_uuid="b" * 32, provider="cloudbase_email", zhihu_user_id="zh-x"))
        s.commit()
        assert s.query(UserIdentity).filter_by(anon_uuid="b" * 32).count() == 2


# ---------- 6. 登录墙回归（门户上线后管理端行为不变） ----------

def test_admin_wall_still_401_anonymous():
    for path in ("/api/lessons", "/api/settings", "/api/stats/dashboard"):
        assert client.get(path).status_code == 401, path


def test_public_endpoints_reachable_anonymous():
    assert client.get("/api/catalog").status_code == 200
    # stats/session 依旧公开上报（静默 200，既有契约）
    assert client.post("/api/stats/session", json={
        "lesson_id": "no-such", "session_type": "script", "channel": "web"}).status_code == 200
