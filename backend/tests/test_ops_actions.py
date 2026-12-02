"""ops-mvp1 动作链与回执测试（tasks 6.5 / 7.2）：mock 管线全状态机 + 上架钩子 + 超时自愈 + 回执两分支"""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.main import app
from app.models import Lesson, OpsAction, OpsInsight, utcnow
from app.ops import draft as draft_mod
from app.ops import pipeline_task
from app.ops.actions import on_script_approved, on_script_rejected
from tests.ops_scene import add_rule, build_standard_scene

client = TestClient(app)

_CARD = {"title": "义律线第二幕减负", "diagnosis": "第二幕选择项语义过载",
         "revision_brief": "只改义律第二幕：压缩选择项，其余角色与结局不动",
         "expected_effect": "义律完局率回升带动课题完局率"}


def _pipeline_ok(lesson_id, feedback=None, reuse_candidates=False, mode="rewrite", base_script=None):
    """mock 管线成功：落 pending_review 草稿（真实落库走 store.submit_draft，此处只置状态）"""
    with SessionLocal() as s:
        lesson = s.get(Lesson, lesson_id)
        lesson.script_status = "pending_review"
        s.commit()


def _pipeline_fail(lesson_id, feedback=None, reuse_candidates=False, mode="rewrite", base_script=None):
    """mock 管线失败：fail_stage 语义（script_status=failed + GenerationTask.error）"""
    with SessionLocal() as s:
        lesson = s.get(Lesson, lesson_id)
        lesson.script_status = "failed"
        from app.models import GenerationTask
        s.add(GenerationTask(lesson_id=lesson_id, stage=401, status="failed",
                             error="角色卡生成失败", finished_at=utcnow()))
        s.commit()


@pytest.fixture
def scene(monkeypatch):
    monkeypatch.setattr(draft_mod, "chat_json", lambda *a, **k: dict(_CARD))
    monkeypatch.setattr("app.pipeline.script_runner.run_script_pipeline", _pipeline_ok)
    with SessionLocal() as s:
        from app.models import OpsRule
        s.query(OpsRule).delete()
        s.commit()
        add_rule(s)
        build_standard_scene(s)
    yield


def _run_and_adopt() -> int:
    assert client.post("/api/ops/run", json={"trigger": "manual", "window_days": 14}).status_code == 200
    card = client.get("/api/ops/insights", params={"status": "pending"}).json()[0]
    r = client.post(f"/api/ops/insights/{card['id']}/adopt")
    assert r.status_code == 200, r.text
    return r.json()["action_id"]


def test_adopt_generates_then_reviewing(scene):
    aid = _run_and_adopt()  # TestClient 同步执行后台任务 → 管线成功 → reviewing
    acts = client.get("/api/ops/actions").json()
    assert acts[0]["id"] == aid and acts[0]["status"] == "reviewing"
    assert acts[0]["lesson_topic"] == "甲午海战" and acts[0]["character_id"] == "charB"
    with SessionLocal() as s:  # feedback 透传：revision_brief + 最小修改硬约束
        from app.pipeline.script_runner import run_script_pipeline as real
        # 管线已被 mock 替换，这里只验证 action 落库的 brief
        assert "只改义律第二幕" in s.get(OpsAction, aid).revision_brief


def test_pipeline_fail_then_retry_and_abandon(scene, monkeypatch):
    monkeypatch.setattr("app.pipeline.script_runner.run_script_pipeline", _pipeline_fail)
    aid = _run_and_adopt()
    acts = client.get("/api/ops/actions").json()
    assert acts[0]["status"] == "failed" and "角色卡生成失败" in acts[0]["error"]
    # 重试：换成功管线 → reviewing
    monkeypatch.setattr("app.pipeline.script_runner.run_script_pipeline", _pipeline_ok)
    assert client.post(f"/api/ops/actions/{aid}/retry").status_code == 200
    assert client.get("/api/ops/actions").json()[0]["status"] == "reviewing"
    # 非失败态不可重试；reviewing 不可放弃
    assert client.post(f"/api/ops/actions/{aid}/retry").status_code == 409
    assert client.post(f"/api/ops/actions/{aid}/abandon").status_code == 409


def test_abandon_returns_insight_to_pending(scene, monkeypatch):
    monkeypatch.setattr("app.pipeline.script_runner.run_script_pipeline", _pipeline_fail)
    aid = _run_and_adopt()
    assert client.get("/api/ops/actions").json()[0]["status"] == "failed"
    # 放弃：洞察回到 pending（可再次采纳）
    assert client.post(f"/api/ops/actions/{aid}/abandon").status_code == 200
    assert client.get("/api/ops/insights", params={"status": "pending"}).json()[0]["character_id"] == "charB"
    acts = client.get("/api/ops/actions").json()
    assert acts[0]["status"] == "abandoned"


def test_pipeline_retry_once_then_failed(scene, monkeypatch):
    calls = []

    def always_fail(*a, **k):
        calls.append(1)
        return _pipeline_fail(*a, **k)

    monkeypatch.setattr("app.pipeline.script_runner.run_script_pipeline", always_fail)
    aid = _run_and_adopt()
    assert len(calls) == 2  # 自动重试 1 次
    acts = client.get("/api/ops/actions").json()
    assert acts[0]["status"] == "failed" and acts[0]["error"]


def test_abandon_after_rerun_archives_insight(scene, monkeypatch):
    """无自动去重：采纳后新一轮运行把 adopted 卡归档让位；放弃任务 → 新卡占位时旧卡保持 archived（可删除，不产生孤儿）"""
    monkeypatch.setattr("app.pipeline.script_runner.run_script_pipeline", _pipeline_fail)
    aid = _run_and_adopt()
    with SessionLocal() as s:  # 管线失败置 script_status=failed，同类可比要求 approved → 先恢复
        s.get(Lesson, "LCCC").script_status = "approved"
        s.commit()
    assert client.post("/api/ops/run", json={"trigger": "manual", "window_days": 14}).status_code == 200
    with SessionLocal() as s:
        rows = s.query(OpsInsight).filter(OpsInsight.lesson_id == "LCCC").all()
        assert sum(1 for r in rows if r.status == "archived") == 1  # 原采纳卡被归档让位
    assert client.post(f"/api/ops/actions/{aid}/abandon").status_code == 200
    # 已有更新的 pending 新卡占位（部分唯一索引每键一张活跃卡）→ 旧卡保持 archived，仍可删除
    pend = client.get("/api/ops/insights", params={"status": "pending"}).json()
    assert len(pend) == 1 and pend[0]["character_id"] == "charB"
    with SessionLocal() as s:
        rows = s.query(OpsInsight).filter(OpsInsight.lesson_id == "LCCC").all()
        assert sum(1 for r in rows if r.status == "archived") == 1
    # 已放弃的任务不再阻止删除洞察卡
    with SessionLocal() as s:
        insight_id = (s.query(OpsInsight)
                      .filter(OpsInsight.lesson_id == "LCCC", OpsInsight.status == "archived")
                      .first().id)
    assert client.delete(f"/api/ops/insights/{insight_id}").status_code == 200


def test_approve_hook_publishes_with_verify_window(scene):
    aid = _run_and_adopt()
    with SessionLocal() as s:
        on_script_approved(s, "LCCC")
        action = s.get(OpsAction, aid)
        assert action.status == "published"
        assert action.verify_at - action.published_at == timedelta(days=14)
    # 无对应任务的课题：静默返回
    with SessionLocal() as s:
        on_script_approved(s, "LAAA")  # 不抛异常即静默


def test_reject_hook_round_cap(scene):
    aid = _run_and_adopt()
    with SessionLocal() as s:
        for i in range(3):
            on_script_rejected(s, "LCCC")
            action = s.get(OpsAction, aid)
        assert action.review_round == 3 and action.status == "failed"
        assert "审核打回" in action.error


def test_generating_timeout_selfheal(scene):
    aid = _run_and_adopt()
    with SessionLocal() as s:
        action = s.get(OpsAction, aid)
        action.status = "generating"  # 模拟回调丢失仍卡在生成态
        action.updated_at = utcnow() - timedelta(minutes=20)  # 超 15 分钟
        s.get(Lesson, "LCCC").script_status = ""  # 无在途草稿
        s.commit()
    acts = client.get("/api/ops/actions").json()  # 惰性自愈
    assert acts[0]["status"] == "failed" and "超时" in acts[0]["error"]


def test_generating_selfheal_when_draft_landed(scene):
    aid = _run_and_adopt()
    with SessionLocal() as s:
        action = s.get(OpsAction, aid)
        action.status = "generating"
        action.updated_at = utcnow() - timedelta(minutes=20)
        s.get(Lesson, "LCCC").script_status = "pending_review"  # 草稿已落只是回调丢失
        s.commit()
    acts = client.get("/api/ops/actions").json()
    assert acts[0]["status"] == "reviewing"


def test_receipt_valid_branch(scene):
    aid = _run_and_adopt()
    with SessionLocal() as s:
        # 回执重算前的修订有效：charB 5/13 → 7/13（53.8%），基线 38.5 → Δ +15.3pp
        from app.models import PlaySession
        rows = (s.query(PlaySession)
                .filter(PlaySession.lesson_id == "LCCC", PlaySession.character_id == "charB",
                        PlaySession.abandon_node != "")
                .limit(2).all())
        for r in rows:
            r.abandon_node = ""
        s.commit()
        on_script_approved(s, "LCCC")  # 上架 → published
        action = s.get(OpsAction, aid)
        action.verify_at = utcnow() - timedelta(hours=1)  # 到期
        insight = s.get(OpsInsight, action.insight_id)
        window_days = insight.window_days
        s.commit()
    acts = client.get("/api/ops/actions").json()  # 惰性回执
    a = acts[0]
    assert a["status"] == "done_valid"
    rc = a["receipt"]
    assert rc["baseline_rate"] == round(5 / 13 * 100, 1)
    assert rc["current_rate"] == round(7 / 13 * 100, 1)
    assert rc["delta_pp"] == 15.3  # 53.8 - 38.5（用已展示的舍入率做差，与卡片口径一致）
    assert rc["verdict"] == "valid" and rc["window_days"] == window_days == 14  # 同口径快照
    assert client.get("/api/ops/insights", params={"status": "archived"}).json()  # 关联洞察归档


def test_receipt_invalid_branch_and_not_due(scene):
    aid = _run_and_adopt()
    with SessionLocal() as s:
        on_script_approved(s, "LCCC")
        action = s.get(OpsAction, aid)
        action.verify_at = utcnow() + timedelta(days=3)  # 未到期
        s.commit()
    acts = client.get("/api/ops/actions").json()
    assert acts[0]["status"] == "published" and acts[0]["receipt"] is None
    with SessionLocal() as s:
        action = s.get(OpsAction, aid)
        action.verify_at = utcnow() - timedelta(hours=1)
        s.commit()
    a = client.get("/api/ops/actions").json()[0]
    assert a["status"] == "done_invalid"  # 5/13 → 0 回升
    assert a["receipt"]["delta_pp"] == 0.0 and a["receipt"]["verdict"] == "invalid"
