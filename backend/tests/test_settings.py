"""任务 3：配置中心——get/set 回环、密钥加密落库、掩码、白名单、回落与热生效"""
import pytest
from fastapi.testclient import TestClient

from app.api.deps import require_admin
from app.config import settings
from app.config_store import get_config, set_config
from app.db import SessionLocal
from app.main import app
from app.models import AppSetting

client = TestClient(app)


@pytest.fixture(autouse=True)
def clean_settings():
    yield
    with SessionLocal() as s:
        s.query(AppSetting).delete()
        s.commit()


def _login() -> str:
    return client.post("/api/auth/login", json={"username": "admin", "password": "testpass"}).json()["token"]


def _put(key: str, value, token: str | None = None):
    h = {"Authorization": f"Bearer {token or _login()}"}
    return client.put("/api/settings", json={"key": key, "value": value}, headers=h)


# ---------- 存储层回环 ----------

def test_roundtrip_plain():
    set_config("llm_model", "test-model-x")
    assert get_config("llm_model") == "test-model-x"


def test_int_type_unified():
    set_config("zhihu_quota", "123")
    got = get_config("zhihu_quota")
    assert got == 123 and isinstance(got, int)
    set_config("zhihu_quota", 456)
    assert get_config("zhihu_quota") == 456


def test_secret_encrypted_at_rest():
    plain = "super-plain-secret-9f3a"
    set_config("zhihu_access_secret", plain)
    with SessionLocal() as s:
        raw = s.get(AppSetting, "zhihu_access_secret").value
    assert plain not in raw  # 原始行不含明文
    assert get_config("zhihu_access_secret") == plain  # 读出解密还原


def test_fallback_to_env_and_null_clear():
    assert get_config("llm_timeout") == settings.llm_timeout  # DB 无值回落 env
    set_config("llm_timeout", 99)
    assert get_config("llm_timeout") == 99
    set_config("llm_timeout", None)
    assert get_config("llm_timeout") == settings.llm_timeout  # 删行回落
    with SessionLocal() as s:
        assert s.get(AppSetting, "llm_timeout") is None


# ---------- API ----------

def test_get_masks_secret():
    set_config("llm_api_key", "sk-abcdef123456")
    d = client.get("/api/settings", headers={"Authorization": f"Bearer {_login()}"}).json()
    item = d["groups"]["llm"]["llm_api_key"]
    assert item["value"] == "****3456" and item["masked"] and item["db_override"]
    assert "sk-abcdef123456" not in str(d)  # 全响应不含明文


def test_empty_secret_put_keeps_old():
    set_config("llm_api_key", "old-key")
    r = _put("llm_api_key", "")
    assert r.status_code == 200
    assert get_config("llm_api_key") == "old-key"  # 留空不覆盖


def test_unknown_key_400():
    assert _put("admin_password_hash", "x").status_code == 400
    assert _put("no_such_key", "x").status_code == 400


def test_invalid_int_400():
    assert _put("zhihu_quota", "abc").status_code == 400
    assert _put("max_concurrent_generations", "1.5").status_code == 400


def test_int_value_accepted():
    assert _put("llm_timeout", 120).status_code == 200
    assert get_config("llm_timeout") == 120


def test_no_token_401():
    # conftest 全局放行 require_admin；401 用例需恢复真实校验（参照 test_stats）
    app.dependency_overrides.pop(require_admin, None)
    try:
        assert client.get("/api/settings").status_code == 401
        assert client.put("/api/settings", json={"key": "llm_model", "value": "x"}).status_code == 401
    finally:
        app.dependency_overrides[require_admin] = lambda: None


def test_quota_hot_effect():
    # 改 zhihu_quota 后 get_config 立即返回新值（模拟热生效，无需重启）
    assert _put("zhihu_quota", 123).status_code == 200
    assert get_config("zhihu_quota") == 123


# ---------- 优先级模型（运维覆盖：env 非空 > DB） ----------

def test_env_overrides_db_for_str_and_secret(monkeypatch):
    """用户决策 2026-11-28：.env 非空 = 运维覆盖通道，优先于配置页填的 DB 值"""
    set_config("llm_api_key", "sk-db-value")
    monkeypatch.setattr(settings, "llm_api_key", "sk-env-value")
    assert get_config("llm_api_key") == "sk-env-value"
    # GET 掩码取生效值（env 的尾 4 位），并带 env_override 标记
    d = client.get("/api/settings", headers={"Authorization": f"Bearer {_login()}"}).json()
    item = d["groups"]["llm"]["llm_api_key"]
    assert item["env_override"] is True and item["value"] == "****alue"
    # env 清空（运维移除覆盖）→ DB 值恢复生效
    monkeypatch.setattr(settings, "llm_api_key", "")
    assert get_config("llm_api_key") == "sk-db-value"


def test_db_overrides_empty_env():
    """.env 默认为空 → 配置页填的 DB 值生效（日常路径）"""
    assert get_config("llm_api_key") == ""  # env 空
    set_config("llm_api_key", "sk-from-page")
    assert get_config("llm_api_key") == "sk-from-page"


# ---------- 连通性测试端点 ----------

def test_llm_connectivity_missing_config():
    """配置不全时返回可读结论而非 500"""
    monkeypatch = __import__("pytest").MonkeyPatch()
    monkeypatch.setattr(settings, "llm_base_url", "", raising=False)
    r = client.post("/api/settings/test/llm", headers={"Authorization": f"Bearer {_login()}"})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is False and "配置不完整" in body["message"]


def test_llm_connectivity_success(monkeypatch):
    import httpx
    monkeypatch.setattr(settings, "llm_base_url", "https://fake.llm", raising=False)
    monkeypatch.setattr(settings, "llm_api_key", "sk-test", raising=False)
    monkeypatch.setattr(settings, "llm_model", "test-model", raising=False)

    def fake_post(url, headers=None, json=None, timeout=None):
        assert url.endswith("/chat/completions") and json["max_tokens"] == 1

        class R:
            status_code = 200
            text = "{}"

            def json(self):
                return {"choices": [{"message": {"content": "pong"}}]}

        return R()

    monkeypatch.setattr(httpx, "post", fake_post)
    r = client.post("/api/settings/test/llm", headers={"Authorization": f"Bearer {_login()}"})
    body = r.json()
    assert body["ok"] is True and "连通正常" in body["message"] and body["latency_ms"] >= 0


def test_zhihu_connectivity_failure_message(monkeypatch):
    import httpx
    monkeypatch.setattr(settings, "zhihu_api_base_url", "https://fake.zhihu", raising=False)
    monkeypatch.setattr(settings, "zhihu_access_secret", "secret-x", raising=False)

    class R:
        status_code = 401
        text = "unauthorized"

        def json(self):
            return {}

    monkeypatch.setattr(httpx, "get", lambda *a, **k: R())
    r = client.post("/api/settings/test/zhihu", headers={"Authorization": f"Bearer {_login()}"})
    body = r.json()
    assert body["ok"] is False and "HTTP 401" in body["message"]
