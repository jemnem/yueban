"""采集编排器测试（tasks 5.4）：mock 全部网络（search/zhida_brief）与覆盖度 Agent，
verify_references 走真实代码（内部 search 已被 mock）。真实 DB，断言落库行数与去重。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from fastapi.testclient import TestClient

from app.agents import roles
from app.db import SessionLocal
from app.main import app
from app.models import GenerationTask, Lesson, Source
from app.pipeline import acquisition_runner as runner
from app.tools import zhihu_client

client = TestClient(app)
TOPIC = "洋务运动"


@pytest.fixture(autouse=True)
def _stub_external(monkeypatch):
    """外部调用统一桩掉：事实抽取走 LLM、全网补检走知乎 API；测试只验证采集落库与工序。"""
    monkeypatch.setattr(roles, "extract_facts", lambda course, sources: {
        "dims": [{"dim": "时间", "facts": [
            {"text": "1861年起步", "track": "zhihu_ext", "source_idx": [1]},
        ]}]
    })
    monkeypatch.setattr(zhihu_client, "global_search", lambda query, count=20: [])
    monkeypatch.setattr(roles, "coverage_check", lambda needs, sources, *a, **k: [
        {"id": n.id, "verdict": "satisfied", "evidence": [], "missing_query": ""} for n in needs])


def _make_lesson(topic=TOPIC):
    with SessionLocal() as s:
        lesson = Lesson(topic=topic, status="draft", mode="open",
                        created_at="2026-01-01T00:00:00+00:00", updated_at="2026-01-01T00:00:00+00:00")
        s.add(lesson)
        s.commit()
        return lesson.id


def _item(i, url):
    return {"external_id": f"ext-{i}", "title": f"洋务运动史料{i}", "author": f"作者{i}", "url": url,
            "excerpt": f"洋务运动始于1861年的片段{i}", "voteup": 100, "authority_level": 4}


def _task(lesson_id, stage):
    with SessionLocal() as s:
        return s.query(GenerationTask).filter_by(lesson_id=lesson_id, stage=stage).one()


def _source_count(lesson_id):
    with SessionLocal() as s:
        return s.query(Source).filter_by(lesson_id=lesson_id).count()


def _report(lesson_id):
    with SessionLocal() as s:
        return s.get(Lesson, lesson_id).acquisition_json


U_A = "https://www.zhihu.com/question/1/answer/9?utm_source=wechat"   # 与去 utm 变体等价
U_B = "https://zhuanlan.zhihu.com/p/7"


def test_happy_path_and_dedupe(monkeypatch):
    lesson_id = _make_lesson()
    calls = []

    def fake_search(q, count=20):
        calls.append(q)
        return [_item(1, U_A), _item(2, U_B), _item(3, "https://www.zhihu.com/question/1/answer/9")]  # 第 3 条与第 1 条归一后重复

    def fake_brief(topic, needs, model="zhida-fast-1p5"):
        assert topic == TOPIC and model == "zhida-fast-1p5"
        return {"sections": {"dims_basic": "1861年起", "causation": "……"},
                "refs": [{"title": "洋务运动史料2", "url": f"{U_B}?utm_source=x"},  # 命中 B
                         {"title": "不存在的引用", "url": "https://zhuanlan.zhihu.com/p/99999"}],  # 未命中
                "raw": "x"}

    monkeypatch.setattr(zhihu_client, "search", fake_search)
    monkeypatch.setattr(zhihu_client, "zhida_brief", fake_brief)

    runner.run_acquisition(lesson_id, "fast")

    for stage in (300, 301, 302, 303, 305, 306, 307):  # 303=全网补检，307=自动覆盖度核查
        assert _task(lesson_id, stage).status == "done"
    assert _task(lesson_id, 301).output_json["degraded"] is False
    r = _report(lesson_id)
    assert r["brief_sections"] == {"dims_basic": "1861年起", "causation": "……"}
    assert [x["url"] for x in r["refs_verified"]] == [U_B]
    assert len(r["refs_unverified"]) == 1
    assert len(r["coverage"]) == 9 and all(c["verdict"] == "satisfied" for c in r["coverage"])
    assert r["auto_pruned"] == 0 and r["coverage_degraded"] is False
    assert r["supplement_log"] == [] and r["degraded"] is False
    # 入库：主检索 3 条去重后 2 行；不做覆盖度清理，素材全量保留
    assert _source_count(lesson_id) == 2
    # 重复采集第二次：URL 去重，行数恒定不翻倍
    runner.run_acquisition(lesson_id, "fast")
    assert _source_count(lesson_id) == 2
    assert _task(lesson_id, 300).output_json["saved"] == 0


def test_brief_failure_degrades(monkeypatch):
    lesson_id = _make_lesson()

    def boom(*a, **k):
        raise RuntimeError("直答超时")

    monkeypatch.setattr(zhihu_client, "search", lambda q, count=20: [_item(1, U_A), _item(2, U_B)])
    monkeypatch.setattr(zhihu_client, "zhida_brief", boom)

    runner.run_acquisition(lesson_id, "fast")

    t301 = _task(lesson_id, 301)
    assert t301.status == "done" and t301.output_json["degraded"] is True  # 降级不 fail
    r = _report(lesson_id)
    assert r["degraded"] is True and r["brief_sections"] == {} and r["refs_unverified"] == []
    assert len(r["coverage"]) == 9  # 纯检索路径同样自动核查覆盖度
    assert _source_count(lesson_id) == 2  # 素材全部保留（不做覆盖度清理）


def test_acquisition_runs_coverage_and_degrades_on_failure(monkeypatch):
    """采集自动跑覆盖度；覆盖度 LLM 失败只降级，不影响素材与事实抽取。"""
    lesson_id = _make_lesson()
    monkeypatch.setattr(zhihu_client, "search", lambda q, count=20: [_item(1, U_A), _item(2, U_B)])
    monkeypatch.setattr(zhihu_client, "zhida_brief",
                        lambda topic, needs, model="zhida-fast-1p5": {"sections": {}, "refs": [], "raw": ""})
    called = {"n": 0}

    def boom(*a, **k):
        called["n"] += 1
        raise RuntimeError("429 Too Many Requests")

    monkeypatch.setattr(roles, "coverage_check", boom)

    runner.run_acquisition(lesson_id, "fast")

    assert called["n"] == 1  # 自动调用一次，不重跑
    assert _source_count(lesson_id) == 2
    r = _report(lesson_id)
    assert r["coverage"] == [] and r["coverage_degraded"] is True
    assert _task(lesson_id, 305).status == "done"  # 事实抽取不受影响
    assert _task(lesson_id, 307).status == "failed"
    # 303 现在是「全网补检」工序，与覆盖度无关
    assert _task(lesson_id, 303).output_json["triggered"] is True


def test_global_search_fallback_when_zhihu_sources_insufficient(monkeypatch):
    """站内素材不足（条数<5 或总摘录<3000 字）→ 自动用全网搜索补一轮。"""
    lesson_id = _make_lesson()
    monkeypatch.setattr(zhihu_client, "search", lambda q, count=20: [_item(1, U_A)])
    monkeypatch.setattr(zhihu_client, "zhida_brief",
                        lambda topic, needs, model="zhida-fast-1p5": {"sections": {}, "refs": [], "raw": ""})
    queries: list[str] = []

    def fake_global(q, count=20):
        queries.append(q)
        return [_item(10 + i, f"https://www.example{i}.com/a") for i in range(5)]

    monkeypatch.setattr(zhihu_client, "global_search", fake_global)

    runner.run_acquisition(lesson_id, "fast")

    assert queries == [TOPIC]
    t303 = _task(lesson_id, 303)
    assert t303.status == "done" and t303.output_json["saved"] == 5
    assert _source_count(lesson_id) == 6  # 站内 1 + 全网 5
    ws = _report(lesson_id)["global_supplement"]
    assert ws["triggered"] is True and ws["saved"] == 5 and ws["total_after"] == 6
    assert _task(lesson_id, 305).status == "done"  # 事实抽取在合并后的池子上进行


def test_global_fallback_skipped_when_material_sufficient(monkeypatch):
    """站内已有 5 条且总摘录 >=3000 字 → 不触发全网补检。"""
    lesson_id = _make_lesson()

    def rich(i):
        d = _item(i, f"https://zhuanlan.zhihu.com/p/{i}")
        d["excerpt"] = "史" * 700  # 5*700=3500 字
        return d

    monkeypatch.setattr(zhihu_client, "search", lambda q, count=20: [rich(i) for i in range(5)])
    monkeypatch.setattr(zhihu_client, "zhida_brief",
                        lambda topic, needs, model="zhida-fast-1p5": {"sections": {}, "refs": [], "raw": ""})
    monkeypatch.setattr(zhihu_client, "global_search",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("不应触发全网补检")))

    runner.run_acquisition(lesson_id, "fast")

    assert _source_count(lesson_id) == 5
    assert _report(lesson_id)["global_supplement"] is None
    with SessionLocal() as s:
        assert s.query(GenerationTask).filter_by(lesson_id=lesson_id, stage=303).count() == 0


def _add_sources(lesson_id, count, excerpt):
    with SessionLocal() as s:
        for i in range(count):
            s.add(Source(lesson_id=lesson_id, url=f"https://zhuanlan.zhihu.com/p/{lesson_id}{i}",
                         title=f"素材{i}", excerpt=excerpt, authority_level=4))
        s.commit()


def test_workbench_disables_generation_when_material_still_insufficient():
    """条数够但内容总量不足（全网补检后仍 <3000 字）→ 四个产物生成按钮全禁用并提示。"""
    lesson_id = _make_lesson()
    _add_sources(lesson_id, 5, "短" * 100)  # 5 条 / 500 字

    data = client.get(f"/api/review/{lesson_id}/workbench").json()

    assert data["materials"]["count"] == 5 and data["materials"]["total_chars"] == 500
    assert data["materials"]["sufficient"] is False
    assert all(p["can_generate"] is False for p in data["products"])
    assert all("素材不足" in p["block_reason"] for p in data["products"])


def test_workbench_allows_generation_when_material_sufficient():
    lesson_id = _make_lesson()
    _add_sources(lesson_id, 5, "史" * 700)  # 5 条 / 3500 字

    data = client.get(f"/api/review/{lesson_id}/workbench").json()

    assert data["materials"]["sufficient"] is True
    assert all(p["can_generate"] is True for p in data["products"])


def test_fact_failure_degrades_and_can_retry(monkeypatch):
    """素材采集成功但事实抽取失败：采集不回退，工作台可单独重试事实抽取。"""
    lesson_id = _make_lesson()
    monkeypatch.setattr(zhihu_client, "search", lambda q, count=20: [_item(1, U_A)])
    monkeypatch.setattr(zhihu_client, "zhida_brief",
                        lambda topic, needs, model="zhida-fast-1p5": {"sections": {}, "refs": [], "raw": ""})
    monkeypatch.setattr(roles, "extract_facts",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("LLM 超时")))

    runner.run_acquisition(lesson_id, "fast")

    assert _task(lesson_id, 300).status == "done"
    assert _task(lesson_id, 305).status == "failed"
    assert _source_count(lesson_id) == 1 and _report(lesson_id) is not None  # 素材与采集报告不受影响

    # 独立重试：不重新检索，只从既有素材抽取
    monkeypatch.setattr(roles, "extract_facts", lambda course, sources: {
        "dims": [{"dim": "时间", "facts": [
            {"text": "1861年起步", "track": "zhihu_ext", "source_idx": [1]}]}]})
    assert client.post(f"/api/lessons/{lesson_id}/facts/extract").status_code == 202
    assert _task(lesson_id, 305).status == "done" and _task(lesson_id, 306).status == "done"
    with SessionLocal() as s:
        lesson = s.get(Lesson, lesson_id)
        assert lesson.facts_json["dims"][0]["facts"][0]["text"] == "1861年起步"
        assert lesson.facts_rev.startswith("f")


def test_fact_source_idx_zero_based_maps_to_source_id():
    """抽取提示词的素材序号是 0-based（[0]、[1]…），映射必须与之一致。"""
    from app.pipeline.facts import _normalize

    dims = _normalize(
        [{"dim": "时间", "facts": [{"text": "1861年起步", "source_idx": [0, 1, 9]}]}],
        [{"id": 101}, {"id": 202}],
    )
    assert dims[0]["facts"][0]["refs"] == [101, 202]


def test_quota_exceeded_fails_stage_300(monkeypatch):
    lesson_id = _make_lesson()

    def boom(q, count=20):
        raise zhihu_client.QuotaExceeded("额度已用尽")

    monkeypatch.setattr(zhihu_client, "search", boom)

    runner.run_acquisition(lesson_id, "fast")

    assert _task(lesson_id, 300).status == "failed"
    assert "额度" in _task(lesson_id, 300).error
    with SessionLocal() as s:
        assert s.query(GenerationTask).filter_by(lesson_id=lesson_id).filter(GenerationTask.stage >= 301).count() == 0
    assert _source_count(lesson_id) == 0 and _report(lesson_id) is None


def test_api_acquire_routes(monkeypatch):
    lesson_id = _make_lesson()
    assert client.post(f"/api/lessons/{lesson_id}/acquire", json={"model": "deep"}).status_code == 400
    assert client.post("/api/lessons/nonexistent/acquire", json={}).status_code == 404
    assert client.get("/api/lessons/nonexistent/acquire").status_code == 404

    monkeypatch.setattr(zhihu_client, "search", lambda q, count=20: [_item(1, U_A)])
    monkeypatch.setattr(zhihu_client, "zhida_brief",
                        lambda topic, needs, model="zhida-fast-1p5": {"sections": {"dims_basic": "x"}, "refs": [], "raw": ""})

    resp = client.post(f"/api/lessons/{lesson_id}/acquire", json={})  # 默认 fast；BackgroundTasks 同步执行
    assert resp.status_code == 202 and resp.json() == {"accepted": True}

    data = client.get(f"/api/lessons/{lesson_id}/acquire").json()
    assert [x["stage"] for x in data["stages"]] == [300, 301, 302, 303, 305, 306, 307]
    assert all(x["status"] == "done" for x in data["stages"])
    assert data["brief"] == {"dims_basic": "x"}
    assert len(data["coverage"]) == 9 and data["refs_unverified"] == []
    assert data["dims_basic_missing"] is False and data["degraded"] is False
    assert data["candidates_count"] == 1


def _db_sources(lesson_id, n=2):
    """直接落库素材行，返回 id 列表"""
    ids = []
    with SessionLocal() as s:
        for i in range(n):
            src = Source(lesson_id=lesson_id, external_id=f"ext-{i}", url=f"https://zhuanlan.zhihu.com/p/9{i}",
                         author=f"作者{i}", title=f"洋务运动史料{i}", excerpt=f"洋务运动片段{i}", voteup=10,
                         authority_level=4, content_hash=f"h{i}", fetched_at="2026-01-01T00:00:00+00:00")
            s.add(src)
            s.flush()
            ids.append(src.id)
        s.commit()
    return ids


def test_recheck_updates_coverage(monkeypatch):
    """spec 7.2：剔除一条素材后重新核查 → 1 次 LLM 调用，仅更新 coverage/dims_basic_missing，evidence 映射行 id"""
    lesson_id = _make_lesson()
    ids = _db_sources(lesson_id, 2)
    with SessionLocal() as s:  # 老师剔除第 2 条
        s.get(Source, ids[1]).excluded = True
        s.commit()
        lesson = s.get(Lesson, lesson_id)
        lesson.acquisition_json = {"brief_sections": {"dims_basic": "旧综述"}, "coverage": [],
                                   "degraded": True, "dims_basic_missing": True}
        s.commit()

    calls = {"n": 0}

    def fake_check(needs, sources, topic=""):
        calls["n"] += 1
        out = []
        for n in needs:
            if n.id == "factions":  # 剔除后该清单项转缺失
                out.append({"id": n.id, "verdict": "missing", "evidence": [], "missing_query": ""})
            else:
                out.append({"id": n.id, "verdict": "satisfied", "evidence": [0], "missing_query": ""})
        return out

    monkeypatch.setattr(roles, "coverage_check", fake_check)

    resp = client.post(f"/api/lessons/{lesson_id}/acquire/recheck")
    assert resp.status_code == 200
    data = resp.json()
    assert calls["n"] == 1  # 1 次 LLM 调用
    assert data["brief"] == {"dims_basic": "旧综述"} and data["degraded"] is True  # 其余字段不动
    assert len(data["coverage"]) == 9
    assert [c for c in data["coverage"] if c["id"] == "factions"][0]["verdict"] == "missing"
    assert all(c["evidence"] == [ids[0]] for c in data["coverage"] if c["verdict"] == "satisfied")
    assert data["dims_basic_missing"] is False  # 随核查结果联动
    r = _report(lesson_id)
    assert [c["verdict"] for c in r["coverage"]] == [c["verdict"] for c in data["coverage"]]


def test_recheck_guards(monkeypatch):
    lesson_id = _make_lesson()
    assert client.post("/api/lessons/nonexistent/acquire/recheck").status_code == 404
    ids = _db_sources(lesson_id, 1)
    with SessionLocal() as s:  # 全部被剔除 → 无可用水素材
        s.get(Source, ids[0]).excluded = True
        s.commit()
    resp = client.post(f"/api/lessons/{lesson_id}/acquire/recheck")
    assert resp.status_code == 400 and "无可用水素材" in resp.json()["detail"]


def test_generate_default_uses_all_unexcluded(monkeypatch):
    """spec 7.2 直接生成：generate 不传 source_ids → runner 以 None（全部未剔除）受理"""
    lesson_id = _make_lesson()
    ids = _db_sources(lesson_id, 2)
    with SessionLocal() as s:
        s.get(Source, ids[1]).excluded = True
        s.commit()
    captured = {}
    monkeypatch.setattr("app.api.lessons.run_pipeline",
                        lambda lid, sf=None: captured.update(lesson=lid, sf=sf))
    resp = client.post(f"/api/lessons/{lesson_id}/generate", json={})
    assert resp.status_code == 202 and resp.json()["accepted"] is True
    assert captured == {"lesson": lesson_id, "sf": None}


def test_generate_default_no_sources_400():
    """缺省生成无可用水素材 → 400，且课件未被误置 generating"""
    lesson_id = _make_lesson()
    resp = client.post(f"/api/lessons/{lesson_id}/generate")
    assert resp.status_code == 400 and "无可用水素材" in resp.json()["detail"]
    with SessionLocal() as s:
        assert s.get(Lesson, lesson_id).status == "draft"
