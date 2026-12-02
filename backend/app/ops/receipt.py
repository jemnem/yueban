"""效果回执（ops-mvp1，design D8）：published 到期任务惰性重算，同口径对比基线。

- 口径 = 同 lesson_id × character_id、window_days 取采纳时快照（洞察行）、窗口以当前时间为终点；
- delta_pp >= 5 → done_valid；否则 done_invalid（建议换向重新修订），关联洞察 → archived；
- 无回滚分支：系统无剧本版本回滚能力。
"""
from datetime import timedelta

from sqlalchemy.orm import Session

from ..models import OpsAction, OpsInsight, utcnow
from .metrics import lesson_stats

VALID_DELTA_PP = 5


def settle_due_actions(s: Session) -> int:
    """到期（now >= verify_at）且仍 published 的任务逐个回执；返回结算数。"""
    due = (s.query(OpsAction)
           .filter(OpsAction.status == "published",
                   OpsAction.verify_at.isnot(None),
                   OpsAction.verify_at <= utcnow())
           .all())
    settled = 0
    for a in due:
        insight = s.get(OpsInsight, a.insight_id)
        window_days = insight.window_days if insight is not None else 14
        now = utcnow()
        stats = lesson_stats(s, now - timedelta(days=window_days), now)
        st = stats.get(a.lesson_id)
        cs = st.chars.get(a.character_id) if st is not None else None
        current_rate = cs.rate if cs is not None else 0.0
        n = cs.n if cs is not None else 0
        delta_pp = round(current_rate - (a.baseline_rate or 0.0), 1)
        verdict = "valid" if delta_pp >= VALID_DELTA_PP else "invalid"
        a.receipt = {
            "baseline_rate": a.baseline_rate or 0.0,
            "current_rate": current_rate,
            "delta_pp": delta_pp,
            "n": n,
            "window_days": window_days,
            "verdict": verdict,
            "computed_at": now.isoformat(),
        }
        a.status = f"done_{verdict}"
        a.updated_at = now
        if insight is not None and insight.status == "adopted":
            insight.status = "archived"
            insight.archived_at = now
            insight.updated_at = now
        settled += 1
    if settled:
        s.commit()
    return settled
