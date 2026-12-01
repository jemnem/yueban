"""LLM 工具：OpenAI 兼容协议、JSON 模式、temperature 0.2、用量记录
配置走 config_store（DB 覆盖优先，回落 .env）→ 管理端改完即生效

重试语义（chat）：仅对可重试错误（429/5xx/网络/超时）重试并指数退避；
401/400 等 4xx 属配置或参数错误，重试无意义，直接抛。
用量落库（_record）不参与重试：成功拿到回复后落库失败绝不能触发再次调用
（否则重复生成、重复计费）。
"""
import json
import time
from datetime import datetime, timezone

import httpx

from ..config import settings
from ..config_store import get_config
from ..db import SessionLocal
from ..models import LlmUsage

_RETRYABLE_STATUS = {429, 500, 502, 503, 504}

def _record(agent: str, lesson_id: str, usage: dict) -> None:
    """LLM 用量落库（按 db_driver 分发；cloudbase 轨走 REST，漏分发会导致每次 LLM 调用必败）"""
    if settings.db_driver == "cloudbase":
        from ..storage_cb import usage as cb_usage

        cb_usage.record(agent, lesson_id, usage)
        return
    with SessionLocal() as s:
        s.add(
            LlmUsage(
                lesson_id=lesson_id or "",
                agent=agent,
                prompt_tokens=usage.get("prompt_tokens", 0),
                completion_tokens=usage.get("completion_tokens", 0),
                created_at=datetime.now(timezone.utc),
            )
        )
        s.commit()


def _model_for(agent: str) -> str:
    models_json = get_config("llm_models_json")
    models = json.loads(models_json) if models_json.strip() else {}
    return models.get(agent) or get_config("llm_model")


class _RetryableError(Exception):
    """可重试的 LLM 调用失败（限流/服务端故障/网络），由 chat 统一退避重试。"""


def _post_chat(agent: str, prompt: str, system: str) -> tuple[str, dict]:
    """单次 LLM HTTP 调用，返回 (回复文本, usage)。
    429/5xx 标记可重试；其余 4xx 直接抛 RuntimeError（配置/参数错误重试无意义）。"""
    try:
        resp = httpx.post(
            f"{get_config('llm_base_url').rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {get_config('llm_api_key')}"},
            json={
                "model": _model_for(agent),
                "temperature": 0.2,
                "response_format": {"type": "json_object"},
                **({"thinking": {"type": get_config("llm_thinking")}} if get_config("llm_thinking") else {}),
                "messages": ([{"role": "system", "content": system}] if system else [])
                + [{"role": "user", "content": prompt}],
            },
            timeout=get_config("llm_timeout"),
        )
    except httpx.HTTPError as e:  # 网络/超时：可重试
        raise _RetryableError(str(e)) from e
    if resp.status_code in _RETRYABLE_STATUS:
        raise _RetryableError(f"HTTP {resp.status_code}: {resp.text[:200]}")
    if resp.status_code >= 400:
        raise RuntimeError(f"LLM HTTP {resp.status_code}: {resp.text[:200]}")
    data = resp.json()
    return data["choices"][0]["message"]["content"], data.get("usage", {})


def chat(agent: str, prompt: str, lesson_id: str = "", system: str = "", retries: int = 2) -> str:
    """返回助手回复文本；失败抛异常（由调用方决定降级）。
    仅可重试错误（_RetryableError）参与重试，指数退避（1s/2s，封顶 8s）。"""
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        try:
            content, usage = _post_chat(agent, prompt, system)
        except _RetryableError as e:
            last_err = e
            if attempt < retries:
                time.sleep(min(2 ** attempt, 8))
            continue
        # 用量落库必须在校验成功之后、且不在重试块内：落库失败不触发再次调用
        _record(agent, lesson_id, usage)
        return content
    raise RuntimeError(f"LLM 调用失败（{agent}）: {last_err}") from last_err


def chat_stream(agent: str, prompt: str, lesson_id: str = "", system: str = "", timeout: int | None = None):
    """流式生成（OpenAI 兼容 SSE），逐段 yield 增量文本；结束后记录用量。失败抛异常。
    重试语义：仅在尚未向调用方 yield 任何增量前失败才重试一次；已产出增量后异常
    直接向上抛（重试会导致内容重复下发，由上层 error 事件兜底）。
    """
    resolved = timeout if timeout is not None else get_config("llm_stream_timeout")
    for attempt in range(2):
        yielded = False
        try:
            for delta in _stream_once(agent, prompt, lesson_id, system, resolved):
                yielded = True
                yield delta
            return
        except Exception:  # noqa: BLE001 连接/HTTP 状态异常且未产出才重试
            if yielded or attempt:
                raise


def _stream_once(agent: str, prompt: str, lesson_id: str, system: str, timeout: int):
    """单次流式尝试；完整走完（成功）才记录用量。"""
    usage: dict = {}
    with httpx.stream(
        "POST",
        f"{get_config('llm_base_url').rstrip('/')}/chat/completions",
        headers={"Authorization": f"Bearer {get_config('llm_api_key')}"},
        json={
            "model": _model_for(agent),
            "temperature": 0.2,
            "stream": True,
            **({"thinking": {"type": get_config("llm_thinking")}} if get_config("llm_thinking") else {}),
            "messages": ([{"role": "system", "content": system}] if system else [])
            + [{"role": "user", "content": prompt}],
        },
        timeout=timeout,
    ) as resp:
        resp.raise_for_status()
        for line in resp.iter_lines():
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            try:
                chunk = json.loads(payload)
            except json.JSONDecodeError:
                continue
            usage = chunk.get("usage") or usage
            delta = ((chunk.get("choices") or [{}])[0].get("delta") or {}).get("content")
            if delta:
                yield delta
    _record(agent, lesson_id, usage)


def chat_json(agent: str, prompt: str, lesson_id: str = "", system: str = "") -> dict:
    """JSON 模式调用，解析失败重试一次（带错误回喂）"""
    try:
        return json.loads(chat(agent, prompt, lesson_id, system))
    except json.JSONDecodeError as e:
        fix = chat(agent, prompt + f"\n\n上次输出不是合法 JSON（{e}），请只输出合法 JSON。", lesson_id, system)
        return json.loads(fix)
