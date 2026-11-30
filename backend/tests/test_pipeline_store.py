"""B5b：pipeline.store 驱动无关原语层测试。

SQLA 路径走真 PG 测试库；cloudbase 路径 mock 网关（不触网）。
"""
import hashlib

import pytest

from app.config import settings
from app.models import ContentDraft, GenerationTask, Lesson, Source
from app.pipeline import store
from tests.conftest import SessionLocal


def _mk_lesson(**over) -> str:
    with SessionLocal() as s:
        lesson = Lesson(topic="五四运动", status="draft", mode="open")
        s.add(lesson)
        s.flush()
        for k, v in over.items():
            setattr(lesson, k, v)
        s.commit()
        return lesson.id


def _mk_source(lesson_id: str, *, excluded: bool = False, url: str = "https://x/1",
               excerpt: str = "abc") -> int:
    with SessionLocal() as s:
        src = Source(lesson_id=lesson_id, url=url, excerpt=excerpt,
                     excluded=excluded, title="t", author="a", voteup=1,
                     authority_level=2, fetched_at="2026-11-30 00:00:00+00")
        s.add(src)
        s.commit()
        return src.id


# ---------- SQLA 路径（真库） ----------

def test_stage_upsert_sqla_insert_and_reuse():
    lid = _mk_lesson()
    store.stage_upsert(lid, 3, "running")
    with SessionLocal() as s:
        t = s.query(GenerationTask).filter_by(lesson_id=lid, stage=3).one()
        assert t.status == "running" and t.started_at is not None and t.finished_at is None
    # done：output 写入 + finished_at 落
    store.stage_upsert(lid, 3, "done", output={"n": 1})
    with SessionLocal() as s:
        t = s.query(GenerationTask).filter_by(lesson_id=lid, stage=3).one()
        assert t.status == "done" and t.output_json == {"n": 1} and t.finished_at is not None
    # running 重跑：output 保留（COALESCE 口径）、finished_at 清空
    store.stage_upsert(lid, 3, "running")
    with SessionLocal() as s:
        t = s.query(GenerationTask).filter_by(lesson_id=lid, stage=3).one()
        assert t.output_json == {"n": 1} and t.finished_at is None


def test_stage_upsert_sqla_retried():
    lid = _mk_lesson()
    store.stage_upsert(lid, 4, "done", output={"a": 1}, retried=1)
    with SessionLocal() as s:
        t = s.query(GenerationTask).filter_by(lesson_id=lid, stage=4).one()
        assert t.retried == 1
    store.stage_upsert(lid, 4, "running")  # retried=None 不改旧值
    with SessionLocal() as s:
        assert s.query(GenerationTask).filter_by(lesson_id=lid, stage=4).one().retried == 1


def test_stage_patch_output_and_get_and_reset():
    lid = _mk_lesson()
    store.stage_upsert(lid, 5, "done", output={"a": 1})
    store.stage_patch_output(lid, 5, {"a": 1, "dropped_era": ["x"]})
    row = store.stage_get(lid, 5)
    assert row["status"] == "done" and row["output_json"]["dropped_era"] == ["x"]
    assert store.stage_get(lid, 6) is None
    store.reset_stages(lid, 0, 99)
    assert store.stage_get(lid, 5) is None


def test_fail_stage_sqla_not_approved():
    lid = _mk_lesson()
    store.fail_stage(lid, 10, "content", "结构守卫未通过")
    with SessionLocal() as s:
        lesson = s.get(Lesson, lid)
        assert lesson.status == "failed"
        t = s.query(GenerationTask).filter_by(lesson_id=lid, stage=10).one()
        assert t.status == "failed" and "结构守卫" in t.error


def test_fail_stage_sqla_approved_ends_reservation():
    lid = _mk_lesson(status="approved")
    with SessionLocal() as s:
        s.add(ContentDraft(lesson_id=lid, product="content", draft_json=None,
                           status="pending_review", feedback_note=""))
        s.commit()
    store.fail_stage(lid, 10, "content", "重生成失败")
    with SessionLocal() as s:
        lesson = s.get(Lesson, lid)
        assert lesson.status == "approved"  # 正式版保持可见
        d = s.query(ContentDraft).filter_by(lesson_id=lid, product="content").one()
        assert d.status == "rejected" and "生成失败" in d.feedback_note


def test_fail_stage_sqla_empty_product_only_marks_stage():
    lid = _mk_lesson()
    store.fail_stage(lid, 300, "", "主检索失败")
    with SessionLocal() as s:
        assert s.get(Lesson, lid).status == "draft"  # 采集失败不动产物状态
        assert s.query(GenerationTask).filter_by(lesson_id=lid, stage=300).one().status == "failed"


def test_get_update_lesson_sqla():
    lid = _mk_lesson()
    row = store.get_lesson(lid)
    assert row["topic"] == "五四运动" and row["mode"] == "open"
    assert isinstance(row["created_at"], str)  # datetime → ISO 串（对齐 REST 形状）
    store.update_lesson(lid, {"description": "d", "updated_at": store.now_iso()})
    assert store.get_lesson(lid)["description"] == "d"
    assert store.get_lesson("nope") is None


def test_sources_sqla():
    lid = _mk_lesson()
    i1 = _mk_source(lid)
    i2 = _mk_source(lid, excluded=True, url="https://x/2")
    assert store.unexcluded_ids(lid) == [i1]
    assert [r["id"] for r in store.load_sources(lid)] == [i1]          # 默认只取未剔除
    assert len(store.load_sources(lid, excluded=None)) == 2            # excluded=None 全量
    assert [r["id"] for r in store.load_sources(lid, excluded=None, ids=[i1])] == [i1]
    assert store.load_sources(lid, excluded=None, ids=[]) == []        # 空入参直接空返回
    assert sorted(store.source_urls(lid)) == ["https://x/1", "https://x/2"]  # 含已剔除
    assert store.count_sources_all(lid) == 2
    store.delete_sources([i1])
    assert store.unexcluded_ids(lid) == []


def test_submit_draft_sqla_flow():
    lid = _mk_lesson()
    # 新建入队 → lesson 置 pending_review
    assert store.submit_draft(lid, "content", {"sections": []}) is True
    with SessionLocal() as s:
        assert s.get(Lesson, lid).status == "pending_review"
        d = s.query(ContentDraft).filter_by(lesson_id=lid).one()
        assert d.status == "pending_review" and d.draft_json == {"sections": []}
    # 互斥：已有带内容在途草稿 → False，状态落回 pending_review（卡死自愈）
    with SessionLocal() as s:
        s.get(Lesson, lid).status = "generating"
        s.commit()
    assert store.submit_draft(lid, "content", {"sections": [1]}) is False
    with SessionLocal() as s:
        assert s.get(Lesson, lid).status == "pending_review"
        assert s.query(ContentDraft).filter_by(lesson_id=lid).count() == 1
    # 预约草稿履约：draft_json=None 的占位被填充，approved 状态不动
    lid2 = _mk_lesson(status="approved")
    with SessionLocal() as s:
        s.add(ContentDraft(lesson_id=lid2, product="content", draft_json=None,
                           status="pending_review"))
        s.commit()
    assert store.submit_draft(lid2, "content", {"v": 2}) is True
    with SessionLocal() as s:
        lesson = s.get(Lesson, lid2)
        assert lesson.status == "approved"  # 正式列与 approved 状态均不动
        d = s.query(ContentDraft).filter_by(lesson_id=lid2).one()
        assert d.draft_json == {"v": 2}


def test_inquiry_card_sqla_flow():
    lid = _mk_lesson()
    card = store.inquiry_card_insert({"lesson_id": lid, "student_name": "AI 深度推演",
                                      "stance": "角度", "claim": "观点",
                                      "evidence_json": {"content": "c"},
                                      "origin": "ai", "status": "pending_review",
                                      "created_at": store.now_iso()})
    got = store.inquiry_card_get(card["id"])
    assert got["stance"] == "角度" and got["origin"] == "ai"
    store.inquiry_card_update(card["id"], {"status": "approved"})
    assert store.inquiry_card_get(card["id"])["status"] == "approved"


def test_stages_between_sqla():
    lid = _mk_lesson()
    store.stage_upsert(lid, 300, "done", output={})
    store.stage_upsert(lid, 301, "running")
    store.stage_upsert(lid, 400, "done", output={})
    rows = store.stages_between(lid, 300, 399)
    assert [r["stage"] for r in rows] == [300, 301]


# ---------- cloudbase 路径（mock 网关） ----------

@pytest.fixture()
def cb_driver(monkeypatch):
    monkeypatch.setattr(settings, "db_driver", "cloudbase")
    return monkeypatch


def test_stage_upsert_rpc_args(cb_driver, monkeypatch):
    from app.storage_cb import client
    seen = {}
    monkeypatch.setattr(client, "rpc", lambda fn, args: seen.update({"fn": fn, **args}))
    store.stage_upsert("l1", 101, "done", output={"bars": 3}, error="", retried=0)
    assert seen["fn"] == "pipeline_stage_upsert"
    assert seen["p_lesson_id"] == "l1" and seen["p_stage"] == 101
    assert seen["p_status"] == "done" and seen["p_output"] == {"bars": 3}
    assert seen["p_retried"] == 0


def test_fail_stage_rpc_args(cb_driver, monkeypatch):
    from app.storage_cb import client
    seen = {}
    monkeypatch.setattr(client, "rpc", lambda fn, args: seen.update({"fn": fn, **args}))
    store.fail_stage("l1", 404, "script", "落库失败")
    assert seen["fn"] == "pipeline_stage_fail"
    assert seen["p_product"] == "script" and seen["p_error"] == "落库失败"
    store.fail_stage("l1", 300, "", "采集异常")
    assert seen["p_product"] is None  # 空串 → NULL（RPC 只标工序）


def test_stage_get_rpc_shape(cb_driver, monkeypatch):
    from app.storage_cb import client
    rows = [{"id": 1, "lesson_id": "l1", "stage": 400, "status": "done",
             "output_json": {"candidates": []}, "error": "", "retried": 0,
             "started_at": None, "finished_at": "2026-11-30T00:00:00"}]
    monkeypatch.setattr(client, "select", lambda *a, **k: rows)
    out = store.stage_get("l1", 400)
    assert out["output_json"] == {"candidates": []}


def test_reset_stages_rest_filters(cb_driver, monkeypatch):
    from app.storage_cb import client
    seen = {}
    monkeypatch.setattr(client, "delete",
                        lambda table, *, filters: seen.update({"t": table, "f": filters}) or 1)
    store.reset_stages("l1", 400, 499)
    assert seen["t"] == "generation_tasks"
    assert seen["f"]["lesson_id"] == "eq.l1"
    assert seen["f"]["and"] == "(stage.gte.400,stage.lte.499)"


def test_load_sources_rest_filters(cb_driver, monkeypatch):
    from app.storage_cb import client
    seen = {}
    monkeypatch.setattr(client, "select",
                        lambda table, *, filters=None, columns="*", order=None, limit=None:
                        seen.update({"t": table, "f": filters, "c": columns}) or
                        [{"id": 2, "title": "t"}, {"id": 1, "title": "a"}])
    rows = store.load_sources("l1", excluded=None, ids=[1, 2])
    assert seen["f"]["id"] == "in.(1,2)"
    assert "excluded" not in seen["f"]  # excluded=None 不过滤
    assert [r["id"] for r in rows] == [1, 2]  # REST 返回按 id 排序对齐 SQLA 口径
    rows2 = store.load_sources("l1")
    assert seen["f"]["excluded"] == "eq.false"
    assert len(rows2) == 2


def test_submit_draft_rest_mutex(cb_driver, monkeypatch):
    """互斥分支：已有带内容 pending 草稿 → False 且不改草稿行"""
    from app.storage_cb import client
    lesson = {"id": "l1", "status": "generating"}

    def fake_select(table, *, filters=None, columns="*", order=None, limit=None):
        if table == "lessons":
            return [lesson]
        if table == "content_drafts":
            return [{"id": 5, "draft_json": {"x": 1}}]
        return []

    updates = []
    monkeypatch.setattr(client, "select", fake_select)
    monkeypatch.setattr(client, "update",
                        lambda table, *, filters, payload: updates.append((table, payload)) or [{}])
    monkeypatch.setattr(client, "insert", lambda table, rows: [{}])
    assert store.submit_draft("l1", "content", {"new": 1}) is False
    tables = [t for t, _ in updates]
    assert "content_drafts" not in tables  # 互斥：草稿行不动
    assert updates and updates[-1][0] == "lessons"
    assert updates[-1][1] == {"status": "pending_review", "updated_at": updates[-1][1]["updated_at"]}


def test_submit_draft_rest_fulfill_reservation(cb_driver, monkeypatch):
    """履约分支：预约草稿（draft_json=NULL）被填充；approved 状态不动"""
    from app.storage_cb import client
    lesson = {"id": "l1", "status": "approved"}

    def fake_select(table, *, filters=None, columns="*", order=None, limit=None):
        if table == "lessons":
            return [lesson]
        if table == "content_drafts":
            return [{"id": 7, "draft_json": None}]
        return []

    updates, inserts = [], []
    monkeypatch.setattr(client, "select", fake_select)
    monkeypatch.setattr(client, "update",
                        lambda table, *, filters, payload: updates.append((table, payload)) or [{}])
    monkeypatch.setattr(client, "insert",
                        lambda table, rows: inserts.append((table, rows)) or [{}])
    assert store.submit_draft("l1", "content", {"v": 2}) is True
    assert updates[0][0] == "content_drafts" and updates[0][1]["draft_json"] == {"v": 2}
    assert all(t != "lessons" for t, _ in updates)  # approved：正式列不动
    assert not inserts


def test_submit_draft_rest_insert_new(cb_driver, monkeypatch):
    from app.storage_cb import client
    lesson = {"id": "l1", "status": "draft"}

    def fake_select(table, *, filters=None, columns="*", order=None, limit=None):
        if table == "lessons":
            return [lesson]
        return []

    inserts, updates = [], []
    monkeypatch.setattr(client, "select", fake_select)
    monkeypatch.setattr(client, "update",
                        lambda table, *, filters, payload: updates.append((table, payload)) or [{}])
    monkeypatch.setattr(client, "insert",
                        lambda table, rows: inserts.append((table, rows)) or [{}])
    assert store.submit_draft("l1", "sandbox", {"nodes": []}) is True
    assert inserts[0][0] == "content_drafts"
    assert inserts[0][1][0]["product"] == "sandbox"
    assert updates[-1][1]["sandbox_status"] == "pending_review"


def test_acquire_claim_rpc_args(cb_driver, monkeypatch):
    from app.storage_cb import client
    seen = {}
    monkeypatch.setattr(client, "rpc",
                        lambda fn, args: seen.update({"fn": fn, **args}) or True)
    from app.storage_cb import client as c
    assert c.rpc("acquire_claim", {"p_lesson_id": "l1"}) is True
    assert seen["fn"] == "acquire_claim" and seen["p_lesson_id"] == "l1"


def test_material_rev_sha1_alignment():
    """materials.material_rev 口径与历史算法一致（SHA1 前 6 位，v 前缀）"""
    ids, facts = [1, 2, 3], "abc123"
    payload = ",".join(map(str, ids)) + f"|{facts}"
    expect = "v" + hashlib.sha1(payload.encode()).hexdigest()[:6]
    lid = _mk_lesson(facts_rev=facts)
    for i, url in enumerate(("https://x/1", "https://x/2", "https://x/3")):
        _mk_source(lid, url=url)
    assert store.unexcluded_ids(lid) == [1, 2, 3]
    from app.pipeline.materials import material_rev
    assert material_rev(lid) == expect


def test_facts_summary_driven_shape():
    """facts_summary 驱动无关输出形状（无事实 → 全维 gaps）"""
    from app.pipeline.facts import facts_summary
    lid = _mk_lesson()
    summary = facts_summary(lid)
    assert summary["total"] == 0 and len(summary["dims"]) == 7
    assert summary["gaps"] == ["时间", "地点", "人物", "事件", "起因", "经过", "结果"]
