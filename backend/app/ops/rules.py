"""规则引擎（ops-mvp1，design D2）：读 current 规则 → 同类中位数 → 课题级触发 → 兄弟角色定位 / 观察级降级。

同类 = 同 mode、is_published、script_status='approved' 且窗口内课题样本 ≥ min_sample；
同类课题数 < 3 时不做中位数比较（中位数无意义，直接不出卡）。
命中角色：同课题内样本达标的兄弟角色完局率中位数 - 该角色率 ≥ sibling_gap_pp；
多个命中按差距降序取前 2。课题偏低但无显著落后角色 → observation 观察卡。
"""
import statistics

from sqlalchemy.orm import Session

from ..models import Lesson, OpsRule
from .metrics import CharStat, LessonStat


def current_rules(s: Session) -> list[OpsRule]:
    """enabled 且 current 的规则版本（规则即数据，判定可回放）"""
    return (s.query(OpsRule)
            .filter(OpsRule.enabled.is_(True), OpsRule.is_current.is_(True))
            .all())


def _char_names(lesson: Lesson | None) -> dict[str, str]:
    chars = ((lesson.script_json or {}).get("characters") or []) if lesson else []
    return {c.get("id", ""): c.get("name", "") for c in chars if isinstance(c, dict)}


def evaluate_rule(rule: OpsRule, stats: dict[str, LessonStat], lessons: dict[str, Lesson],
                  window_start, window_end, window_days: int) -> list[dict]:
    """对一轮聚合结果做规则判定，返回洞察规格（未去重、未调 LLM）：
    {lesson_id, character_id, insight_type, evidence}"""
    params = rule.params or {}
    lesson_gap = float(params.get("lesson_gap_pp", 10))
    sibling_gap = float(params.get("sibling_gap_pp", 15))
    min_sample = int(rule.min_sample)

    # 同类池：已上架 + 剧本 approved + 样本达标，按 mode 分组
    pool: dict[str, list[LessonStat]] = {}
    for st in stats.values():
        lesson = lessons.get(st.lesson_id)
        if lesson is None or not lesson.is_published or lesson.script_status != "approved":
            continue
        if st.n < min_sample:  # 样本硬门槛
            continue
        pool.setdefault(lesson.mode or "textbook", []).append(st)

    specs: list[dict] = []
    for group in pool.values():
        if len(group) < 3:  # 同类不足 3 个不比中位数
            continue
        median = round(statistics.median(g.rate for g in group), 1)
        for st in group:
            if st.rate > median - lesson_gap:  # 课题级触发：偏低才往下看
                continue
            names = _char_names(lessons.get(st.lesson_id))
            sibs: list[CharStat] = sorted(
                (c for c in st.chars.values() if c.n >= min_sample),
                key=lambda c: c.character_id)
            window = {"start": window_start.isoformat(), "end": window_end.isoformat(),
                      "days": window_days}
            sibling_list = [{"id": c.character_id, "name": names.get(c.character_id, c.character_id),
                             "rate": c.rate, "n": c.n} for c in sibs]
            base = {"rule_key": rule.rule_key, "rule_version": rule.rule_version}
            hits: list[tuple[CharStat, float]] = []
            if sibs:
                sib_median = statistics.median(c.rate for c in sibs)
                for c in sibs:
                    gap = round(sib_median - c.rate, 1)
                    if gap >= sibling_gap:  # 角色级定位
                        hits.append((c, gap))
            hits.sort(key=lambda t: -t[1])  # 差距降序
            if hits:
                for c, gap in hits[:2]:  # 每课题最多 2 个行动卡
                    specs.append({
                        **base,
                        "lesson_id": st.lesson_id,
                        "character_id": c.character_id,
                        "insight_type": "action",
                        "evidence": {
                            "lesson_rate": st.rate, "median": median, "lesson_n": st.n,
                            "char_rate": c.rate, "char_n": c.n, "char_finished": c.finished,
                            "siblings": sibling_list, "gap_pp": gap,
                            "window": window, "first_attempt": True,
                            "verified_finished": c.verified_finished,
                        },
                    })
            else:  # 课题偏低但无显著落后角色 → 观察卡（不调 LLM）
                specs.append({
                    **base,
                    "lesson_id": st.lesson_id,
                    "character_id": "",
                    "insight_type": "observation",
                    "evidence": {
                        "lesson_rate": st.rate, "median": median, "lesson_n": st.n,
                        "siblings": sibling_list,
                        "window": window, "first_attempt": True,
                        "verified_finished": st.verified_finished,
                    },
                })
    return specs
