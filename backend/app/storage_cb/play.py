"""play_sessions / entitlements / inquiry_cards 门户读取的 CloudBase PG 实现（P2-B3）。

对应 SQLAlchemy 路径：api/play.py。分析流（analyze/stream）落库走 inquiry_runner
（B5 迁移），当前 cloudbase 驱动下由端点守卫 503。
"""
from . import client

PLAY = "play_sessions"
ENTITLEMENTS = "entitlements"
CARDS = "inquiry_cards"
LESSONS = "lessons"


def select_lesson(lesson_id: str) -> dict | None:
    """整行读取（play_data 投影用）。"""
    from . import lessons as cb_lessons
    return cb_lessons.get(lesson_id)


def user_finished(lesson_id: str, user_key: str) -> bool:
    """完局判定：verified 完局行存在（verified 由 stats 落库时定谳，D4 防伪造）。"""
    if not user_key:
        return False
    rows = client.select(PLAY, filters={
        "lesson_id": f"eq.{lesson_id}", "session_type": "eq.script",
        "user_id": f"eq.{user_key}", "abandon_node": "eq.",
        "verified": "eq.true",
    }, columns="id", limit=1)
    return bool(rows)


def has_entitlement(lesson_id: str, user_key: str) -> bool:
    rows = client.select(ENTITLEMENTS,
                         filters={"lesson_id": f"eq.{lesson_id}",
                                  "user_key": f"eq.{user_key}"},
                         columns="id", limit=1)
    return bool(rows)


def published_lesson_ids() -> list[str]:
    """上架且 ≥1 产物 approved 的课件 id（目录/进度共用判定）。"""
    or_filter = ("(status.eq.approved,sandbox_status.eq.approved,"
                 "script_status.eq.approved,inquiry_status.eq.approved)")
    rows = client.select(LESSONS, filters={"is_published": "eq.true", "or": or_filter},
                         columns="id")
    return [r["id"] for r in rows]


def finished_lessons(user_key: str, lesson_ids: list[str]) -> dict[str, bool]:
    """指定课件集合内的完局集合（play_progress：一次 in 查询）。"""
    if not lesson_ids:
        return {}
    in_list = ",".join(f'"{x}"' for x in lesson_ids)
    rows = client.select(PLAY, filters={
        "user_id": f"eq.{user_key}", "session_type": "eq.script",
        "abandon_node": "eq.", "verified": "eq.true",
        "lesson_id": f"in.({in_list})",
    }, columns="lesson_id")
    return {r["lesson_id"]: True for r in rows}


def user_recent(user_key: str, limit: int = 50) -> list[dict]:
    """用户最近游玩行（me/summary 用，时间倒序）。"""
    if not user_key:
        return []
    return client.select(PLAY, filters={"user_id": f"eq.{user_key}"},
                         columns="lesson_id,session_type,abandon_node,verified,decision_seq,created_at,character_id",
                         order="created_at.desc", limit=limit)


def approved_ai_count(lesson_id: str) -> int:
    from . import lessons as cb_lessons
    return cb_lessons.approved_ai_counts([lesson_id]).get(lesson_id, 0)


def approved_analyses(lesson_id: str) -> list[dict]:
    """已审核 AI 深度观点（时间倒序）。"""
    return client.select(CARDS, filters={
        "lesson_id": f"eq.{lesson_id}", "origin": "eq.ai", "status": "eq.approved",
    }, order="created_at.desc")


def get_card(card_id: str) -> dict | None:
    rows = client.select(CARDS, filters={"id": f"eq.{card_id}"}, limit=1)
    return rows[0] if rows else None
