"""chat_stream 重试语义 + LLM 超时可配置。

重试约束：只在尚未向调用方 yield 任何增量前失败才重试一次；
已产出增量后异常直接抛出（防内容重复下发）。
"""
import httpx
import pytest

from app.config import settings
from app.tools import llm_client

SSE_OK = [
    'data: {"choices":[{"delta":{"content":"A"}}]}',
    'data: {"choices":[{"delta":{"content":"B"}}], "usage": {"prompt_tokens": 10, "completion_tokens": 20}}',
    "data: [DONE]",
]


class _FakeResp:
    def raise_for_status(self):
        pass

    def iter_lines(self):
        return iter(self._lines)


class _FakeStreamCtx:
    """假 httpx.stream context manager：返回可迭代的 SSE 行"""

    def __init__(self, lines):
        self._lines = lines

    def __enter__(self):
        resp = _FakeResp()
        resp._lines = self._lines
        return resp

    def __exit__(self, *args):
        return False


def _patch_stream(monkeypatch, calls, behavior):
    """behavior: callable(i) -> lines 列表 或 直接 raise"""
    def fake_stream(method, url, **kwargs):
        calls.append(kwargs)
        result = behavior(len(calls))
        if isinstance(result, Exception):
            raise result
        return _FakeStreamCtx(result)

    monkeypatch.setattr(llm_client.httpx, "stream", fake_stream)


def test_retry_before_first_delta(monkeypatch):
    """用例 A：连接阶段失败（未 yield）→ 重试一次，内容正常下发"""
    calls = []
    _patch_stream(monkeypatch, calls, lambda i: httpx.ConnectError("boom") if i == 1 else SSE_OK)
    out = list(llm_client.chat_stream("deep_analysis", "p", "l1"))
    assert out == ["A", "B"]
    assert len(calls) == 2


def test_no_retry_after_yield(monkeypatch):
    """用例 B：已 yield 一个 delta 后断流 → 异常上抛，不重试（防内容重复）"""
    calls = []

    def mid_stream_fail(i):
        def lines():
            yield 'data: {"choices":[{"delta":{"content":"A"}}]}'
            raise httpx.ReadError("mid-stream")

        return lines()

    _patch_stream(monkeypatch, calls, mid_stream_fail)
    gen = llm_client.chat_stream("deep_analysis", "p", "l1")
    assert next(gen) == "A"
    with pytest.raises(httpx.ReadError):
        list(gen)
    assert len(calls) == 1


def test_record_only_on_success(monkeypatch):
    """用例 C：成功路径记录用量（agent / lesson_id / usage）"""
    calls = []
    records = []
    _patch_stream(monkeypatch, calls, lambda i: SSE_OK)
    monkeypatch.setattr(llm_client, "_record", lambda agent, lesson_id, usage: records.append((agent, lesson_id, usage)))
    list(llm_client.chat_stream("deep_analysis", "p", "l1", system="s"))
    assert records == [("deep_analysis", "l1", {"prompt_tokens": 10, "completion_tokens": 20})]


def test_timeouts_from_settings(monkeypatch):
    """用例 D：chat 用 llm_timeout；chat_stream 默认用 llm_stream_timeout，显式传参优先"""
    monkeypatch.setattr(settings, "llm_timeout", 99)
    monkeypatch.setattr(settings, "llm_stream_timeout", 77)

    post_kwargs = []
    fake_resp = type("R", (), {"status_code": 200, "raise_for_status": lambda self: None, "json": lambda self: {
        "choices": [{"message": {"content": "ok"}}], "usage": {}}})()

    def fake_post(url, **kwargs):
        post_kwargs.append(kwargs)
        return fake_resp

    monkeypatch.setattr(llm_client.httpx, "post", fake_post)
    assert llm_client.chat("agent", "p") == "ok"
    assert post_kwargs[0]["timeout"] == 99

    stream_calls = []
    _patch_stream(monkeypatch, stream_calls, lambda i: SSE_OK)
    monkeypatch.setattr(llm_client, "_record", lambda *a: None)
    list(llm_client.chat_stream("deep_analysis", "p", "l1"))
    assert stream_calls[0]["timeout"] == 77

    list(llm_client.chat_stream("deep_analysis", "p", "l1", timeout=55))
    assert stream_calls[1]["timeout"] == 55
