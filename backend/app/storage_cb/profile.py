"""user_profiles 的 CloudBase PG REST 实现（spec: add-account-profile-progress D4）。

对应 SQLAlchemy 路径：api/me.py profile 端点。update-then-insert 近似 upsert
（REST 无 ON CONFLICT；并发首写冲突时 insert 报错可重试，单用户场景概率极低）。
"""
from datetime import datetime

from . import client

PROFILES = "user_profiles"


def get_nickname(user_key: str) -> str | None:
    rows = client.select(PROFILES, filters={"user_key": f"eq.{user_key}"},
                         columns="nickname", limit=1)
    if rows and (rows[0].get("nickname") or "").strip():
        return rows[0]["nickname"]
    return None


def upsert(user_key: str, nickname: str, updated_at: datetime) -> None:
    """先 update 命中则完成；未命中（首写）再插入。"""
    updated = client.update(PROFILES, filters={"user_key": f"eq.{user_key}"},
                            payload={"nickname": nickname, "updated_at": updated_at.isoformat()})
    if updated:
        return
    client.insert(PROFILES, [{
        "user_key": user_key,
        "nickname": nickname,
        "updated_at": updated_at.isoformat(),
    }])


def record_last_lesson(user_key: str, lesson_id: str, now: datetime) -> None:
    """「上次玩的课件」（spec: portal-progress-stats D1）：门户数据接口成功返回时调用，
    覆盖写最近一次。update-then-insert 近似 upsert（同 upsert 注释）。"""
    payload = {"last_lesson_id": lesson_id, "last_played_at": now.isoformat(),
               "updated_at": now.isoformat()}
    updated = client.update(PROFILES, filters={"user_key": f"eq.{user_key}"}, payload=payload)
    if updated:
        return
    client.insert(PROFILES, [{"user_key": user_key, "nickname": "", **payload}])


def get_last_lesson(user_key: str) -> tuple[str, str | None]:
    """返回 (last_lesson_id, last_played_at ISO 串)；无档案行返回 ("", None)。"""
    rows = client.select(PROFILES, filters={"user_key": f"eq.{user_key}"},
                         columns="last_lesson_id,last_played_at", limit=1)
    if not rows:
        return "", None
    return rows[0].get("last_lesson_id") or "", rows[0].get("last_played_at")
