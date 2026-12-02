"""ops-mvp1 API 测试（tasks 5.6）：去重三态与冷却、限频、窗口透传、观察卡、驳回必填、重复采纳 409"""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.main import app
from app.models import OpsAction, OpsInsight, OpsRun, utcnow
from app.ops import draft as draft_mod
from tests.ops_scene import add_rule, build_standard_scene

client = TestClient(app)

_CARD = {"title": "义律线第二幕减负", "diagnosis": "第二幕选择项语义过载（原文引用略）",
         "revision_brief": "只改义律第二幕：压缩选择项，其余角色与结局不动",
         "expected_effect": "义律完局率回升带动课题完局率"}


@pytest.fixture(autouse=True)
def _scene_and_llm(monkeypatch):
    monkeypatch.setattr(draft_mod, "chat_json", lambda *a, **k: dict(_CARD))
    with SessionLocal() as s:
        from app.models import OpsRule
        s.query(OpsRule).delete()  # 清掉迁移种子/上一用例残留，避免唯一键冲突
        s.commit()
        add_rule(s)
        build_standard_scene(s)
    yield
    # conftest 统一 TRUNCATE


def _run(**over):
    body = {"trigger": "manual", "window_days": 14}
    body.update(over)
    return client.post("/api/ops/run", json=body)


def _pending():
    r = client.get("/api/ops/insights", params={"status": "pending"})
    assert r.status_code == 200
    return r.json()


def test_run_creates_action_insight_with_llm_card():
    r = _run()
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["status"] == "done" and data["insights_created"] == 1
    assert data["llm_calls"] == 1  # 只有 LC/charB 一个命中 → 1 次 LLM
    cards = _pending()
    assert len(cards) == 1
    c = cards[0]
    assert c["lesson_id"] == "LCCC" and c["character_id"] == "charB"
    assert c["insight_type"] == "action" and c["llm_used"] is True
    assert c["lesson_topic"] == "甲午海战"
    ev = c["evidence"]
    assert ev["lesson_rate"] == 35.8 and ev["median"] == 65.0 and ev["lesson_n"] == 53
    assert ev["char_rate"] == round(5 / 13 * 100, 1) and ev["char_n"] == 13
    assert ev["first_attempt"] is True and ev["window"]["days"] == 14
    assert {s["id"] for s in ev["siblings"]} == {"charA", "charB"}
    # 运行记录可回放
    with SessionLocal() as s:
        run = s.query(OpsRun).one()
        assert run.status == "done" and run.llm_calls == 1
        assert run.summary["lessons_scanned"] == 3


def test_rerun_archives_active_and_creates_new():
    """无自动去重（用户决策 2026-12-02）：再次命中同键 → 旧活跃卡归档让位，出新卡"""
    _run()
    r = _run()
    assert r.json()["insights_created"] == 1
    cards = _pending()
    assert len(cards) == 1
    with SessionLocal() as s:
        rows = s.query(OpsInsight).all()
        assert len(rows) == 2
        assert sum(1 for x in rows if x.status == "archived") == 1
        assert sum(1 for x in rows if x.status == "pending") == 1
    # rejected 不再有冷却：驳回后再次运行立即出新卡
    rid = cards[0]["id"]
    assert client.post(f"/api/ops/insights/{rid}/reject",
                       json={"reason": "结论与近期课堂反馈不符"}).status_code == 200
    r = _run()
    assert r.json()["insights_created"] == 1 and len(_pending()) == 1


def test_delete_insight_and_adopted_guard():
    _run()
    rid = _pending()[0]["id"]
    # adopted 卡不可删（挂有动作链）；pending 可物理删除
    insight_id = rid
    assert client.delete(f"/api/ops/insights/{insight_id}").status_code == 200
    assert client.delete(f"/api/ops/insights/{insight_id}").status_code == 404
    _run()
    with SessionLocal() as s:
        row = s.query(OpsInsight).filter_by(status="pending").one()
        s.add(OpsAction(insight_id=row.id, lesson_id=row.lesson_id, character_id=row.character_id,
                        product="script", revision_brief="b", status="generating",
                        review_round=0, baseline_rate=35.8, created_at=utcnow(),
                        updated_at=utcnow()))
        s.commit()
        aid = row.id
    assert client.delete(f"/api/ops/insights/{aid}").status_code == 409


def test_auto_daily_limit_manual_unlimited():
    assert _run(trigger="auto").status_code == 200
    r = _run(trigger="auto")  # 同一 Asia/Shanghai 自然日第二次自动运行
    assert r.status_code == 409
    assert _run().status_code == 200  # 手动不受限频
    assert _run().status_code == 200
    with SessionLocal() as s:
        run = s.query(OpsRun).filter_by(trigger="auto").first()
        run.started_at = utcnow() - timedelta(days=1)  # 昨天跑过 → 今日 auto_due
        s.commit()
    assert _run(trigger="auto").status_code == 200


def test_window_params_passthrough():
    r = _run(window_start="2026-01-01T00:00:00", window_end="2026-01-15T00:00:00",
             window_days=None)
    assert r.status_code == 200
    assert r.json()["window_days"] == 14
    with SessionLocal() as s:
        run = s.query(OpsRun).order_by(OpsRun.id.desc()).first()
        assert run.window_days == 14
    assert _run(window_days=10).status_code == 422  # 非 7/14/30 且无自定义窗口
    r = _run(window_start="bad", window_end="2026-01-15T00:00:00")
    assert r.status_code == 422
    r = _run(window_start="2026-01-15T00:00:00", window_end="2026-01-01T00:00:00")
    assert r.status_code == 422  # end <= start


def test_observation_card_not_adoptable_but_dismissable(monkeypatch):
    # 无显著兄弟差距 → 观察卡（不调 LLM）
    calls = []
    monkeypatch.setattr(draft_mod, "chat_json", lambda *a, **k: calls.append(1) or dict(_CARD))
    with SessionLocal() as s:
        from app.models import PlaySession
        s.query(PlaySession).filter(PlaySession.lesson_id == "LCCC",
                                    PlaySession.character_id == "charB").delete()
        # charB 改为 14/7=50%（中位数 60 → 差距 10 < 15）：LC 课题仍触发但无显著角色
        from tests.ops_scene import _sessions
        _sessions(s, "LCCC", "charB", 14, 7)
        s.commit()
    # charB 改为 14/7=50%：LC 课题率 21/54≈38.9 仍触发，但兄弟差距 10 < 15 → 观察卡
    r = _run()
    assert r.json()["insights_created"] == 1 and r.json()["llm_calls"] == 0
    cards = _pending()
    assert cards[0]["insight_type"] == "observation" and cards[0]["llm_used"] is False
    assert calls == []  # 观察级不调 LLM
    assert client.post(f"/api/ops/insights/{cards[0]['id']}/adopt").status_code == 409
    assert client.post(f"/api/ops/insights/{cards[0]['id']}/dismiss").status_code == 200
    assert client.get("/api/ops/insights", params={"status": "archived"}).json()[0]["id"] == cards[0]["id"]


def test_reject_requires_reason():
    _run()
    rid = _pending()[0]["id"]
    assert client.post(f"/api/ops/insights/{rid}/reject", json={"reason": ""}).status_code == 422
    assert client.post(f"/api/ops/insights/{rid}/reject", json={}).status_code == 422


def test_adopt_flow_and_duplicate_409(monkeypatch):
    # TestClient 同步执行 BackgroundTasks：mock 掉真实管线，只验证 API 层状态流转
    monkeypatch.setattr("app.ops.pipeline_task.run_action_pipeline", lambda aid: None)
    _run()
    card = _pending()[0]
    r = client.post(f"/api/ops/insights/{card['id']}/adopt")
    assert r.status_code == 200
    assert r.json()["status"] == "generating"
    aid = r.json()["action_id"]
    # 重复采纳：洞察已 adopted
    assert client.post(f"/api/ops/insights/{card['id']}/adopt").status_code == 409
    # adopted 状态列表可见，动作已创建且带基线
    assert client.get("/api/ops/insights", params={"status": "adopted"}).json()[0]["id"] == card["id"]
    acts = client.get("/api/ops/actions").json()
    assert acts[0]["id"] == aid and acts[0]["status"] == "generating"
    assert acts[0]["baseline_rate"] == round(5 / 13 * 100, 1)
    assert "只改" in acts[0]["revision_brief"]


def test_overview_counts_and_auto_due():
    assert client.get("/api/ops/overview").status_code == 200
    o = client.get("/api/ops/overview").json()
    assert o["last_run"] is None and o["auto_due"] is True
    assert o["counts"] == {"pending": 0, "adopted": 0, "rejected": 0, "archived": 0}
    _run()
    o = client.get("/api/ops/overview").json()
    assert o["counts"]["pending"] == 1
    assert o["last_run"]["insights_created"] == 1
    assert o["auto_due"] is True  # 手动运行不占用自动名额
