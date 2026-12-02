"""任务 2：统计埋点——session 公开上报（信任边界）+ dashboard 聚合"""
import time

import pytest
from fastapi.testclient import TestClient

from app.api.deps import require_admin
from app.api.nonces import sign_nonce
from app.db import SessionLocal
from app.main import app
from app.models import Lesson, PlaySession, uid

client = TestClient(app)


@pytest.fixture(autouse=True)
def real_auth_and_clean():
    # conftest 全局放行 require_admin；dashboard 401 用例需恢复真实校验（参照 test_admin_auth）
    app.dependency_overrides.pop(require_admin, None)
    yield
    app.dependency_overrides[require_admin] = lambda: None
    with SessionLocal() as s:
        s.query(PlaySession).delete()
        s.commit()


def _lesson() -> str:
    with SessionLocal() as s:
        lid = uid()
        s.add(Lesson(id=lid, topic="测试战役包", created_at="2026-01-01", updated_at="2026-01-01"))
        s.commit()
        return lid


def _post(**over):
    body = dict(
        lesson_id=_lesson(), session_type="script", channel="admin", user_id="admin",
        decision_seq=[{"act_no": 1, "choice_idx": 0, "dwell_ms": 1200}],
        abandon_node="", ending_id="e1", share_clicked=False, dwell_total_ms=5000,
    )
    body.update(over)
    return client.post("/api/stats/session", json=body)


def test_session_public_no_token_persists():
    r = _post()
    assert r.status_code in (200, 202)
    assert r.json() == {"ok": True}
    with SessionLocal() as s:
        assert s.query(PlaySession).filter_by(channel="admin").count() == 1


def test_unknown_lesson_202_dropped():
    r = _post(lesson_id="no-such-lesson")
    assert r.status_code in (200, 202)
    with SessionLocal() as s:
        assert s.query(PlaySession).count() == 0


def test_decision_seq_too_long_202_dropped():
    # 101 条决策超上限 → pydantic 校验失败 → 202/422 都算丢弃，关键是绝不落库
    _post(decision_seq=[{"act_no": 1, "choice_idx": 0, "dwell_ms": 1}] * 101)
    with SessionLocal() as s:
        assert s.query(PlaySession).count() == 0


def test_extra_fields_and_long_strings_dropped():
    _post(user_id="x" * 33, evil="boom")
    with SessionLocal() as s:
        assert s.query(PlaySession).count() == 0


def test_decision_items_whitelist_filtered():
    lid = _lesson()
    _post(lesson_id=lid, decision_seq=[
        {"act_no": 2, "choice_idx": 1, "dwell_ms": 800, "hacker": 1},
        {"act_no": 3, "choice_idx": 2},
    ])
    with SessionLocal() as s:
        row = s.query(PlaySession).one()
        assert row.decision_seq == [{"act_no": 2, "choice_idx": 1, "dwell_ms": 800}]


def test_session_character_id_persisted():
    # ops-mvp1 角色维度：含 character_id 落库；缺字段默认空串（旧客户端兼容，课题级统计不受影响）
    lid = _lesson()
    _post(lesson_id=lid, character_id="char-b", abandon_node="2")
    _post(lesson_id=lid)  # 不带 character_id
    with SessionLocal() as s:
        chars = sorted(r.character_id for r in s.query(PlaySession).all())
        assert chars == ["", "char-b"]
    h = {"Authorization": f"Bearer {_login()}"}
    d = client.get("/api/stats/dashboard", params={"lesson_id": lid}, headers=h).json()
    # 缺字段行不进角色级统计，但课题级完局率口径不变：2 局 1 完局
    assert d["opening"] == 2 and d["finished"] == 1 and d["completion_rate"] == 0.5


def test_dashboard_no_token_401():
    assert client.get("/api/stats/dashboard").status_code == 401


def _login():
    return client.post("/api/auth/login", json={"username": "admin", "password": "testpass"}).json()["token"]


def test_dashboard_aggregation():
    lid = _lesson()
    # 完局一局：分享过；弃坑一局（弃在第 2 幕）；到达数由 decision_seq 反推
    _post(lesson_id=lid, ending_id="e1", share_clicked=True,
          decision_seq=[{"act_no": 1, "choice_idx": 0, "dwell_ms": 100},
                        {"act_no": 2, "choice_idx": 1, "dwell_ms": 200}])
    _post(lesson_id=lid, abandon_node="2",
          decision_seq=[{"act_no": 1, "choice_idx": 1, "dwell_ms": 300}])
    h = {"Authorization": f"Bearer {_login()}"}
    d = client.get("/api/stats/dashboard", params={"lesson_id": lid}, headers=h).json()
    assert d["opening"] == 2
    assert d["finished"] == 1
    assert d["completion_rate"] == 0.5
    assert d["share_rate"] == 1.0
    assert d["avg_dwell_ms"] == (5000 + 5000) // 2
    node = {n["node"]: n for n in d["abandon_by_node"]}
    assert node["1"]["reached"] == 2 and node["1"]["abandoned"] == 0
    assert node["2"]["reached"] == 2 and node["2"]["abandoned"] == 1 and node["2"]["rate"] == 0.5
    # 弃坑降序：第 2 幕（弃坑 1）排第 1 幕前面
    assert [n["node"] for n in d["abandon_by_node"]][0] == "2"
    assert len(d["daily"]) == 14
    assert sum(b["opening"] for b in d["daily"]) == 2
    # 主题热度：script_opening=2，合计降序在首位
    assert d["by_lesson"][0]["lesson_id"] == lid and d["by_lesson"][0]["topic"] == "测试战役包"
    assert d["by_lesson"][0]["script_opening"] == 2 and d["by_lesson"][0]["opening"] == 2


def test_inquiry_visit_counts_but_not_in_rates():
    # 导读/探究访问：计入主题热度与趋势开局，不进完局率/分享率/平均时长口径
    lid = _lesson()
    for st in ("inquiry", "guide"):
        r = client.post("/api/stats/session", json=dict(
            lesson_id=lid, session_type=st, channel="web", user_id="u1",
            decision_seq=[{"act_no": 1, "choice_idx": 0, "dwell_ms": 1}],  # 无决策概念，应被忽略
        ))
        assert r.status_code in (200, 202)
    _post(lesson_id=lid, ending_id="e1")  # 一局完局剧本杀
    h = {"Authorization": f"Bearer {_login()}"}
    d = client.get("/api/stats/dashboard", params={"lesson_id": lid}, headers=h).json()
    t = d["by_lesson"][0]
    assert t["inquiry_opening"] == 1 and t["guide_opening"] == 1 and t["opening"] == 3
    assert d["opening"] == 1 and d["completion_rate"] == 1.0  # 率值不含导读/探究
    assert d["avg_dwell_ms"] == 5000


def test_share_event_updates_last_session_not_insert():
    # reportShare 轻量事件：归并到最近**已 verified** 完局行（防伪造），不再虚增 opening/finished
    lid = _lesson()
    _post(lesson_id=lid, ending_id="e1",
          decision_seq=[{"act_no": 1, "choice_idx": 0, "dwell_ms": 100}])
    # 完局行未 verified（无 nonce）→ 分享事件不粘附
    r = client.post("/api/stats/session", json=dict(
        lesson_id=lid, session_type="script", channel="admin", user_id="admin",
        ending_id="e1", share_clicked=True, share_event=True,
    ))
    assert r.status_code in (200, 202)
    with SessionLocal() as s:
        row = s.query(PlaySession).one()
        assert row.share_clicked is False
    h = {"Authorization": f"Bearer {_login()}"}
    d = client.get("/api/stats/dashboard", params={"lesson_id": lid}, headers=h).json()
    assert d["opening"] == 1 and d["share_rate"] == 0.0
    # verified 完局行（合法 nonce 完局上报）→ 分享事件正常归并（不插新行）
    r = client.post("/api/stats/session", json=dict(
        lesson_id=lid, session_type="script", channel="admin", user_id="admin",
        ending_id="e1", dwell_total_ms=60000,
        decision_seq=[{"act_no": 1, "choice_idx": 0, "dwell_ms": 100},
                      {"act_no": 2, "choice_idx": 0, "dwell_ms": 100},
                      {"act_no": 3, "choice_idx": 0, "dwell_ms": 100}],
        nonce=sign_nonce(lid, "admin", ts=int(time.time()) - 60),
    ))
    assert r.status_code in (200, 202)
    with SessionLocal() as s:
        assert s.query(PlaySession).count() == 2  # 未 verified 行 + verified 完局行
        assert s.query(PlaySession).filter_by(verified=True).count() == 1
    r = client.post("/api/stats/session", json=dict(
        lesson_id=lid, session_type="script", channel="admin", user_id="admin",
        ending_id="e1", share_clicked=True, share_event=True,
    ))
    assert r.status_code in (200, 202)
    with SessionLocal() as s:
        assert s.query(PlaySession).count() == 2  # 分享归并到 verified 行，不插新行
        assert s.query(PlaySession).filter_by(verified=True).one().share_clicked is True
    d = client.get("/api/stats/dashboard", params={"lesson_id": lid}, headers=h).json()
    # 分析口径计全部行（opening=2、分享率 1/2）；解锁口径只认 verified——两者语义独立
    assert d["opening"] == 2 and d["share_rate"] == 0.5


def test_nonce_replay_rejected():
    """P0-1 复审项：nonce 一次性消费——同一合法 nonce 第二次上报不得再产生 verified 行"""
    lid = _lesson()
    nonce = sign_nonce(lid, "admin", ts=int(time.time()) - 60)
    seq = [{"act_no": i, "choice_idx": 0, "dwell_ms": 100} for i in (1, 2, 3)]
    body = dict(lesson_id=lid, session_type="script", channel="admin", user_id="admin",
                abandon_node="", ending_id="e1", dwell_total_ms=60000,
                decision_seq=seq, nonce=nonce)
    assert client.post("/api/stats/session", json=body).status_code in (200, 202)
    assert client.post("/api/stats/session", json=body).status_code in (200, 202)
    with SessionLocal() as s:
        assert s.query(PlaySession).filter_by(verified=True).count() == 1  # 重放不算 verified


def test_dashboard_days_filter():
    lid = _lesson()
    _post(lesson_id=lid)
    with SessionLocal() as s:
        row = s.query(PlaySession).one()
        row.created_at = "2020-01-01T00:00:00"
        s.commit()
    h = {"Authorization": f"Bearer {_login()}"}
    d = client.get("/api/stats/dashboard", params={"lesson_id": lid, "days": 30}, headers=h).json()
    assert d["opening"] == 0
    d2 = client.get("/api/stats/dashboard", params={"lesson_id": lid, "days": 0}, headers=h).json()
    assert d2["opening"] == 1


def test_dashboard_filters():
    lid = _lesson()
    _post(lesson_id=lid, channel="web", session_type="sandbox", user_id="u1")
    h = {"Authorization": f"Bearer {_login()}"}
    d = client.get("/api/stats/dashboard", params={"channel": "web"}, headers=h).json()
    assert d["opening"] == 1
    d2 = client.get("/api/stats/dashboard", params={"channel": "micro"}, headers=h).json()
    assert d2["opening"] == 0 and d2["abandon_by_node"] == []


def test_dashboard_sql_pushdown_parity():
    """SQL 下推（SQLA 轨）与内存聚合（CloudBase 轨共用口径）逐字段一致——防两套算法分叉。

    数据刻意覆盖：多课件多类型、script act_no 与 sandbox node_id 混合的弃坑分布、
    分享/弃坑/完局组合、跨天趋势桶。"""
    from datetime import datetime, timedelta, timezone as tz
    from app.api.stats import _aggregate, _conds, _dashboard_sqla, _session_row

    lid, lid2 = _lesson(), _lesson()
    with SessionLocal() as s:
        s.query(Lesson).filter(Lesson.id == lid2).update({"topic": "第二包"})
        now = datetime.now(tz.utc)
        yesterday = now - timedelta(days=1)
        rows = [
            # script 完局并分享：act 1/2 到达
            PlaySession(id=uid(), lesson_id=lid, session_type="script", channel="web",
                        user_id="u1", decision_seq=[{"act_no": 1, "choice_idx": 0, "dwell_ms": 100},
                                                    {"act_no": 2, "choice_idx": 1, "dwell_ms": 200}],
                        abandon_node="", ending_id="e1", share_clicked=True,
                        dwell_total_ms=60000, verified=True, created_at=now),
            # script 昨日弃坑在第 3 幕：act 1/3 到达
            PlaySession(id=uid(), lesson_id=lid, session_type="script", channel="web",
                        user_id="u2", decision_seq=[{"act_no": 1, "choice_idx": 0, "dwell_ms": 100},
                                                    {"act_no": 3, "choice_idx": 0, "dwell_ms": 100}],
                        abandon_node="3", ending_id="", share_clicked=False,
                        dwell_total_ms=20000, verified=False, created_at=yesterday),
            # sandbox 弃坑在 node n2（弃坑分布的 node_id 分支）
            PlaySession(id=uid(), lesson_id=lid, session_type="sandbox", channel="micro",
                        user_id="u3", decision_seq=[{"node_id": "n1", "opt_idx": 0, "dwell_ms": 50},
                                                    {"node_id": "n2", "opt_idx": 1, "dwell_ms": 60}],
                        abandon_node="n2", ending_id="", share_clicked=True,
                        dwell_total_ms=110, verified=False, created_at=now),
            # 导读/探究：进热度与趋势，不进率值
            PlaySession(id=uid(), lesson_id=lid, session_type="inquiry", channel="web",
                        user_id="u1", decision_seq=[], abandon_node="", ending_id="",
                        share_clicked=False, dwell_total_ms=0, verified=False, created_at=now),
            PlaySession(id=uid(), lesson_id=lid, session_type="guide", channel="web",
                        user_id="u1", decision_seq=[], abandon_node="", ending_id="",
                        share_clicked=False, dwell_total_ms=0, verified=False, created_at=now),
            # 第二课件一局完局
            PlaySession(id=uid(), lesson_id=lid2, session_type="script", channel="web",
                        user_id="u4", decision_seq=[{"act_no": 1, "choice_idx": 0, "dwell_ms": 10}],
                        abandon_node="", ending_id="e2", share_clicked=False,
                        dwell_total_ms=9000, verified=False, created_at=now),
        ]
        s.add_all(rows)
        s.commit()

        day_start = now.date() - timedelta(days=13)
        topics = {lid: "测试战役包", lid2: "第二包"}
        for st, ch in (("", ""), ("script", ""), ("", "micro")):
            sqla = _dashboard_sqla(s, "", st, ch, None, None, topics, day_start, 14)
            mem_rows = [_session_row(r) for r in s.query(PlaySession).filter(
                *_conds("", st, ch, None, None)).all()]
            mem = _aggregate(mem_rows, topics, day_start, 14)
            assert sqla == mem, (st, ch)
