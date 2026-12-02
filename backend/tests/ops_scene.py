"""ops-mvp1 API/动作链测试共用场景：三课题同类（LA 70% / LB 65% / LC 40%），LC 内 charB 38.5% 落后。

LC：charA n=20 f=14（70%），charB n=13 f=5（38.5%）→ 兄弟中位数 54.2，charB 差距 15.8 命中。
"""

TEST_RULE_PARAMS = {"lesson_gap_pp": 10, "sibling_gap_pp": 15}


def add_rule(s, **over):
    from app.models import OpsRule
    r = OpsRule(rule_key="completion_rate_lag", rule_version=1, signal="completion_rate",
                params=TEST_RULE_PARAMS, min_sample=10, insight_type="action",
                enabled=True, is_current=True)
    for k, v in over.items():
        setattr(r, k, v)
    s.add(r)
    s.commit()
    return r


def _sessions(s, lid, char_id, n, finished, start_offset_hours=24):
    """首局口径：每个 user 一局（无重玩）；created_at 统一在窗口内"""
    from datetime import timedelta

    from app.models import PlaySession, utcnow
    base = utcnow() - timedelta(hours=start_offset_hours)
    for i in range(n):
        s.add(PlaySession(
            id=f"ps{lid[-6:]}{char_id[-6:]}{i:03d}", lesson_id=lid, session_type="script",
            channel="web", user_id=f"u-{lid[-4:]}-{char_id[-4:]}-{i:03d}",
            character_id=char_id,
            abandon_node="" if i < finished else f"{(i % 3) + 1}",
            dwell_total_ms=5000, created_at=base))


def add_lesson(s, lid, topic, mode="textbook", published=True, script="approved",
               chars=None, script_json=None):
    from app.models import Lesson
    sj = script_json if script_json is not None else (
        {"characters": chars or []} if chars else None)
    s.add(Lesson(id=lid, topic=topic, mode=mode, is_published=published,
                 script_status=script, script_json=sj))
    return lid


def build_standard_scene(s):
    """LA 20/14=70%、LB 20/13=65%、LC 课题率 35.8%（charA 20/14=70%，charB 13/5=38.5%，
    另 20 局旧客户端空角色未完局稀释课题率）→ 同类中位数 65，LC 触发，charB 差距 15.8 命中"""
    add_lesson(s, "LAAA", "虎门销烟", chars=[{"id": "c1", "name": "甲"}])
    add_lesson(s, "LBBB", "洋务运动", chars=[{"id": "c1", "name": "乙"}])
    add_lesson(s, "LCCC", "甲午海战", chars=[{"id": "charA", "name": "邓世昌"},
                                            {"id": "charB", "name": "义律"}])
    _sessions(s, "LAAA", "c1", 20, 14)
    _sessions(s, "LBBB", "c1", 20, 13)
    _sessions(s, "LCCC", "charA", 20, 14)
    _sessions(s, "LCCC", "charB", 13, 5)
    _sessions(s, "LCCC", "", 20, 0)  # 旧客户端缺角色：进课题级，不进角色级
    s.commit()
