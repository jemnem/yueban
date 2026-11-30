"""统计上报与看板的 CloudBase PG REST 实现（P2-B5a）。

上报为单行写 + 完局凭据（verify_nonce_once 已是 RPC）；dashboard 聚合逻辑
（率值/趋势/弃坑分布）为纯 Python，REST 拉行后共用 api/stats._aggregate。
"""
from . import client
from .lessons import LESSONS, TASKS

SESSIONS = "play_sessions"


def lesson_exists(lesson_id: str) -> bool:
    return bool(client.select(LESSONS, filters={"id": f"eq.{lesson_id}"},
                              columns="id", limit=1))


def latest_verified_session(lesson_id: str, session_type: str, user_id: str) -> dict | None:
    """轻量分享事件归属：该用户同包同类型已 verified 的最近一局（防伪造）。"""
    rows = client.select(SESSIONS,
                         filters={"lesson_id": f"eq.{lesson_id}",
                                  "session_type": f"eq.{session_type}",
                                  "user_id": f"eq.{user_id}",
                                  "abandon_node": "eq.",
                                  "verified": "eq.true"},
                         order="created_at.desc", limit=1)
    return rows[0] if rows else None


def mark_shared(session_id: str) -> None:
    client.update(SESSIONS, filters={"id": f"eq.{session_id}"},
                  payload={"share_clicked": True})


def insert_session(row: dict) -> None:
    client.insert(SESSIONS, [row])


def dashboard_rows(lesson_id: str, session_type: str, channel: str,
                   cutoff: str | None, cutoff_end: str | None) -> list[dict]:
    """看板原始行（created_at 倒序）。聚合（率值/趋势/弃坑分布）共用纯 Python 函数。"""
    filters: dict[str, str] = {}
    if lesson_id:
        filters["lesson_id"] = f"eq.{lesson_id}"
    if session_type:
        filters["session_type"] = f"eq.{session_type}"
    if channel:
        filters["channel"] = f"eq.{channel}"
    if cutoff:
        filters["created_at"] = f"gte.{cutoff}"
    if cutoff_end:
        filters["created_at"] = f"lt.{cutoff_end}"  # 同键覆盖 → 组合区间用 and
        if cutoff:
            filters["and"] = (f"(created_at.gte.{cutoff},created_at.lt.{cutoff_end})")
            del filters["created_at"]
    return client.select(SESSIONS, filters=filters or None, order="created_at.desc")


def lesson_topics(lesson_ids: set[str]) -> dict[str, str]:
    if not lesson_ids:
        return {}
    rows = client.select(LESSONS, filters={"id": f"in.({','.join(sorted(lesson_ids))})"},
                         columns="id,topic")
    return {r["id"]: r.get("topic") or "" for r in rows}
