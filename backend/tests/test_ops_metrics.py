"""ops-mvp1 指标聚合测试（design D1 口径）：重玩排除 / admin 排除 / 空 user 排除 / 窗口边界 / 首次尝试"""
from datetime import datetime, timedelta, timezone

from app.db import SessionLocal
from app.models import Lesson, PlaySession, uid
from app.ops.metrics import CharStat, LessonStat, aggregate, lesson_stats

TZ = timezone.utc


def _row(**over) -> dict:
    r = dict(
        lesson_id="l1", session_type="script", channel="web", user_id="u1",
        character_id="charA", abandon_node="", verified=False,
        created_at=datetime(2026, 1, 10, 12, 0, tzinfo=TZ),
    )
    r.update(over)
    return r


W0 = datetime(2026, 1, 8, 0, 0, tzinfo=TZ)
W1 = datetime(2026, 1, 15, 0, 0, tzinfo=TZ)


def test_replay_excluded_first_attempt_wins():
    # 同 (lesson,user,char) 三局：只取最早一局（弃坑），后两局完局不救回完局率
    rows = [
        _row(abandon_node="2", created_at=datetime(2026, 1, 10, 12, 0, tzinfo=TZ)),
        _row(created_at=datetime(2026, 1, 11, 12, 0, tzinfo=TZ), verified=True),
        _row(created_at=datetime(2026, 1, 12, 12, 0, tzinfo=TZ)),
    ]
    st = aggregate(rows, W0, W1)["l1"]
    assert st.n == 1 and st.finished == 0 and st.rate == 0.0
    assert st.chars["charA"].n == 1 and st.chars["charA"].finished == 0


def test_admin_channel_and_empty_user_excluded():
    rows = [
        _row(channel="admin"),
        _row(user_id=""),
        _row(user_id=None),
        _row(channel="web", user_id="u2"),
    ]
    st = aggregate(rows, W0, W1)["l1"]
    assert st.n == 1
    assert st.chars["charA"].n == 1


def test_empty_character_only_counts_lesson_level():
    # 旧客户端缺角色：进课题级、不进角色级
    rows = [_row(character_id=""), _row(user_id="u2", character_id="", abandon_node="1")]
    st = aggregate(rows, W0, W1)["l1"]
    assert st.n == 2 and st.finished == 1 and st.rate == 50.0
    assert st.chars == {}


def test_window_boundary_start_inclusive_end_exclusive():
    rows = [
        _row(user_id="u1", created_at=W0),                        # 恰在窗口起点：计入
        _row(user_id="u2", created_at=W1 - timedelta(seconds=1)),  # 终点前 1 秒：计入
        _row(user_id="u3", created_at=W1),                         # 恰在终点：不计
        _row(user_id="u4", created_at=W0 - timedelta(seconds=1)),  # 起点前：不计
    ]
    st = aggregate(rows, W0, W1)["l1"]
    assert st.n == 2


def test_verified_counted_as_evidence_only():
    rows = [
        _row(user_id="u1", verified=True),                    # 完局且 verified
        _row(user_id="u2"),                                   # 完局未 verified
        _row(user_id="u3", abandon_node="3", verified=True),  # 弃坑行 verified 不可能但防御性排除
    ]
    st = aggregate(rows, W0, W1)["l1"]
    assert st.finished == 2 and st.verified_finished == 1
    assert st.rate == round(2 / 3 * 100, 1)


def test_same_user_two_characters_both_first_attempts():
    # 首次尝试按 (lesson,user,char) 分组：同一用户玩两个角色各计一局
    rows = [
        _row(user_id="u1", character_id="charA", abandon_node="1"),
        _row(user_id="u1", character_id="charB"),
        _row(user_id="u1", character_id="charA", created_at=datetime(2026, 1, 13, tzinfo=TZ)),  # charA 重玩
    ]
    st = aggregate(rows, W0, W1)["l1"]
    assert st.n == 2 and st.finished == 1
    assert st.chars["charA"].n == 1 and st.chars["charA"].finished == 0
    assert st.chars["charB"].n == 1 and st.chars["charB"].finished == 1


def test_non_script_session_excluded():
    rows = [_row(session_type="sandbox"), _row(session_type="guide"), _row(user_id="u9")]
    assert aggregate(rows, W0, W1)["l1"].n == 1


def test_lesson_stats_sqla_track():
    """SQLA 轨集成：lesson_stats 过滤条件与聚合口径一致"""
    lid = uid()
    with SessionLocal() as s:
        s.add(Lesson(id=lid, topic="聚合集成"))
        for i, (u, c, ab, channel) in enumerate([
            ("u1", "charA", "2", "web"),
            ("u1", "charA", "", "web"),    # u1 重玩完局：只算弃坑首局，完局不救回
            ("u2", "charB", "", "web"),
            ("admin", "charA", "", "admin"),  # admin 渠道排除
            ("u3", "", "", "web"),            # 旧客户端缺角色：仅课题级
        ]):
            s.add(PlaySession(
                id=uid(), lesson_id=lid, session_type="script", channel=channel, user_id=u,
                character_id=c, abandon_node=ab, dwell_total_ms=1000,
                created_at=datetime(2026, 1, 10, tzinfo=TZ) + timedelta(hours=i)))
        s.commit()
        stats = lesson_stats(s, W0, W1)
    st = stats[lid]
    assert st.n == 3 and st.finished == 2 and st.rate == round(2 / 3 * 100, 1)
    assert st.chars["charA"].n == 1 and st.chars["charA"].finished == 0
    assert st.chars["charB"].n == 1 and st.chars["charB"].finished == 1


def test_dataclass_helpers():
    cs = CharStat(character_id="c", n=13, finished=5)
    assert cs.rate == round(5 / 13 * 100, 1)
    ls = LessonStat(lesson_id="x")
    assert ls.rate == 0.0
