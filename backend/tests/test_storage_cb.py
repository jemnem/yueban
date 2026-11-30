"""storage_cb（CloudBase PG REST 驱动）单测：mock 网关客户端，不触网。

覆盖：settings_store 的 REST 语义（查/插/改/删）+ config_store 按 db_driver 分发。
真实网关联通性由 scripts/cloudbase_pilot.py 对试点环境验证（P1）。
"""
import pytest

from app import config_store
from app.config import settings
from app.storage_cb import client as cb_client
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
