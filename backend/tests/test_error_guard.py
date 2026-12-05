"""未处理异常守卫（spec: main.py UnhandledGuardMiddleware，2026-12-05 故障回归）：
云端 bind_identity RPC 缺失曾致 email_login 裸 500（无 CORS 头）→ 浏览器 Failed to fetch。
守卫在 CORS 内层兜底：任何未处理异常返回 JSON 500 且响应带 access-control-allow-origin。
monkeypatch 让公开端点内部抛异常，走真实 CORS 中间件栈验证响应头。"""
import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def broken_catalog(monkeypatch):
    """让公开端点内部抛未处理异常（模拟云端 RPC 缺失型故障）：
    catalog 云端分支第一行调 storage_cb.lessons.published_cards——monkeypatch 它"""
    def _boom():
        raise RuntimeError("simulated cloud rpc missing")
    monkeypatch.setattr("app.api.catalog.settings.db_driver", "cloudbase")
    monkeypatch.setattr("app.storage_cb.lessons.published_cards", _boom)
    yield


def test_unhandled_exception_returns_500_with_cors_headers(broken_catalog):
    r = client.get("/api/catalog", headers={"Origin": "http://localhost:5174"})
    assert r.status_code == 500
    assert r.json()["detail"] == "服务开小差了，请稍后重试"
    assert r.headers.get("access-control-allow-origin") == "http://localhost:5174"
