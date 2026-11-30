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
