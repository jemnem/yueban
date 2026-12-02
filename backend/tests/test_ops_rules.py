"""ops-mvp1 规则引擎测试（design D2）：样本门槛 / 同类中位数 / 课题触发 / 兄弟角色定位 / 观察级降级"""
from datetime import datetime, timezone

from app.db import SessionLocal
from app.models import Lesson, OpsRule
from app.ops.metrics import CharStat, LessonStat
from app.ops.rules import current_rules, evaluate_rule

TZ = timezone.utc
W0 = datetime(2026, 1, 1, tzinfo=TZ)
W1 = datetime(2026, 1, 15, tzinfo=TZ)


def _rule(**over) -> OpsRule:
    r = OpsRule(rule_key="completion_rate_lag", rule_version=1, signal="completion_rate",
                params={"lesson_gap_pp": 10, "sibling_gap_pp": 15},
                min_sample=10, insight_type="action", enabled=True, is_current=True)
    for k, v in over.items():
        setattr(r, k, v)
    return r


def _lesson(lid, mode="textbook", published=True, script="approved", chars=None) -> Lesson:
    """不落库的内存 Lesson（evaluate_rule 只读属性）"""
    return Lesson(id=lid, topic=lid, mode=mode, is_published=published,
                  script_status=script,
                  script_json={"characters": chars} if chars else None)


def _stat(lid, n, f, chars=None) -> LessonStat:
    """手工构造聚合结果：(n, f)=课题样本/完局数，chars={cid: (n, f)}"""
    st = LessonStat(lesson_id=lid, n=n, finished=f)
    for cid, (cn, cf) in (chars or {}).items():
        st.chars[cid] = CharStat(character_id=cid, n=cn, finished=cf)
    return st


def _run(rule, stats, lessons):
    return evaluate_rule(rule, stats, lessons, W0, W1, 14)


# 标准三课题场景：A/B/C 率 70/65/40（中位数 65），C 触发（40 <= 55）
# C 内 charA 率 70%（n=20, f=14），charB 率 38.5%（n=13, f=5）→ 兄弟中位数 54.2，charB 差距 15.8 命中
_CHARS_C = [{"id": "charA", "name": "林则徐"}, {"id": "charB", "name": "义律"}]


def _standard_scene():
    lessons = {
        "LA": _lesson("LA", chars=[{"id": "c1", "name": "甲"}]),
        "LB": _lesson("LB", chars=[{"id": "c1", "name": "甲"}]),
        "LC": _lesson("LC", chars=_CHARS_C),
    }
    stats = {
        "LA": _stat("LA", 20, 14),
        "LB": _stat("LB", 20, 13),
        "LC": _stat("LC", 20, 8, chars={"charA": (20, 14), "charB": (13, 5)}),
    }
    return stats, lessons


def test_action_card_triggered_with_sibling_gap():
    specs = _run(_rule(), *_standard_scene())
    assert len(specs) == 1
    sp = specs[0]
    assert sp["lesson_id"] == "LC" and sp["character_id"] == "charB"
    assert sp["insight_type"] == "action"
    ev = sp["evidence"]
    assert ev["lesson_rate"] == 40.0 and ev["median"] == 65.0 and ev["lesson_n"] == 20
    assert ev["char_rate"] == round(5 / 13 * 100, 1) and ev["char_n"] == 13 and ev["char_finished"] == 5
    assert ev["first_attempt"] is True
    assert ev["window"]["days"] == 14 and ev["window"]["end"] == W1.isoformat()
    assert {s["id"] for s in ev["siblings"]} == {"charA", "charB"}
    assert ev["siblings"][0]["name"]  # 名字来自 script_json characters


def test_no_trigger_when_lesson_rate_healthy():
    stats, lessons = _standard_scene()
    stats["LC"] = _stat("LC", 20, 15, chars={"charA": (20, 14), "charB": (13, 5)})  # 75 > 55
    assert _run(_rule(), stats, lessons) == []


def test_observation_when_no_significant_sibling_gap():
    stats, lessons = _standard_scene()
    # 两角色率接近（54.2 中位数附近），无 ≥15pp 差距 → 课题触发但降级观察卡
    stats["LC"] = _stat("LC", 20, 8, chars={"charA": (15, 8), "charB": (14, 7)})
    specs = _run(_rule(), stats, lessons)
    assert len(specs) == 1
    sp = specs[0]
    assert sp["insight_type"] == "observation" and sp["character_id"] == ""
    assert sp["evidence"]["lesson_rate"] == 40.0 and sp["evidence"]["median"] == 65.0
    assert sp["evidence"]["window"]["days"] == 14


def test_min_sample_hard_gate():
    stats, lessons = _standard_scene()
    # 课题样本 9 < 10：不进同类池（LA/LB/LC 全部 9 局 → 池空）
    stats = {k: _stat(k, 9, 4) for k in ("LA", "LB", "LC")}
    assert _run(_rule(), stats, lessons) == []
    # 角色样本不达标：charB n=9 → 不进兄弟池，只剩 charA（median=自身率，无差距）→ 观察卡
    stats, lessons = _standard_scene()
    stats["LC"] = _stat("LC", 20, 8, chars={"charA": (20, 14), "charB": (9, 3)})
    specs = _run(_rule(), stats, lessons)
    assert len(specs) == 1 and specs[0]["insight_type"] == "observation"


def test_fewer_than_three_pool_lessons_no_median():
    stats, lessons = _standard_scene()
    del stats["LB"], lessons["LB"]  # 同类只剩 2 个
    assert _run(_rule(), stats, lessons) == []


def test_pool_requires_published_and_approved():
    stats, lessons = _standard_scene()
    lessons["LB"] = _lesson("LB", published=False, chars=[{"id": "c1", "name": "甲"}])
    lessons["LC"] = _lesson("LC", script="pending_review", chars=_CHARS_C)
    assert _run(_rule(), stats, lessons) == []  # 池只剩 LA，不足 3


def test_mode_grouping_separates_pools():
    stats, lessons = _standard_scene()
    lessons["LB"] = _lesson("LB", mode="open", chars=[{"id": "c1", "name": "甲"}])
    # textbook 池只剩 LA/LC 两个 → 都不比中位数
    assert _run(_rule(), stats, lessons) == []


def test_top_two_chars_by_gap_desc():
    stats, lessons = _standard_scene()
    # 四角色率 10/30/60/70（各 n=10）→ 中位数 45 → 差距 35/15/-15/-25，
    # 两个命中（≥15 含边界），按差距降序取前 2
    chars = {"charA": (10, 1), "charB": (10, 3), "charC": (10, 6), "charD": (10, 7)}
    stats["LC"] = _stat("LC", 20, 8, chars=chars)
    lessons["LC"] = _lesson("LC", chars=[{"id": c, "name": c} for c in chars])
    specs = _run(_rule(), stats, lessons)
    assert [sp["character_id"] for sp in specs] == ["charA", "charB"]
    assert [sp["evidence"]["gap_pp"] for sp in specs] == [35.0, 15.0]


def test_disabled_rule_not_returned():
    with SessionLocal() as s:
        s.add(_rule(enabled=False))
        s.add(_rule(rule_key="other", rule_version=1, enabled=True, is_current=False))
        s.add(_rule(rule_key="ok", rule_version=2))
        s.commit()
        keys = [r.rule_key for r in current_rules(s)]
    assert keys == ["ok"]
