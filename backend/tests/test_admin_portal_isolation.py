"""部署隔离（spec: add-admin-portal-isolation）：SERVICE_ROLE 路由裁剪、后台任务守卫。

角色裁剪断言用「404 vs 401」区分存在性：被裁剪的端点 404（不挂载），
存在但挂墙的端点 401（缺凭证）。公开端点探测用 /api/catalog（无副作用的只读接口）。
"""
import pytest
from fastapi.testclient import TestClient

from app.core import role
from app.main import create_app


@pytest.fixture()
def public_client(monkeypatch):
    monkeypatch.setenv("SERVICE_ROLE", "public")
    return TestClient(create_app())


@pytest.fixture()
def admin_client(monkeypatch):
    monkeypatch.setenv("SERVICE_ROLE", "admin")
    return TestClient(create_app())


# ---------- 角色裁剪 ----------

def test_public_role_trims_admin_routes(public_client):
    # 管理组全部 404（不挂载，不泄露存在性）
    assert public_client.get("/api/lessons").status_code == 404
    assert public_client.post("/api/auth/login", json={"username": "x", "password": "y"}).status_code == 404
    assert public_client.get("/api/ops/board").status_code == 404
    assert public_client.get("/api/settings").status_code == 404
    # 公开组与探活正常
    assert public_client.get("/api/catalog").status_code == 200
    assert public_client.get("/healthz").status_code == 200


def test_admin_role_trims_public_routes(admin_client):
    # 公开组 404
    assert admin_client.get("/api/catalog").status_code == 404
    # 管理组存在但挂墙（401 = 路由存在、缺凭证）
    assert admin_client.post("/api/auth/login", json={"username": "x", "password": "y"}).status_code == 401
    assert admin_client.get("/api/ops/board").status_code == 401
    assert admin_client.get("/api/settings").status_code == 401
    assert admin_client.get("/healthz").status_code == 200


def test_all_role_mounts_everything():
    client = TestClient(create_app())  # 缺省 all
    assert client.get("/api/catalog").status_code == 200
    assert client.post("/api/auth/login", json={"username": "x", "password": "y"}).status_code == 401
    assert client.get("/api/ops/board").status_code == 401
    assert client.get("/healthz").status_code == 200


def test_invalid_role_fails_fast(monkeypatch):
    monkeypatch.setenv("SERVICE_ROLE", "bogus")
    with pytest.raises(RuntimeError, match="SERVICE_ROLE"):
        create_app()


# ---------- 后台任务守卫（design D3）----------

def test_background_tasks_guard(monkeypatch):
    monkeypatch.setenv("SERVICE_ROLE", "public")
    assert role.background_tasks_enabled() is False
    monkeypatch.setenv("SERVICE_ROLE", "admin")
    assert role.background_tasks_enabled() is True
    monkeypatch.delenv("SERVICE_ROLE", raising=False)
    assert role.background_tasks_enabled() is True  # 缺省 all


# ---------- 登录限流（design D4，spec: add-admin-portal-isolation）----------

@pytest.fixture()
def _reset_login_state():
    """限流状态是 auth 模块级全局，用例间必须复位。"""
    from app.api import auth as auth_mod

    auth_mod._login_failures.clear()
    auth_mod._lockout_until = 0.0
    yield
    auth_mod._login_failures.clear()
    auth_mod._lockout_until = 0.0


def _fail_login(client, n: int) -> None:
    for _ in range(n):
        client.post("/api/auth/login", json={"username": "admin", "password": "wrong"})


def test_login_lockout_after_threshold(monkeypatch, _reset_login_state):
    monkeypatch.setattr("app.api.auth._LOGIN_MAX_FAILURES", 3)
    monkeypatch.setattr("app.api.auth._LOCKOUT_SECONDS", 900)
    client = TestClient(create_app())
    _fail_login(client, 3)  # 第 3 次失败即触发锁定（本次仍 401）
    # 锁定窗口内一律 429，且文案不泄露账号信息
    r = client.post("/api/auth/login", json={"username": "admin", "password": "testpass"})
    assert r.status_code == 429
    assert "用户名或密码" not in r.json()["detail"]


def test_login_success_clears_failures(monkeypatch, _reset_login_state):
    monkeypatch.setattr("app.api.auth._LOGIN_MAX_FAILURES", 3)
    client = TestClient(create_app())
    _fail_login(client, 2)
    r = client.post("/api/auth/login", json={"username": "admin", "password": "testpass"})
    assert r.status_code == 200
    # 成功清零计数：再失败 1 次不至于立即触发（阈值 3）
    r = client.post("/api/auth/login", json={"username": "admin", "password": "wrong"})
    assert r.status_code == 401


def test_login_ratelimit_disabled_when_max_zero(monkeypatch, _reset_login_state):
    monkeypatch.setattr("app.api.auth._LOGIN_MAX_FAILURES", 0)
    client = TestClient(create_app())
    _fail_login(client, 20)  # 远超默认阈值也不触发
    assert client.post("/api/auth/login", json={"username": "admin", "password": "testpass"}).status_code == 200
