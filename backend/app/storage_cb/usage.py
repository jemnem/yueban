"""llm_usage 表的 CloudBase PG REST 实现（tools/llm_client._record 的 cloudbase 驱动后端）。

每次 LLM 调用结束记一行用量；id 由 DB serial 默认生成，与 SQLA 轨一致。
"""
from datetime import datetime, timezone

from . import client

TABLE = "llm_usage"


def record(agent: str, lesson_id: str, usage: dict) -> None:
    """记一条 LLM 用量（usage 缺字段按 0 落库，与 SQLA 版语义一致）。"""
    client.insert(TABLE, [{
        "lesson_id": lesson_id or "",
        "agent": agent,
        "prompt_tokens": usage.get("prompt_tokens", 0),
        "completion_tokens": usage.get("completion_tokens", 0),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }])
