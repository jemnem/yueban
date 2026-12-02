"""角色完局率聚合（ops-mvp1，design D1）。

口径（与既有 stats 完局口径一致，避免「同口径数字对不上」）：
- 只看 session_type='script'、channel != 'admin'、user_id 非空、created_at ∈ [start, end)
- 首次尝试：按 (lesson_id, user_id, character_id) 取最早一局，重玩局整体剔除
- 完局 = abandon_node == ''；verified 只作证据展示，不作硬过滤
- 角色级只统计 character_id 非空的行（旧客户端缺省空串被角色级排除，课题级不受影响）
- 率值为百分数（42.0 = 42%），与 ops_actions.baseline_rate / 回执 delta_pp 同制
"""
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import PlaySession


@dataclass
class CharStat:
    character_id: str
    n: int = 0
    finished: int = 0
    verified_finished: int = 0

    @property
    def rate(self) -> float:
        return round(self.finished / self.n * 100, 1) if self.n else 0.0


@dataclass
class LessonStat:
    lesson_id: str
    n: int = 0
    finished: int = 0
    verified_finished: int = 0
    chars: dict[str, CharStat] = field(default_factory=dict)

    @property
    def rate(self) -> float:
        return round(self.finished / self.n * 100, 1) if self.n else 0.0


def aggregate(rows: list[dict], window_start: datetime, window_end: datetime) -> dict[str, LessonStat]:
    """纯函数聚合（测试直接喂行）：窗口过滤 + 首次尝试 + 完局计数。"""
    first: dict[tuple[str, str, str], dict] = {}
    for r in rows:
        ca = r["created_at"]
        if not (window_start <= ca < window_end):  # 窗口 [start, end)
            continue
        if r.get("session_type") != "script" or r.get("channel") == "admin":
            continue
        user_id = r.get("user_id") or ""
        if not user_id:  # 匿名局不进口径
            continue
        key = (r["lesson_id"], user_id, r.get("character_id") or "")
        prev = first.get(key)
        if prev is None or ca < prev["created_at"]:  # 首次尝试：取最早一局
            first[key] = r

    out: dict[str, LessonStat] = {}
    for (lid, _u, cid), r in first.items():
        st = out.setdefault(lid, LessonStat(lesson_id=lid))
        fin = (r.get("abandon_node") or "") == ""
        ver = fin and bool(r.get("verified"))
        st.n += 1
        if fin:
            st.finished += 1
        if ver:
            st.verified_finished += 1
        if cid:  # 旧客户端空角色行只进课题级
            cs = st.chars.setdefault(cid, CharStat(character_id=cid))
            cs.n += 1
            if fin:
                cs.finished += 1
            if ver:
                cs.verified_finished += 1
    return out


def lesson_stats(s: Session, window_start: datetime, window_end: datetime) -> dict[str, LessonStat]:
    """窗口内剧本杀会话聚合（SQL 下推过滤，聚合在 Python 完成去重）。"""
    rs = s.execute(
        select(PlaySession.lesson_id, PlaySession.session_type, PlaySession.channel,
               PlaySession.user_id, PlaySession.character_id,
               PlaySession.abandon_node, PlaySession.verified, PlaySession.created_at)
        .where(PlaySession.session_type == "script",
               PlaySession.channel != "admin",
               PlaySession.user_id != "",
               PlaySession.created_at >= window_start,
               PlaySession.created_at < window_end)
    ).all()
    rows = [dict(r._mapping) for r in rs]
    return aggregate(rows, window_start, window_end)
