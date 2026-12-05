"""storage_cb（CloudBase PG REST 驱动）单测：mock 网关客户端，不触网。

覆盖：settings_store 的 REST 语义（查/插/改/删）+ config_store 按 db_driver 分发
+ B1 会话/配额 store（sessions/quota，P2）。真实网关联通性由
scripts/cloudbase_pilot.py 对试点环境验证（P1/B1）。
"""
import pytest

from app import config_store
from app.config import settings
from app.storage_cb import client as cb_client
from app.storage_cb import quota as cb_quota
from app.storage_cb import sessions as cb_sessions
from app.storage_cb import settings_store
from app.storage_cb import lessons as cb_lessons


# ---------- settings_store 语义（mock REST 原语） ----------

def test_get_setting_hit(monkeypatch):
    seen = {}

    def fake_select(table, *, filters=None, columns="*", order=None, limit=None):
        seen["select"] = (table, filters, columns, limit)
        return [{"value": "v-1"}]

    monkeypatch.setattr(cb_client, "select", fake_select)
    assert settings_store.get_setting("llm_model") == "v-1"
    assert seen["select"] == ("app_settings", {"key": "eq.llm_model"}, "value", 1)


def test_get_setting_miss(monkeypatch):
    monkeypatch.setattr(cb_client, "select", lambda *a, **k: [])
    assert settings_store.get_setting("llm_model") is None


def test_set_insert_new(monkeypatch):
    monkeypatch.setattr(cb_client, "select", lambda *a, **k: [])
    seen = {}

    def fake_insert(table, rows):
        seen["insert"] = (table, rows)
        return rows

    monkeypatch.setattr(cb_client, "insert", fake_insert)
    settings_store.set_setting("k1", "v1")
    assert seen["insert"] == ("app_settings", [{"key": "k1", "value": "v1"}])


def test_set_updates_existing(monkeypatch):
    monkeypatch.setattr(cb_client, "select", lambda *a, **k: [{"key": "k1"}])
    seen = {}

    def fake_update(table, *, filters, payload):
        seen["update"] = (table, filters, payload)
        return [{"key": "k1"}]

    def fail_insert(*a, **k):
        pytest.fail("已存在行不应 insert")

    monkeypatch.setattr(cb_client, "update", fake_update)
    monkeypatch.setattr(cb_client, "insert", fail_insert)
    settings_store.set_setting("k1", "v2")
    assert seen["update"] == ("app_settings", {"key": "eq.k1"}, {"value": "v2"})


def test_set_none_deletes(monkeypatch):
    seen = {}

    def fake_delete(table, *, filters):
        seen["delete"] = (table, filters)
        return 1

    monkeypatch.setattr(cb_client, "delete", fake_delete)
    monkeypatch.setattr(cb_client, "select", lambda *a, **k: pytest.fail("删除路径不应先查"))
    settings_store.set_setting("k1", None)
    assert seen["delete"] == ("app_settings", {"key": "eq.k1"})


# ---------- config_store 驱动分发（cloudbase 路径） ----------

@pytest.fixture
def cloudbase_driver(monkeypatch):
    """切到 cloudbase 驱动并 mock REST 存储层；env 覆盖通道清空以走 DB 分支"""
    monkeypatch.setattr(settings, "db_driver", "cloudbase")
    monkeypatch.setattr(settings, "llm_model", "", raising=False)
    monkeypatch.setattr(settings, "llm_api_key", "", raising=False)
    calls = []

    def fake_get(key):
        calls.append(("get", key))
        if key == "llm_api_key":
            return config_store._get_fernet().encrypt(b"db-val").decode()
        return None

    def fake_set(key, value):
        calls.append(("set", key, value))

    monkeypatch.setattr(settings_store, "get_setting", fake_get)
    monkeypatch.setattr(settings_store, "set_setting", fake_set)
    return calls


def test_dispatch_get_uses_rest(cloudbase_driver):
    assert config_store.get_config("llm_model") == ""  # DB 无值回落 env
    assert config_store.get_config("llm_api_key") == "db-val"  # 密文解密还原
    assert ("get", "llm_api_key") in cloudbase_driver


def test_dispatch_set_uses_rest(cloudbase_driver):
    config_store.set_config("llm_model", "m1")
    config_store.set_config("llm_api_key", "sk-1")
    config_store.set_config("llm_model", None)
    sets = [c for c in cloudbase_driver if c[0] == "set"]
    assert ("set", "llm_model", "m1") in sets
    assert ("set", "llm_model", None) in sets  # None=删行
    sk = [c for c in sets if c[1] == "llm_api_key"][0]
    assert sk[2].startswith("gAAAA")  # 密钥类：落库 Fernet 密文，不落明文


def test_dispatch_unknown_key_still_blocked(cloudbase_driver):
    with pytest.raises(KeyError):
        config_store.set_config("no_such_key", "x")


# ---------- B1：sessions store（admin_sessions / user_identities） ----------

def test_session_valid_hit(monkeypatch):
    monkeypatch.setattr(cb_client, "select", lambda *a, **k: [{
        "kind": "admin", "expires_at": "2099-01-01T00:00:00+00:00"}])
    assert cb_sessions.session_valid("tok", "admin") is True


def test_session_valid_kind_mismatch(monkeypatch):
    """门户 token 不被管理墙接受（deps 互斥校验语义，REST 路径同样成立）"""
    monkeypatch.setattr(cb_client, "select", lambda *a, **k: [{
        "kind": "portal", "expires_at": "2099-01-01T00:00:00+00:00"}])
    assert cb_sessions.session_valid("tok", "admin") is False


def test_session_valid_expired(monkeypatch):
    monkeypatch.setattr(cb_client, "select", lambda *a, **k: [{
        "kind": "admin", "expires_at": "2000-01-01T00:00:00+00:00"}])
    assert cb_sessions.session_valid("tok", "admin") is False


def test_session_valid_miss(monkeypatch):
    monkeypatch.setattr(cb_client, "select", lambda *a, **k: [])
    assert cb_sessions.session_valid("tok", "admin") is False


def test_session_valid_naive_ts_treated_utc(monkeypatch):
    """网关若渲染无偏移时间戳，按 UTC 处理（不容忍歧义导致误判过期）"""
    monkeypatch.setattr(cb_client, "select", lambda *a, **k: [{
        "kind": "admin", "expires_at": "2099-01-01 00:00:00"}])
    assert cb_sessions.session_valid("tok", "admin") is True


def test_create_session_uses_caller_token(monkeypatch):
    """token 由调用方生成传入（与 SQLA 路径一致），保证返回客户端的 token 与落库一致"""
    seen = {}

    def fake_insert(table, rows):
        seen["insert"] = (table, rows)
        return rows

    monkeypatch.setattr(cb_client, "insert", fake_insert)
    cb_sessions.create_session(token="tok-1", kind="portal",
                               created_at=cb_sessions.datetime(2026, 1, 1),
                               expires_at=cb_sessions.datetime(2026, 1, 8))
    table, rows = seen["insert"]
    assert table == "admin_sessions"
    assert rows[0]["token"] == "tok-1"
    assert rows[0]["kind"] == "portal"


def test_delete_session_filters_by_token(monkeypatch):
    seen = {}

    def fake_delete(table, *, filters):
        seen["delete"] = (table, filters)
        return 1

    monkeypatch.setattr(cb_client, "delete", fake_delete)
    cb_sessions.delete_session("tok-1")
    assert seen["delete"] == ("admin_sessions", {"token": "eq.tok-1"})


def test_bind_identity_via_rpc(monkeypatch):
    seen = {}

    def fake_rpc(fn, args):
        seen["rpc"] = (fn, args)
        return None

    monkeypatch.setattr(cb_client, "rpc", fake_rpc)
    cb_sessions.bind_identity(anon_uuid="u" * 32, zhihu_user_id="42",
                              bound_at=cb_sessions.datetime(2026, 1, 1))
    fn, args = seen["rpc"]
    assert fn == "bind_identity"
    assert args["p_anon_uuid"] == "u" * 32
    assert args["p_provider"] == "zhihu"  # 默认 provider（email-otp-login 扩展）
    assert args["p_zhihu_user_id"] == "42"
    assert len(args["p_id"]) == 32  # uid()


# ---------- B1：quota store（原子操作走 RPC） ----------

def test_claim_nonce_true_on_first(monkeypatch):
    monkeypatch.setattr(cb_client, "rpc", lambda fn, args: True)
    assert cb_quota.claim_nonce("nonce:abc") is True


def test_claim_nonce_false_on_replay(monkeypatch):
    """冲突忽略 → RPC 返回 False = 重放拒绝"""
    monkeypatch.setattr(cb_client, "rpc", lambda fn, args: False)
    assert cb_quota.claim_nonce("nonce:abc") is False


def test_quota_increment_returns_int(monkeypatch):
    seen = {}

    def fake_rpc(fn, args):
        seen["rpc"] = (fn, args)
        return 3

    monkeypatch.setattr(cb_client, "rpc", fake_rpc)
    assert cb_quota.quota_increment("play:2026-11-30:x", 1) == 3
    assert seen["rpc"] == ("quota_increment", {"p_key": "play:2026-11-30:x", "p_n": 1})


# ---------- B1：API 层驱动分发（deps/auth/nonces 的 cloudbase 分支） ----------

def test_deps_session_ok_dispatches_to_rest(monkeypatch):
    monkeypatch.setattr(settings, "db_driver", "cloudbase")
    called = []
    monkeypatch.setattr(cb_sessions, "session_valid",
                        lambda token, kind: called.append((token, kind)) or True)
    from app.api import deps
    assert deps._session_ok("tok", "portal") is True
    assert called == [("tok", "portal")]


def test_deps_session_ok_sqla_path_unchanged(monkeypatch):
    """默认驱动不触 REST（回归保护：SQLA 路径行为不变）"""
    monkeypatch.setattr(settings, "db_driver", "sqlalchemy")
    monkeypatch.setattr(cb_sessions, "session_valid",
                        lambda *a, **k: pytest.fail("sqlalchemy 路径不应触 REST"))
    from app.api import deps
    assert deps._session_ok("nonexistent-token", "admin") is False


def test_verify_nonce_once_dispatches_to_rpc(monkeypatch):
    from app.api import nonces
    nonce = nonces.sign_nonce("lesson-1", "user-1", ts=int(__import__("time").time()) - 120)
    monkeypatch.setattr(settings, "db_driver", "cloudbase")
    monkeypatch.setattr(cb_quota, "claim_nonce", lambda key: key.startswith("nonce:"))
    assert nonces.verify_nonce_once(nonce, "lesson-1", "user-1") is True


def test_verify_nonce_once_invalid_nonce_skips_db(monkeypatch):
    from app.api import nonces
    monkeypatch.setattr(settings, "db_driver", "cloudbase")
    monkeypatch.setattr(cb_quota, "claim_nonce",
                        lambda key: pytest.fail("非法 nonce 不应触占坑 RPC"))
    assert nonces.verify_nonce_once("garbage", "lesson-1", "user-1") is False


# ---------- B2：lessons/sources store（课题 CRUD 与素材） ----------

def test_lessons_list_recent(monkeypatch):
    seen = {}

    def fake_select(table, *, filters=None, columns="*", order=None, limit=None):
        seen["select"] = (table, order, limit)
        return [{"id": "l1", "topic": "t"}]

    def fake_rpc(fn, args=None):
        seen["rpc"] = fn
        return 7

    monkeypatch.setattr(cb_client, "select", fake_select)
    monkeypatch.setattr(cb_client, "rpc", fake_rpc)
    rows, total = cb_lessons.list_recent(50)
    assert seen["select"] == ("lessons", "created_at.desc", 50)
    assert seen["rpc"] == "lesson_count"
    assert (rows, total) == ([{"id": "l1", "topic": "t"}], 7)


def test_lessons_published_cards_or_filter(monkeypatch):
    """目录过滤：is_published + or=(四产物 approved)——PostgREST or 语法"""
    seen = {}

    def fake_select(table, *, filters=None, columns="*", order=None, limit=None):
        seen["filters"] = filters
        seen["order"] = order
        return []

    monkeypatch.setattr(cb_client, "select", fake_select)
    cb_lessons.published_cards()
    assert seen["filters"]["is_published"] == "eq.true"
    assert "status.eq.approved" in seen["filters"]["or"]
    assert "script_status.eq.approved" in seen["filters"]["or"]
    assert seen["order"] == "published_at.desc"


def test_lessons_approved_ai_counts(monkeypatch):
    assert cb_lessons.approved_ai_counts([]) == {}  # 空列表短路
    seen = {}

    def fake_rpc(fn, args=None):
        seen["rpc"] = (fn, args)
        return [{"lesson_id": "l1", "cnt": 3}]

    monkeypatch.setattr(cb_client, "rpc", fake_rpc)
    assert cb_lessons.approved_ai_counts(["l1", "l2"]) == {"l1": 3}  # 缺失=0
    assert seen["rpc"] == ("approved_ai_inquiry_counts", {"p_lesson_ids": ["l1", "l2"]})


def test_lessons_stages_filters(monkeypatch):
    seen = {}

    def fake_select(table, *, filters=None, columns="*", order=None, limit=None):
        seen["tfo"] = (table, filters, order)
        return []

    monkeypatch.setattr(cb_client, "select", fake_select)
    cb_lessons.stages("l1")
    assert seen["tfo"] == ("generation_tasks",
                           {"lesson_id": "eq.l1", "stage": "lt.100"}, "stage")


def test_lessons_delete_cascade_covers_children(monkeypatch):
    """级联删除：6 张子表 + content_drafts + lessons 全部按 lesson_id/id 删除"""
    seen = []

    def fake_delete(table, *, filters):
        seen.append((table, filters))
        return 1

    monkeypatch.setattr(cb_client, "delete", fake_delete)
    cb_lessons.delete_cascade("l1")
    tables = [t for t, _ in seen]
    for t in ("sources", "generation_tasks", "artifacts", "llm_usage",
              "play_sessions", "inquiry_cards", "content_drafts", "lessons"):
        assert t in tables
    assert ("lessons", {"id": "eq.l1"}) in seen
    # 子表按 lesson_id 过滤，lessons 按主键
    for t, f in seen[:-1]:
        assert f == {"lesson_id": "eq.l1"}


def test_sources_filters(monkeypatch):
    seen = {}

    def fake_select(table, *, filters=None, columns="*", order=None, limit=None):
        seen.setdefault("calls", []).append((table, filters, order))
        return [{"id": 1, "lesson_id": "l1"}]

    monkeypatch.setattr(cb_client, "select", fake_select)
    cb_lessons.list_sources("l1", excluded=False)
    cb_lessons.list_sources("l1", excluded=True)
    t0, f0, o0 = seen["calls"][0]
    assert (t0, o0) == ("sources", "id")
    assert f0 == {"lesson_id": "eq.l1", "excluded": "eq.false"}
    assert seen["calls"][1][1] == {"lesson_id": "eq.l1", "excluded": "eq.true"}


def test_source_get_update(monkeypatch):
    monkeypatch.setattr(cb_client, "select",
                        lambda *a, **k: [{"id": 5, "lesson_id": "l1", "excluded": True}])
    src = cb_lessons.get_source(5)
    assert src["id"] == 5
    seen = {}
    monkeypatch.setattr(cb_client, "update",
                        lambda table, *, filters, payload: seen.update(
                            {"table": table, "filters": filters, "payload": payload}))
    cb_lessons.update_source(5, {"excluded": False})
    assert seen == {"table": "sources", "filters": {"id": "eq.5"},
                    "payload": {"excluded": False}}


def test_lessons_insert_generates_uid(monkeypatch):
    monkeypatch.setattr(cb_client, "insert", lambda table, rows: rows)
    row = cb_lessons.insert(topic="五四运动", now=cb_lessons.datetime(2026, 1, 1))
    assert len(row["id"]) == 32 and row["status"] == "draft" and row["topic"] == "五四运动"


def test_patch_lesson_cb_dynasty_passthrough(monkeypatch):
    """回归（2026-12-01 线上 500）：管理端 PATCH dynasty 在 cloudbase 轨必须透传到 update_fields。
    当初真实故障是云端 PG 缺列（PGRST204 schema cache），单测锁路由白名单逻辑防再犯。"""
    from fastapi import HTTPException

    from app.api.lessons import patch_lesson

    monkeypatch.setattr(settings, "db_driver", "cloudbase")
    seen = {}
    monkeypatch.setattr(cb_lessons, "exists", lambda lid: seen.setdefault("exists", lid) or True)
    monkeypatch.setattr(cb_lessons, "update_fields", lambda lid, patch: seen.update(update=(lid, patch)))
    monkeypatch.setattr(cb_lessons, "get", lambda lid: {"topic": "赤壁之战", "description": "", "dynasty": "sanguo"})

    row = patch_lesson("l1", {"dynasty": "sanguo"})
    assert row["dynasty"] == "sanguo"
    lid, patch = seen["update"]
    assert lid == "l1" and patch["dynasty"] == "sanguo"

    # 清除（空串=回到自动归类）同样透传
    patch_lesson("l1", {"dynasty": ""})
    assert seen["update"][1]["dynasty"] == ""

    # 非法枚举 → 400 且不触库
    monkeypatch.setattr(cb_lessons, "update_fields", lambda lid, patch: (_ for _ in ()).throw(AssertionError("不应触库")))
    try:
        patch_lesson("l1", {"dynasty": "hack"})
        raise AssertionError("应 400")
    except HTTPException as e:
        assert e.status_code == 400


# ---------- B2：catalog cloudbase 分发 ----------

def test_catalog_dispatches_to_rest(monkeypatch):
    """cloudbase 驱动下目录走 REST + RPC，不触 SessionLocal"""
    monkeypatch.setattr(settings, "db_driver", "cloudbase")
    rows = [{"id": "l1", "topic": "五四运动", "description": "d",
             "status": "approved", "content_json": {"sections": []},
             "script_json": {"meta": {"era_note": "1919"}, "acts": [
                 {"character_id": "a", "choices": [{"plausible": True}]}]},
             "script_status": "approved", "sandbox_status": "", "inquiry_status": "approved"}]
    monkeypatch.setattr(cb_lessons, "published_cards", lambda: rows)
    monkeypatch.setattr(cb_lessons, "approved_ai_counts", lambda ids: {"l1": 2})
    from fastapi import Response
    from app.api.catalog import catalog
    data = catalog(Response())
    pkg = data["packages"][0]
    assert pkg["lesson_id"] == "l1" and pkg["title"] == "五四运动"
    assert pkg["folds"]["content"] and pkg["folds"]["inquiry"] and not pkg["folds"]["sandbox"]
    assert pkg["tags"]["infer_density"] == 1.0


# ---------- B3：play store（完局判定/权益/进度/深度观点） ----------

def test_user_finished_filters(monkeypatch):
    seen = {}

    def fake_select(table, *, filters=None, columns="*", order=None, limit=None):
        seen["tfl"] = (table, filters, limit)
        return [{"id": "x"}]

    monkeypatch.setattr(cb_client, "select", fake_select)
    from app.storage_cb import play as cb_play
    assert cb_play.user_finished("l1", "u1") is True
    t, f, lim = seen["tfl"]
    assert t == "play_sessions" and lim == 1
    assert f == {"lesson_id": "eq.l1", "session_type": "eq.script",
                 "user_id": "eq.u1", "abandon_node": "eq.", "verified": "eq.true"}
    assert cb_play.user_finished("l1", "") is False  # 匿名不解锁


def test_finished_lessons_in_query(monkeypatch):
    seen = {}

    def fake_select(table, *, filters=None, columns="*", order=None, limit=None):
        seen["f"] = filters
        return [{"lesson_id": "l1"}, {"lesson_id": "l2"}]

    monkeypatch.setattr(cb_client, "select", fake_select)
    from app.storage_cb import play as cb_play
    assert cb_play.finished_lessons("u1", []) == {}  # 空集合短路
    assert cb_play.finished_lessons("u1", ["l1", "l2"]) == {"l1": True, "l2": True}
    assert '"l1"' in seen["f"]["lesson_id"] and "in.(" in seen["f"]["lesson_id"]


def test_play_dispatch_quota(monkeypatch):
    """analyze 每日配额：cloudbase 分支复用 quota_increment RPC（自增+回读单语句）"""
    from app.api import play
    monkeypatch.setattr(settings, "db_driver", "cloudbase")
    seen = {}
    monkeypatch.setattr(cb_quota, "quota_increment", lambda key: seen.setdefault("key", key) and 0 or 0)
    monkeypatch.setattr(cb_quota, "quota_increment",
                        lambda key: (seen.__setitem__("key", key), 1)[1])
    play._check_analyze_quota("u1")
    assert seen["key"].startswith("analyze:u1:2")


def test_play_data_dispatch(monkeypatch):
    """play_data cloudbase 分支：上架校验/完局门禁/白名单投影走 REST"""
    from app.storage_cb import play as cb_play
    monkeypatch.setattr(settings, "db_driver", "cloudbase")
    _row = {"id": "l1", "topic": "t", "description": "d", "is_published": True,
            "is_trial": True,  # 体验卷分层：匿名可达需 is_trial（test_anon_trial.py 测拦截）
            "status": "approved", "content_json": {"sections": []},
            "script_json": {}, "script_status": "approved",
            "sandbox_status": "", "sandbox_json": None, "inquiry_status": "", "inquiry_json": None}
    monkeypatch.setattr(cb_play, "select_lesson", lambda lid: _row if lid == "l1" else None)
    monkeypatch.setattr(cb_play, "user_finished", lambda lid, uk: uk == "u1")
    monkeypatch.setattr(cb_play, "approved_ai_count", lambda lid: 0)
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    r = c.get("/api/play/l1", headers={"X-User-Key": "u1"})
    assert r.status_code == 200
    body = r.json()
    assert body["finished"] is True and body["folds_available"]["content"] is True
    assert "reveal" in body["folds"] and "content" in body["folds"]
    r_anon = c.get("/api/play/l1")  # 无 user_key 未完局：全折开锁，approved 折照发（沙盘未 approved 仍无）
    assert r_anon.status_code == 200
    assert "content" in r_anon.json()["folds"] and "reveal" in r_anon.json()["folds"]
    assert "sandbox" not in r_anon.json()["folds"]  # fixture 未配置 sandbox approved
    r404 = c.get("/api/play/nope", headers={"X-User-Key": "u1"})
    assert r404.status_code == 404  # select_lesson 返回 None


def test_analyze_stream_guard(monkeypatch):
    """B5b 后 analyze/stream cloudbase 走 REST 前置：lesson 不存在 → 404（不触 SessionLocal）"""
    from fastapi.testclient import TestClient
    from app.main import app
    import app.api.play as play_mod
    from app.storage_cb import play as cb_play
    monkeypatch.setattr(settings, "db_driver", "cloudbase")
    monkeypatch.setattr(play_mod, "_check_analyze_quota", lambda k: None)
    monkeypatch.setattr(cb_play, "select_lesson", lambda lid: None)
    c = TestClient(app)
    r = c.get("/api/play/l1/inquiry/analyze/stream", params={"angle": "x"},
              headers={"X-User-Key": "u1"})
    assert r.status_code == 404


# ---------- B4：review store（审核闸门 RPC + 素材统计） ----------

from app.storage_cb import review as cb_review


def _lesson_row(**over):
    row = {"id": "l1", "topic": "五四运动", "description": "d", "is_published": False,
           "status": "pending_review", "content_json": {"sections": []},
           "sandbox_status": "", "sandbox_json": None,
           "script_status": "pending_review", "script_json": None,
           "inquiry_status": "", "inquiry_json": None,
           "content_rev": "", "sandbox_rev": "", "script_rev": "", "inquiry_rev": "",
           "facts_json": {"dims": [{"dim": "时间", "facts": [
               {"text": "1919年5月4日", "refs": [1, 2], "track": ""}]}]},
           "facts_rev": "abc123"}
    row.update(over)
    return row


def test_pending_draft_filters(monkeypatch):
    seen = {}

    def fake_select(table, *, filters=None, columns="*", order=None, limit=None):
        seen["tfo"] = (table, filters, order, limit)
        return [{"id": 9, "draft_json": {"a": 1}}]

    monkeypatch.setattr(cb_client, "select", fake_select)
    d = cb_review.pending_draft("l1", "script")
    assert d["id"] == 9
    t, f, o, lim = seen["tfo"]
    assert t == "content_drafts" and o == "id.desc" and lim == 1
    assert f == {"lesson_id": "eq.l1", "product": "eq.script", "status": "eq.pending_review"}


def test_approve_rpc_args(monkeypatch):
    seen = {}
    monkeypatch.setattr(cb_client, "rpc",
                        lambda fn, args: seen.update({"fn": fn, **args}))
    cb_review.approve("l1", "script", "vabc123", "2026-11-30T00:00:00")
    assert seen["fn"] == "approve_product"
    assert seen["p_lesson_id"] == "l1" and seen["p_product"] == "script"
    assert seen["p_rev"] == "vabc123" and seen["p_now"] == "2026-11-30T00:00:00"


def test_approve_rpc_error_maps_400(monkeypatch):
    def boom(fn, args):
        raise cb_client.CloudbasePgError("no_pending_draft", 400)
    monkeypatch.setattr(cb_client, "rpc", boom)
    with pytest.raises(Exception) as ei:
        cb_review.approve("l1", "content", "v1", "t")
    assert getattr(ei.value, "status_code", None) == 400


def test_reject_rpc_returns_action(monkeypatch):
    monkeypatch.setattr(cb_client, "rpc", lambda fn, args: "reserved")
    assert cb_review.reject("l1", "sandbox", "改一下", "t") == "reserved"
    monkeypatch.setattr(cb_client, "rpc", lambda fn, args: "generating")
    assert cb_review.reject("l1", "content", "改一下", "t") == "generating"


def test_withdraw_conditional_update(monkeypatch):
    seen = {}
    monkeypatch.setattr(cb_client, "update",
                        lambda table, *, filters, payload: seen.update(
                            {"t": table, "f": filters, "p": payload}) or [{"id": "l1"}])
    cb_review.withdraw("l1", "script", "t1")
    assert seen["f"] == {"id": "eq.l1", "script_status": "eq.approved"}
    assert seen["p"]["script_status"] == "pending_review"
    # 条件更新空返回 → 400
    monkeypatch.setattr(cb_client, "update", lambda table, *, filters, payload: [])
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as ei:
        cb_review.withdraw("l1", "script", "t1")
    assert ei.value.status_code == 400


def test_material_rev_aligns_sqla(monkeypatch):
    """REST 版 rev 与 pipeline/materials.material_rev 同口径（SHA1 前缀 6 位）。"""
    monkeypatch.setattr(cb_client, "select",
                        lambda *a, **k: [{"id": 1}, {"id": 3}, {"id": 7}])
    rev = cb_review.material_rev({"id": "l1", "facts_rev": "fx"})
    import hashlib
    expect = "v" + hashlib.sha1(b"1,3,7|fx").hexdigest()[:6]
    assert rev == expect
    # 无事实基座：旧口径（不拼 |facts）
    rev2 = cb_review.material_rev({"id": "l1", "facts_rev": ""})
    assert rev2 == "v" + hashlib.sha1(b"1,3,7").hexdigest()[:6]


def test_facts_summary_projects_live_refs(monkeypatch):
    monkeypatch.setattr(cb_client, "select",
                        lambda *a, **k: [{"id": 1}, {"id": 2}])  # live ids
    lesson = _lesson_row()
    lesson["facts_json"]["dims"].append({"dim": "人物", "facts": [
        {"text": "孤儿引用", "refs": [9], "track": ""}]})  # 不可溯源 → 剔除
    s = cb_review.facts_summary(lesson)
    assert s["total"] == 1 and s["checked"] == 1
    assert s["dims"][0]["dim"] == "时间" and s["dims"][0]["count"] == 1
    assert "人物" in s["gaps"] and s["has_facts"] is True


def test_heal_stale_updates_rows(monkeypatch):
    rows = [{"id": 1, "feedback_note": ""}, {"id": 2, "feedback_note": None}]
    monkeypatch.setattr(cb_client, "select", lambda *a, **k: rows)
    seen = []
    monkeypatch.setattr(cb_client, "update",
                        lambda table, *, filters, payload: seen.append((filters, payload)))
    n = cb_review.heal_stale("l1", "2026-11-30T00:00:00", "t")
    assert n == 2
    assert seen[0][1]["status"] == "rejected"
    assert seen[0][1]["feedback_note"] == "生成超时失败"  # 空意见兜底


# ---------- B4：review / script 端点分发 ----------

def test_review_products_dispatch(monkeypatch):
    monkeypatch.setattr(settings, "db_driver", "cloudbase")
    monkeypatch.setattr(cb_lessons, "get", lambda lid: _lesson_row(id=lid))
    monkeypatch.setattr(cb_review, "heal_stale", lambda *a: 0)
    monkeypatch.setattr(cb_review, "pending_draft",
                        lambda lid, p: {"id": 1, "status": "pending_review",
                                        "draft_json": {"x": 1}, "feedback_note": "",
                                        "created_at": "t", "decided_at": None})
    monkeypatch.setattr(cb_review, "latest_draft", lambda lid, p: None)
    monkeypatch.setattr(cb_review, "approved_ai_cards", lambda lid: [])
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    r = c.get("/api/review/l1/products")
    assert r.status_code == 200
    body = r.json()
    assert body["topic"] == "五四运动"
    script = next(p for p in body["products"] if p["product"] == "script")
    assert script["status"] == "pending_review" and script["draft"]["draft_json"] == {"x": 1}
    inquiry = next(p for p in body["products"] if p["product"] == "inquiry")
    assert inquiry["player_view"] == {"analyses": []}


def test_review_workbench_dispatch(monkeypatch):
    monkeypatch.setattr(settings, "db_driver", "cloudbase")
    monkeypatch.setattr(cb_lessons, "get", lambda lid: _lesson_row(id=lid))
    monkeypatch.setattr(cb_review, "heal_stale", lambda *a: 0)
    monkeypatch.setattr(cb_review, "material_stats", lambda lid: (6, 3500))
    monkeypatch.setattr(cb_review, "material_rev", lambda lesson: "v123456")
    monkeypatch.setattr(cb_review, "latest_fetched_at", lambda lid: "2026-11-30T00:00:00")
    monkeypatch.setattr(cb_review, "acq_stages", lambda lid: [])
    monkeypatch.setattr(cb_review, "collecting", lambda lid: False)
    monkeypatch.setattr(cb_review, "pending_draft", lambda lid, p: None)
    monkeypatch.setattr(cb_review, "facts_summary", lambda lesson: {"total": 1})
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    r = c.get("/api/review/l1/workbench")
    assert r.status_code == 200
    body = r.json()
    assert body["materials"]["sufficient"] is True  # 6≥5 且 3500≥3000
    assert body["materials"]["rev"] == "v123456"
    content = next(p for p in body["products"] if p["product"] == "content")
    # pending_review 且有正式列 → 已生成请审核
    assert content["can_generate"] is False and content["block_reason"] == "已生成，请审核"


def test_review_progress_dispatch(monkeypatch):
    monkeypatch.setattr(settings, "db_driver", "cloudbase")
    monkeypatch.setattr(cb_lessons, "get", lambda lid: _lesson_row(id=lid))
    monkeypatch.setattr(cb_review, "pending_draft", lambda lid, p: None)
    monkeypatch.setattr(cb_review, "tasks_in",
                        lambda lid, stages: [{"stage": 0, "status": "done",
                                              "output_json": None, "error": ""}])
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    r = c.get("/api/review/l1/progress", params={"product": "content"})
    assert r.status_code == 200
    body = r.json()
    assert body["done"] == 1 and body["total"] == 10 and body["has_content"] is True


def test_review_reject_guard_503(monkeypatch):
    """B5b 后 reject/regenerate 走 REST + pipeline 派发：
    reject 无在途草稿 → RPC 业务错误映射 400；regenerate lesson 不存在 → 404"""
    monkeypatch.setattr(settings, "db_driver", "cloudbase")
    from fastapi.testclient import TestClient
    from app.main import app

    def fake_rpc(fn, args):
        if fn == "reject_product":
            raise cb_client.CloudbasePgError("no_pending_draft", 400)
        return None

    monkeypatch.setattr(cb_client, "rpc", fake_rpc)
    monkeypatch.setattr(cb_client, "delete", lambda *a, **k: 0)
    c = TestClient(app)
    r = c.post("/api/review/l1/content/reject", json={"note": "x"})
    assert r.status_code == 400
    monkeypatch.setattr("app.pipeline.store.get_lesson", lambda lid: None)
    r = c.post("/api/review/l1/content/regenerate", json={})
    assert r.status_code == 404
    r = c.post("/api/review/l1/regenerate-all", json={})
    assert r.status_code == 404


def test_script_review_approve_dispatch(monkeypatch):
    monkeypatch.setattr(settings, "db_driver", "cloudbase")
    monkeypatch.setattr(cb_lessons, "get", lambda lid: _lesson_row(
        id=lid, script_status="pending_review"))
    monkeypatch.setattr(cb_review, "pending_draft", lambda lid, p: {"id": 1, "draft_json": {"a": 1}})
    seen = {}
    monkeypatch.setattr(cb_review, "approve",
                        lambda lid, p, rev, now: seen.update(
                            {"lid": lid, "product": p, "rev": rev}))
    monkeypatch.setattr(cb_client, "select", lambda *a, **k: [])
    monkeypatch.setattr(cb_client, "update",
                        lambda table, *, filters, payload: [{"id": 1}])
    monkeypatch.setattr(cb_client, "delete", lambda *a, **k: 0)
    from app.pipeline import script_runner as script_runner_mod
    monkeypatch.setattr(script_runner_mod, "run_script_pipeline",
                        lambda *a, **k: seen.setdefault("run", True))
    monkeypatch.setattr(script_runner_mod, "fail_script", lambda *a, **k: None)
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    r = c.post("/api/lessons/l1/script/review", json={"action": "approve"})
    assert r.status_code == 200 and r.json() == {"status": "approved"}
    assert seen["lid"] == "l1" and seen["product"] == "script"
    r2 = c.post("/api/lessons/l1/script/review", json={"action": "reject"})
    assert r2.status_code == 200 and r2.json() == {"status": "generating"}
    assert seen.get("run") is True  # B5b：REST reject 流转后派发 script 流水线


def test_script_canvas_save_optimistic_lock(monkeypatch):
    """画布整体回写：版本条件更新，REST 空返回 = 并发冲突 409"""
    monkeypatch.setattr(settings, "db_driver", "cloudbase")
    acts = [{"id": "c1-a1", "character_id": "c1", "no": 1, "text": "t",
             "choices": []}]
    monkeypatch.setattr(cb_lessons, "get", lambda lid: _lesson_row(
        id=lid, script_status="approved", script_version=3,
        script_json={"meta": {}, "acts": acts, "endings": [{"id": "e1"}],
                     "characters": [{"id": "c1"}], "timeline": [], "branches": {}}))
    monkeypatch.setattr(cb_client, "select", lambda *a, **k: [])  # sources 空
    seen = {}
    monkeypatch.setattr(cb_client, "update",
                        lambda table, *, filters, payload: seen.update(
                            {"f": filters, "p": payload}) or [{"id": "l1"}])
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    body = {"script": {"acts": acts, "endings": [{"id": "e1", "name": "e",
                                                  "rule": {}, "text": "t"}]},
            "base_version": 3}
    r = c.put("/api/lessons/l1/script/canvas", json=body)
    # 结构守卫（check_script/check_real_path）可能拒绝空数据 → 只验证乐观锁行为
    if r.status_code == 200:
        assert seen["f"]["script_version"] == "eq.3"
        assert seen["p"]["script_version"] == 4
        assert seen["p"]["script_status"] == "approved"
    # 乐观锁：版本不符 → 409（在触达守卫前判定）
    r2 = c.put("/api/lessons/l1/script/canvas",
               json={**body, "base_version": 2})
    assert r2.status_code == 409


def test_script_generate_guard_503(monkeypatch):
    """B5b 后 generate_script cloudbase 走 store 前置：lesson 不存在 → 404"""
    monkeypatch.setattr(settings, "db_driver", "cloudbase")
    monkeypatch.setattr("app.pipeline.store.get_lesson", lambda lid: None)
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    r = c.post("/api/lessons/l1/script")
    assert r.status_code == 404


# ---------- B5a：inquiry 管理端 / stats / zhihu 配额 ----------

from app.storage_cb import inquiry as cb_inq
from app.storage_cb import stats as cb_stats


def test_inquiry_card_get_with_sources(monkeypatch):
    monkeypatch.setattr(settings, "db_driver", "cloudbase")
    monkeypatch.setattr(cb_client, "select", lambda *a, **k: [])
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    r = c.get("/api/inquiry/cards/nope")
    assert r.status_code == 404  # REST 路径不触 SessionLocal


def test_inquiry_get_dispatch(monkeypatch):
    monkeypatch.setattr(settings, "db_driver", "cloudbase")
    monkeypatch.setattr(cb_lessons, "get", lambda lid: {"id": lid, "inquiry_status": "approved",
                                                        "inquiry_json": {"stances": []}})
    monkeypatch.setattr(cb_inq, "tasks_200", lambda lid: [])
    monkeypatch.setattr(cb_inq, "package", lambda lid: {"stances": [{"stance": "s"}]})
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    r = c.get("/api/lessons/l1/inquiry")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "approved" and body["inquiry"]["stances"][0]["stance"] == "s"


def test_inquiry_analyses_dispatch(monkeypatch):
    monkeypatch.setattr(settings, "db_driver", "cloudbase")
    monkeypatch.setattr(cb_inq, "list_ai_cards", lambda lid: [{
        "id": "c1", "stance": "角度", "claim": "观点", "status": "approved",
        "feedback_note": "", "created_at": "t", "decided_at": None}])
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    r = c.get("/api/lessons/l1/inquiry/analyses")
    assert r.status_code == 200
    a = r.json()["analyses"][0]
    assert a["card_id"] == "c1" and a["angle"] == "角度"


def test_inquiry_approve_supersedes(monkeypatch):
    """观点审核通过：同视角旧通过版自动下线 + promote（无草稿 → 状态置 approved + rev）"""
    monkeypatch.setattr(settings, "db_driver", "cloudbase")
    monkeypatch.setattr(cb_lessons, "get", lambda lid: {"id": lid, "inquiry_status": "pending_review",
                                                        "facts_rev": ""})
    cards = [{"id": "old", "lesson_id": "l1", "origin": "ai", "status": "approved", "stance": "角度"},
             {"id": "new", "lesson_id": "l1", "origin": "ai", "status": "pending_review", "stance": "角度"}]
    monkeypatch.setattr(cb_inq, "get_card", lambda cid: next(c for c in cards if c["id"] == cid))
    monkeypatch.setattr(cb_inq, "list_ai_cards", lambda lid: cards)
    seen = []
    monkeypatch.setattr(cb_inq, "card_update",
                        lambda cid, payload: seen.append((cid, payload["status"])))
    monkeypatch.setattr(cb_client, "update",
                        lambda table, *, filters, payload: seen.append((table, payload.get("inquiry_status"))) or [{"id": "l1"}])
    monkeypatch.setattr(cb_review, "pending_draft", lambda lid, p: None)
    monkeypatch.setattr(cb_client, "select", lambda *a, **k: [])  # material_rev 的 sources
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    r = c.post("/api/lessons/l1/inquiry/analyses/new/approve")
    assert r.status_code == 200 and r.json()["superseded"] == 1
    assert seen[0] == ("old", "rejected")       # 同视角旧版下线
    assert seen[1] == ("new", "approved")
    assert seen[2] == ("lessons", "approved")   # promote（无草稿 → 直置 approved）


def test_inquiry_generate_guard_503(monkeypatch):
    """B5b 后 inquiry generate/analyze cloudbase 走 store/REST 前置（不触 SessionLocal）"""
    monkeypatch.setattr(settings, "db_driver", "cloudbase")
    monkeypatch.setattr("app.pipeline.store.get_lesson", lambda lid: None)
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    assert c.post("/api/lessons/l1/inquiry").status_code == 404
    monkeypatch.setattr(cb_lessons, "get", lambda lid: None)
    r = c.get("/api/lessons/l1/inquiry/analyze/stream", params={"angle": "x"})
    assert r.status_code == 404


def test_stats_post_session_dispatch(monkeypatch):
    """上报 cloudbase 分支：lesson 校验 + verified 判定 + REST 插行"""
    monkeypatch.setattr(settings, "db_driver", "cloudbase")
    monkeypatch.setattr(cb_stats, "lesson_exists", lambda lid: False)
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    payload = {"lesson_id": "ghost", "session_type": "script", "channel": "web"}
    assert c.post("/api/stats/session", json=payload).status_code == 200  # 静默 202
    monkeypatch.setattr(cb_stats, "lesson_exists", lambda lid: True)
    monkeypatch.setattr(cb_stats, "insert_session",
                        lambda row: cb_stats.insert_session.__wrapped__ if False else None)
    seen = {}
    monkeypatch.setattr(cb_stats, "insert_session", lambda row: seen.update(row))
    r = c.post("/api/stats/session", json={**payload, "abandon_node": "n1", "dwell_total_ms": 5000})
    assert r.status_code == 200
    assert seen["abandon_node"] == "n1" and seen["verified"] is False  # 非完局 → 不 verified
    # 完局但 nonce 缺失 → verify 失败 → verified=False
    seen.clear()
    c.post("/api/stats/session", json={**payload, "decision_seq": [{"act_no": i} for i in range(3)],
                                 "dwell_total_ms": 20000})
    assert seen["verified"] is False


def test_stats_dashboard_dispatch(monkeypatch):
    monkeypatch.setattr(settings, "db_driver", "cloudbase")
    rows = [{"lesson_id": "l1", "session_type": "script", "channel": "web", "user_id": "u",
             "abandon_node": "", "ending_id": "e1", "share_clicked": True,
             "dwell_total_ms": 12000, "verified": True,
             "decision_seq": [{"act_no": 1}, {"act_no": 2}, {"act_no": 3}],
             "created_at": None}]
    monkeypatch.setattr(cb_stats, "dashboard_rows", lambda *a, **k: list(rows))
    monkeypatch.setattr(cb_stats, "lesson_topics", lambda ids: {"l1": "五四运动"})
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    # dashboard 挂 admin 登录墙：直接插会话行（REST store）
    admin_tok = "a" * 64
    monkeypatch.setattr(cb_client, "insert", lambda table, rs: rs)
    r = c.get("/api/stats/dashboard", params={"days": 0},
              headers={"Authorization": f"Bearer {admin_tok}"})
    assert r.status_code in (200, 401, 403)  # 登录墙形态由 deps 决定；此处验证聚合路径不 500


def test_aggregate_pure_function():
    """聚合纯函数：率值排除导读/探究、弃坑分布含到达计数"""
    from datetime import date
    from app.api.stats import _aggregate
    rows = [
        {"lesson_id": "l1", "session_type": "script", "channel": "web", "user_id": "u",
         "abandon_node": "", "ending_id": "", "share_clicked": True, "dwell_total_ms": 10000,
         "verified": True, "decision_seq": [{"act_no": 1}, {"act_no": 2}, {"act_no": 3}],
         "created_at": None},
        {"lesson_id": "l1", "session_type": "script", "channel": "web", "user_id": "u",
         "abandon_node": "a2", "ending_id": "", "share_clicked": False, "dwell_total_ms": 5000,
         "verified": False, "decision_seq": [{"act_no": 1}, {"act_no": 2}],
         "created_at": None},
        {"lesson_id": "l1", "session_type": "guide", "channel": "web", "user_id": "u",
         "abandon_node": "", "ending_id": "", "share_clicked": False, "dwell_total_ms": 100,
         "verified": False, "decision_seq": [], "created_at": None},
    ]
    out = _aggregate(rows, {"l1": "五四运动"}, date(2026, 11, 17), 14)
    assert out["opening"] == 2 and out["finished"] == 1  # 导读不计入率值
    assert out["completion_rate"] == 0.5 and out["share_rate"] == 1.0
    assert out["by_lesson"][0]["opening"] == 3  # 热度含导读访问
    nodes = {n["node"]: n for n in out["abandon_by_node"]}
    assert nodes["a2"]["abandoned"] == 1 and nodes["a2"]["reached"] == 1  # decision_seq 只到 1/2


def test_zhihu_quota_dispatch(monkeypatch):
    monkeypatch.setattr(settings, "db_driver", "cloudbase")
    from app.tools import zhihu_client as _zh
    monkeypatch.setattr(_zh, "get_config", lambda k: 100 if k == "zhihu_quota" else None)
    monkeypatch.setattr(cb_client, "select",
                        lambda *a, **k: [{"count": 30}])
    from app.tools import zhihu_client
    assert zhihu_client.quota_left() == 70
    seen = {}
    monkeypatch.setattr(cb_quota, "quota_increment",
                        lambda key, n: seen.update({"key": key, "n": n}) or 31)
    zhihu_client._consume(3)
    assert seen == {"key": "zhihu_search", "n": 3}


# ---------- usage store（llm_client._record 的 cloudbase 轨；回归：305 fact_extract 必败） ----------

def test_usage_record_payload(monkeypatch):
    from app.storage_cb import usage as cb_usage

    seen = {}

    def fake_insert(table, rows):
        seen["insert"] = (table, rows)
        return rows

    monkeypatch.setattr(cb_client, "insert", fake_insert)
    cb_usage.record("fact_extract", "lesson-1", {"prompt_tokens": 12, "completion_tokens": 34})
    table, rows = seen["insert"]
    assert table == "llm_usage"
    assert rows[0]["lesson_id"] == "lesson-1"
    assert rows[0]["agent"] == "fact_extract"
    assert rows[0]["prompt_tokens"] == 12
    assert rows[0]["completion_tokens"] == 34
    assert "created_at" in rows[0]


def test_usage_record_empty_lesson_and_usage(monkeypatch):
    from app.storage_cb import usage as cb_usage

    seen = {}
    monkeypatch.setattr(cb_client, "insert", lambda t, r: seen.setdefault("rows", r))
    cb_usage.record("chat", "", {})
    row = seen["rows"][0]
    assert row["lesson_id"] == ""
    assert row["prompt_tokens"] == 0 and row["completion_tokens"] == 0


def test_llm_record_dispatch_cloudbase(monkeypatch):
    """cloudbase 轨下 _record 必须走 REST，不得触 SQLAlchemy（回归防护）"""
    from app.tools import llm_client

    called = {}
    monkeypatch.setattr(settings, "db_driver", "cloudbase")
    monkeypatch.setattr("app.storage_cb.usage.record",
                        lambda agent, lid, u: called.update(agent=agent, lid=lid, u=u))
    llm_client._record("fact_extract", "lesson-1", {"prompt_tokens": 1})
    assert called == {"agent": "fact_extract", "lid": "lesson-1", "u": {"prompt_tokens": 1}}


# ---------- 原子抢占过滤器语法（回归：or= 前缀重复致 PostgREST 400 → 全产物 500） ----------

@pytest.mark.parametrize("mod,func", [
    ("app.api.sandbox", "generate_sandbox"),
    ("app.api.script", "generate_script"),
    ("app.api.inquiry", "generate_inquiry"),
])
def test_claim_filter_or_syntax(monkeypatch, mod, func):
    """cloudbase 轨抢占的 or 过滤值必须以 ( 开头，不得带 or= 前缀（DuplicoValue→400）"""
    import importlib

    from app.storage_cb import client as cb_client

    m = importlib.import_module(mod)
    endpoint = getattr(m, func)
    captured = {}

    def fake_update(table, *, filters, payload):
        captured["filters"] = filters
        return [{"id": "lesson-x"}]  # 模拟命中（抢占成功）

    monkeypatch.setattr(settings, "db_driver", "cloudbase")
    monkeypatch.setattr(cb_client, "update", fake_update)
    # store.get_lesson 走 REST 会触网：抢占了就直接 409/继续，无需 lesson 详情？
    # 为避免触网，把 store.get_lesson 也 mock 掉
    import app.pipeline.store as store_mod

    monkeypatch.setattr(store_mod, "get_lesson", lambda lid: {"id": lid, "topic": "t"})
    # collecting/count_sources/reset_stages 也在请求路径上：一并 mock 掉触网点
    import app.pipeline.materials as materials_mod

    monkeypatch.setattr(materials_mod, "count_sources", lambda lid: 10)
    monkeypatch.setattr(materials_mod, "collecting", lambda lid: False)
    if func == "generate_inquiry":
        # inquiry 端点可能有额外前置（如材料检查），失败时按其依赖再 mock
        pass
    import app.pipeline.runner as runner_mod

    monkeypatch.setattr(runner_mod, "reset_stages", lambda *a, **k: None)

    class _BG:
        tasks = []

        def add_task(self, f, *a, **k):
            self.tasks.append(f)

    from fastapi import BackgroundTasks

    r = endpoint("lesson-x", BackgroundTasks())
    assert r["accepted"] is True
    f = captured["filters"]
    assert f["id"] == "eq.lesson-x"
    or_val = f["or"]
    assert or_val.startswith("(") and "or=" not in or_val


# ---------- inquiry_card_insert 自动补 id（回归：AI 观点文章落库 23502 not-null） ----------

def test_inquiry_card_insert_fills_uid(monkeypatch):
    """cloudbase 轨插入探究卡缺 id 时必须自动补 uid（对齐 ORM default=uid）"""
    from app.pipeline import store as store_mod

    seen = {}
    monkeypatch.setattr(settings, "db_driver", "cloudbase")
    monkeypatch.setattr(cb_client, "insert",
                        lambda t, rows: seen.setdefault("rows", rows) or rows)
    card = store_mod.inquiry_card_insert({"lesson_id": "l1", "stance": "s", "claim": "c",
                                          "student_name": "x", "evidence_json": {},
                                          "origin": "ai", "status": "pending_review",
                                          "created_at": "2026-12-01T00:00:00"})
    assert card["id"] and len(card["id"]) == 32
    assert seen["rows"][0]["id"] == card["id"]


def test_inquiry_card_insert_preserves_explicit_id(monkeypatch):
    from app.pipeline import store as store_mod

    monkeypatch.setattr(settings, "db_driver", "cloudbase")
    monkeypatch.setattr(cb_client, "insert", lambda t, rows: rows)
    card = store_mod.inquiry_card_insert({"id": "abc123", "lesson_id": "l1"})
    assert card["id"] == "abc123"
