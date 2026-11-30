"""管理端登录墙：用户名+密码登录 → 会话 token；lessons 等全部管理路由需有效会话。"""
import pytest
from fastapi.testclient import TestClient

from app.api.deps import require_admin
from app.db import SessionLocal
from app.main import app
from app.models import AdminSession, utcnow

client = TestClient(app)  # 不进上下文：跳过 startup 清理


@pytest.fixture(autouse=True)
def real_auth():
    # conftest 全局放行了 require_admin；本文件恢复真实校验，测完放回
    app.dependency_overrides.pop(require_admin, None)
    yield
    app.dependency_overrides[require_admin] = lambda: None


def _login(username="admin", password="testpass"):
    return client.post("/api/auth/login", json={"username": username, "password": password})


def test_login_success_and_token_works():
    r = _login()
    assert r.status_code == 200
    token = r.json()["token"]
    assert client.get("/api/lessons", headers={"Authorization": f"Bearer {token}"}).status_code == 200


def test_login_wrong_password_401():
    assert _login(password="bad").status_code == 401


def test_login_wrong_username_401():
    assert _login(username="nobody").status_code == 401


def test_no_token_401():
    assert client.get("/api/lessons").status_code == 401


def test_write_route_also_gated():
    # 非 GET（POST 建 lesson）同样被墙
    r = client.post("/api/lessons", json={"topic": "辛亥革命"})
    assert r.status_code == 401


def test_forged_token_401():
    r = client.get("/api/lessons", headers={"Authorization": "Bearer " + "f" * 64})
    assert r.status_code == 401


def test_expired_token_401():
    token = _login().json()["token"]
    with SessionLocal() as s:
        row = s.get(AdminSession, token)
        row.expires_at = utcnow().replace(year=utcnow().year - 1)
        s.commit()
    r = client.get("/api/lessons", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401


def test_logout_revokes_token():
    token = _login().json()["token"]
    h = {"Authorization": f"Bearer {token}"}
    assert client.post("/api/auth/logout", headers=h).status_code == 200
    assert client.get("/api/lessons", headers=h).status_code == 401
