"""run_pipeline 全链路工序级集成测试：mock 全部 LLM 调用，走真实 DB + 真实代码守卫。
素材直接落库后以 source_filter 勾选传入（runner 无网络依赖，无自动检索路径）。
mock 点：app.agents.roles 的角色函数。
build_lesson / language_check / audit_kg / filter_by_era / is_low_authority_ext 保持真实。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from app.agents import roles
from app.db import SessionLocal
from app.models import GenerationTask, Lesson, Source
from app.pipeline import runner
from app.pipeline.checks import build_lesson

TOPIC = "洋务运动"


def _draft_json(lesson_id, product="content"):
    """spec: product-review-gate——产物在草稿表，测试从 ContentDraft 读最新草稿"""
    from app.models import ContentDraft
    with SessionLocal() as s:
        d = (s.query(ContentDraft).filter_by(lesson_id=lesson_id, product=product)
             .order_by(ContentDraft.id.desc()).first())
        return d.draft_json


def _make_lesson(status="draft", mode="open"):
    with SessionLocal() as s:
        lesson = Lesson(topic=TOPIC, status=status, mode=mode,
                        created_at="2026-01-01T00:00:00+00:00", updated_at="2026-01-01T00:00:00+00:00")
        s.add(lesson)
        s.commit()
        return lesson.id


def _make_sources(lesson_id, n=6, authority=4):
    """直接落库素材行，返回 id 列表（供勾选 source_filter）"""
    ids = []
    with SessionLocal() as s:
        for i in range(n):
            src = Source(lesson_id=lesson_id, external_id=f"ext-{i}",
                         url=f"https://www.zhihu.com/q/{i}", author=f"作者{i}",
                         title=f"洋务运动史料{i}", excerpt=f"洋务运动始于1861年的史料片段{i}",
                         voteup=100 + i, authority_level=authority, content_hash=f"h{i}",
                         fetched_at="2026-01-01T00:00:00+00:00")
            s.add(src)
            s.flush()
            ids.append(src.id)
        s.commit()
    return ids


def _task(s, lesson_id, stage):
    return s.query(GenerationTask).filter_by(lesson_id=lesson_id, stage=stage).one()


def _facts(all_idx_zero=False):
    """7 维度各 1-2 条 fact，source_idx 指向权威>=3 的素材时才能过 Stage 10"""
    def idx(i):
        return [0] if all_idx_zero else [i]

    return {
        "dims": [
            {"dim": "时间", "facts": [{"text": "洋务运动起于1861年", "track": "zhihu_ext", "source_idx": idx(0)},
                                      {"text": "江南制造总局1865年建成", "track": "zhihu_ext", "source_idx": idx(1)}]},
            {"dim": "地点", "facts": [{"text": "安庆内军械所设在安庆", "track": "zhihu_ext", "source_idx": idx(0)}]},
            {"dim": "人物", "facts": [{"text": "李鸿章主持江南制造总局", "track": "zhihu_ext", "source_idx": idx(1)}]},
            {"dim": "事件", "facts": [{"text": "轮船招商局1872年成立", "track": "zhihu_ext", "source_idx": idx(0)},
                                      {"text": "福州船政局1866年创办", "track": "zhihu_ext", "source_idx": idx(2)}]},
            {"dim": "起因", "facts": [{"text": "清廷财政拮据，绿营武备废弛已数十年", "track": "zhihu_ext", "source_idx": idx(0)},
                                      {"text": "1861年总理衙门设立成为直接起点", "track": "zhihu_ext", "source_idx": idx(1)}]},
            {"dim": "经过", "facts": [{"text": "1865年江南制造总局创办开启军用工业阶段", "track": "zhihu_ext", "source_idx": idx(2)}]},
            {"dim": "结果", "facts": [{"text": "北洋水师1888年成军时吨位居亚洲第一", "track": "zhihu_ext", "source_idx": idx(0)},
                                      {"text": "甲午战败后洋务事业于1895年基本终止", "track": "zhihu_ext", "source_idx": idx(1)}]},
        ]
    }


def _theme(topic, outline, ids):
    return "default"


@pytest.fixture
def happy_mocks(monkeypatch):
    """全绿路径公共 mock：所有角色函数（无网络依赖），返回调用记录便于断言"""
    calls = {"extract_facts": 0}

    def fake_extract_facts(course, sources):
        calls["extract_facts"] += 1
        return _facts()

    monkeypatch.setattr(roles, "source_audit", lambda course, sources: ([], []))
    monkeypatch.setattr(roles, "extract_facts", fake_extract_facts)
    monkeypatch.setattr(roles, "extract_kg", lambda course, sources: {
        "entities": [{"name": "李鸿章", "type": "person"}],
        "triples": [{"s": "李鸿章", "p": "创办", "o": "江南制造总局", "source_idx": [0]}],
    })
    monkeypatch.setattr(roles, "fact_check", lambda course, dims, kg=None: [])
    monkeypatch.setattr(roles, "cluster_viewpoints", lambda course, sources: [{"view": f"观点{i}", "source_idx": [0]} for i in range(3)])
    monkeypatch.setattr(roles, "theme_pick", _theme)
    monkeypatch.setattr(roles, "suitability_check", lambda *a, **k: None)
    return calls


def test_build_lesson_narrative_empty_compat():
    """抽取未命中叙事维度但总数达标（runner 阈值在别处把关）→ 事件屏无 narrative 键"""
    dims = [d for d in _facts()["dims"] if d["dim"] in ("时间", "地点", "人物", "事件")]
    content = build_lesson(TOPIC, {}, dims, "default", [{}, {}, {}])
    assert [sec["dim"] for sec in content["sections"]] == ["时间", "地点", "人物", "事件"]
    assert all("narrative" not in sec for sec in content["sections"])
    assert "questions" not in content


def test_build_lesson_no_figure_event_narrative_only():
    """去图形 + 事件纯叙事屏：section 无 figure 键；事件 fact=[]，叙事三维进 narrative"""
    dims = _facts()["dims"]
    content = build_lesson(TOPIC, {}, dims, "default", [{}, {}, {}])
    assert all("figure" not in sec for sec in content["sections"])
    event = next(s for s in content["sections"] if s["dim"] == "事件")
    assert event["fact"] == []
    assert event["caption"] == "事件始末"
    assert [g["dim"] for g in event["narrative"]] == ["起因", "经过", "结果"]
    for sec in content["sections"]:
        if sec["dim"] != "事件":
            assert sec["fact"] and sec["caption"] == sec["dim"] + "示意"


def test_pipeline_happy_path(happy_mocks):
    lesson_id = _make_lesson()
    ids = _make_sources(lesson_id, n=6)
    runner.run_pipeline(lesson_id, source_filter=ids)
    with SessionLocal() as s:
        lesson = s.get(Lesson, lesson_id)
        assert lesson.status == "pending_review"
        content = _draft_json(lesson_id)
        assert content and len(content["sections"]) == 4
        # 成屏 4 屏：时间/地点/人物/事件（叙事三维折叠进事件屏 narrative，不独立成屏）
        assert [sec["dim"] for sec in content["sections"]] == \
            ["时间", "地点", "人物", "事件"]
        assert [sec["no"] for sec in content["sections"]] == ["01", "02", "03", "04"]
        event_sec = next(s for s in content["sections"] if s["dim"] == "事件")
        assert [g["dim"] for g in event_sec["narrative"]] == ["起因", "经过", "结果"]
        assert event_sec["narrative"][0]["facts"][0]["text"] == "清廷财政拮据，绿营武备废弛已数十年"
        for other in content["sections"]:
            if other["dim"] != "事件":
                assert "narrative" not in other
        assert "questions" not in content
        assert content["theme"] == "default"
        for stage in (0, 1, 2, 3, 4, 5, 6, 8, 9, 10):
            t = _task(s, lesson_id, stage)
            assert t.status == "done", f"stage {stage} not done: {t.error}"
        t1 = _task(s, lesson_id, 1)
        assert t1.output_json["count"] == 6
        assert t1.output_json["mode"] == "teacher_picked"


def test_pipeline_skip_source_audit_keeps_sources(happy_mocks, monkeypatch):
    """导读重新生成：audit_sources=False 时不跑素材审核、不删除素材（素材版本保持稳定）"""
    lesson_id = _make_lesson()
    ids = _make_sources(lesson_id, n=6)
    called = []
    monkeypatch.setattr(roles, "source_audit",
                        lambda course, sources: called.append(1) or ([0], ["不合规"]))
    runner.run_pipeline(lesson_id, source_filter=ids, audit_sources=False)
    with SessionLocal() as s:
        assert s.query(Source).filter_by(lesson_id=lesson_id).count() == 6
        assert _task(s, lesson_id, 2).output_json["skipped"] is True
    assert called == []


def test_pipeline_single_source_ready(monkeypatch):
    """勾 1 条素材 + 4 维度抽取成功 → ready（≥1 即可生成，无 5 条门槛）"""
    lesson_id = _make_lesson()
    ids = _make_sources(lesson_id, n=1)
    # 1 条素材时快照只有 1 行，source_idx 必须全部指向 [0]
    monkeypatch.setattr(roles, "source_audit", lambda *a, **k: ([], []))
    monkeypatch.setattr(roles, "extract_facts", lambda *a, **k: _facts(all_idx_zero=True))
    monkeypatch.setattr(roles, "extract_kg", lambda *a, **k: {"entities": [], "triples": []})
    monkeypatch.setattr(roles, "fact_check", lambda *a, **k: [])
    monkeypatch.setattr(roles, "cluster_viewpoints", lambda *a, **k: [{"view": "x", "source_idx": [0]}] * 3)
    monkeypatch.setattr(roles, "theme_pick", _theme)
    monkeypatch.setattr(roles, "suitability_check", lambda *a, **k: None)

    runner.run_pipeline(lesson_id, source_filter=ids)
    with SessionLocal() as s:
        assert s.get(Lesson, lesson_id).status == "pending_review"


def test_pipeline_suitability_gate_fail_closed(monkeypatch):
    lesson_id = _make_lesson()
    ids = _make_sources(lesson_id)
    # 适宜性审核拒绝 → fail closed（三问屏移除后无自愈重问）
    monkeypatch.setattr(roles, "source_audit", lambda *a, **k: ([], []))
    monkeypatch.setattr(roles, "extract_facts", lambda *a, **k: _facts())
    monkeypatch.setattr(roles, "extract_kg", lambda *a, **k: {"entities": [], "triples": []})
    monkeypatch.setattr(roles, "fact_check", lambda *a, **k: [])
    monkeypatch.setattr(roles, "cluster_viewpoints", lambda *a, **k: [{"view": "x", "source_idx": [0]}] * 3)
    monkeypatch.setattr(roles, "theme_pick", _theme)

    def always_reject(*a, **k):
        raise roles.ReviewRejected("适宜性审核", ["美化侵略内容"])

    monkeypatch.setattr(roles, "suitability_check", always_reject)

    runner.run_pipeline(lesson_id, source_filter=ids)
    with SessionLocal() as s:
        assert s.get(Lesson, lesson_id).status == "failed"
        t9 = _task(s, lesson_id, 9)
        assert t9.status == "failed"
        assert "适宜性审核" in t9.error


def test_pipeline_low_authority_e2e_drop(monkeypatch):
    """P0-1 防幻觉闸门集成行为：素材全部权威 2，zhihu_ext 事实引用低权威 → Stage 10 全部丢弃 → failed"""
    lesson_id = _make_lesson()
    ids = _make_sources(lesson_id, authority=2)
    monkeypatch.setattr(roles, "source_audit", lambda *a, **k: ([], []))
    monkeypatch.setattr(roles, "extract_facts", lambda *a, **k: _facts())
    monkeypatch.setattr(roles, "extract_kg", lambda *a, **k: {"entities": [], "triples": []})
    monkeypatch.setattr(roles, "fact_check", lambda *a, **k: [])
    monkeypatch.setattr(roles, "cluster_viewpoints", lambda *a, **k: [{"view": "x", "source_idx": [0]}] * 3)
    monkeypatch.setattr(roles, "theme_pick", _theme)
    monkeypatch.setattr(roles, "suitability_check", lambda *a, **k: None)

    runner.run_pipeline(lesson_id, source_filter=ids)
    with SessionLocal() as s:
        assert s.get(Lesson, lesson_id).status == "failed"
        t10 = _task(s, lesson_id, 10)
        assert t10.status == "failed"
        assert "权威过滤后维度不足" in t10.error


def test_pipeline_insufficient_dimensions(monkeypatch):
    """勾 2 条素材 + 抽取只出 2 个维度 → Stage 5 维度不足 fail（剔除后无自检补搜）"""
    lesson_id = _make_lesson()
    ids = _make_sources(lesson_id, n=2)
    monkeypatch.setattr(roles, "source_audit", lambda *a, **k: ([], []))
    monkeypatch.setattr(roles, "extract_facts",
                        lambda *a, **k: {"dims": _facts()["dims"][:2]})
    monkeypatch.setattr(roles, "extract_kg", lambda *a, **k: {"entities": [], "triples": []})
    monkeypatch.setattr(roles, "fact_check", lambda *a, **k: [])

    runner.run_pipeline(lesson_id, source_filter=ids)
    with SessionLocal() as s:
        assert s.get(Lesson, lesson_id).status == "failed"
        t5 = _task(s, lesson_id, 5)
        assert t5.status == "failed"
        assert "维度不足" in t5.error


def test_pipeline_narrative_dims_insufficient(monkeypatch):
    """叙事三维（起因/经过/结果）只命中 1 → Stage 5 fail，错误信息列出缺失维度"""
    lesson_id = _make_lesson()
    ids = _make_sources(lesson_id)
    monkeypatch.setattr(roles, "source_audit", lambda *a, **k: ([], []))
    # 基础四维 + 起因 = 5 维（叙事命中 1，总数 5 亦不达标）
    monkeypatch.setattr(roles, "extract_facts",
                        lambda *a, **k: {"dims": _facts()["dims"][:5]})
    monkeypatch.setattr(roles, "extract_kg", lambda *a, **k: {"entities": [], "triples": []})
    monkeypatch.setattr(roles, "fact_check", lambda *a, **k: [])

    runner.run_pipeline(lesson_id, source_filter=ids)
    with SessionLocal() as s:
        assert s.get(Lesson, lesson_id).status == "failed"
        t5 = _task(s, lesson_id, 5)
        assert t5.status == "failed"
        assert "维度不足" in t5.error
        assert "经过" in t5.error and "结果" in t5.error


def test_pipeline_total_dims_below_6_fail(monkeypatch):
    """仅基础四维命中（旧 4 维情况）→ Stage 5 fail（阈值 总数>=6 且叙事>=2）"""
    lesson_id = _make_lesson()
    ids = _make_sources(lesson_id)
    monkeypatch.setattr(roles, "source_audit", lambda *a, **k: ([], []))
    monkeypatch.setattr(roles, "extract_facts",
                        lambda *a, **k: {"dims": _facts()["dims"][:4]})
    monkeypatch.setattr(roles, "extract_kg", lambda *a, **k: {"entities": [], "triples": []})
    monkeypatch.setattr(roles, "fact_check", lambda *a, **k: [])

    runner.run_pipeline(lesson_id, source_filter=ids)
    with SessionLocal() as s:
        assert s.get(Lesson, lesson_id).status == "failed"
        t5 = _task(s, lesson_id, 5)
        assert t5.status == "failed"
        assert "维度不足" in t5.error
        assert "起因" in t5.error


def test_pipeline_missing_dims_self_heal(monkeypatch):
    """首次抽取缺 经过/结果（5 维）→ 自愈补抽命中 → ready 且 7 屏"""
    lesson_id = _make_lesson()
    ids = _make_sources(lesson_id)
    calls = {"n": 0}

    def flaky_extract(course, sources):
        calls["n"] += 1
        if calls["n"] == 1:
            return {"dims": _facts()["dims"][:5]}  # 缺 经过/结果
        return _facts()

    monkeypatch.setattr(roles, "source_audit", lambda *a, **k: ([], []))
    monkeypatch.setattr(roles, "extract_facts", flaky_extract)
    monkeypatch.setattr(roles, "extract_kg", lambda *a, **k: {"entities": [], "triples": []})
    monkeypatch.setattr(roles, "fact_check", lambda *a, **k: [])
    monkeypatch.setattr(roles, "cluster_viewpoints", lambda *a, **k: [{"view": "x", "source_idx": [0]}] * 3)
    monkeypatch.setattr(roles, "theme_pick", _theme)
    monkeypatch.setattr(roles, "suitability_check", lambda *a, **k: None)

    runner.run_pipeline(lesson_id, source_filter=ids)
    assert calls["n"] == 2  # 首抽 + 1 次补抽即补齐
    with SessionLocal() as s:
        lesson = s.get(Lesson, lesson_id)
        assert lesson.status == "pending_review"
        assert [sec["dim"] for sec in _draft_json(lesson_id)["sections"]] == \
            ["时间", "地点", "人物", "事件"]


def test_pipeline_stage1_no_sources_fail(monkeypatch):
    """勾选 ID 全部不存在 → Stage 1 空素材 fail closed"""
    lesson_id = _make_lesson()
    runner.run_pipeline(lesson_id, source_filter=[99999])
    with SessionLocal() as s:
        assert s.get(Lesson, lesson_id).status == "failed"
        t1 = _task(s, lesson_id, 1)
        assert t1.status == "failed"
        assert "请至少勾选" in t1.error


def test_pipeline_default_uses_all_unexcluded(happy_mocks):
    """spec 7.2 直接生成：source_filter=None 缺省 → 全部未剔除素材，剔除素材不进流水线"""
    lesson_id = _make_lesson()
    ids = _make_sources(lesson_id, n=6)
    with SessionLocal() as s:
        s.get(Source, ids[0]).excluded = True
        s.commit()
    runner.run_pipeline(lesson_id, source_filter=None)
    with SessionLocal() as s:
        assert s.get(Lesson, lesson_id).status == "pending_review"
        t1 = _task(s, lesson_id, 1)
        assert t1.output_json["count"] == 5 and t1.output_json["mode"] == "all_unexcluded"


def test_pipeline_default_no_unexcluded_fail():
    """缺省路径无可用水素材（全部剔除/未采集）→ Stage 1 fail closed"""
    lesson_id = _make_lesson()
    runner.run_pipeline(lesson_id, source_filter=None)
    with SessionLocal() as s:
        assert s.get(Lesson, lesson_id).status == "failed"
        t1 = _task(s, lesson_id, 1)
        assert t1.status == "failed" and "无可用水素材" in t1.error


def test_pipeline_explicit_pick_excluded_source_fail(happy_mocks):
    """显式勾选剔除素材 → 同样不进流水线（剔除=全面退出）"""
    lesson_id = _make_lesson()
    ids = _make_sources(lesson_id, n=2)
    with SessionLocal() as s:
        s.get(Source, ids[0]).excluded = True
        s.commit()
    runner.run_pipeline(lesson_id, source_filter=[ids[0]])
    with SessionLocal() as s:
        assert s.get(Lesson, lesson_id).status == "failed"
        assert "请至少勾选" in _task(s, lesson_id, 1).error


def test_pipeline_stage3_retry_then_success(monkeypatch, happy_mocks):
    """首次 LLM 调用抛异常、二次成功 → 最终 ready 且 stage 3 retried == 1"""
    lesson_id = _make_lesson()
    ids = _make_sources(lesson_id)
    calls = {"n": 0}

    def flaky_extract(course, sources):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("LLM 瞬时超时")
        return _facts()

    # happy_mocks 已 setattr 过一次；再 setattr 会在 teardown 恢复到上一层的 mock，无泄漏
    monkeypatch.setattr(roles, "extract_facts", flaky_extract)
    happy_mocks["extract_facts"] = 0  # 弃用 fixture 计数，避免误读

    runner.run_pipeline(lesson_id, source_filter=ids)
    assert calls["n"] == 2
    with SessionLocal() as s:
        assert s.get(Lesson, lesson_id).status == "pending_review"
        t3 = _task(s, lesson_id, 3)
        assert t3.status == "done"
        assert t3.retried == 1


def test_theme_pick_passthrough(monkeypatch):
    """theme_pick 参数透传：topic/outline/主题库原样进 select_theme，LLM 输出经 chat_json 解析"""
    from app.design import theme_selection

    seen = {}

    def fake_select(topic, outline, themes, llm):
        seen.update(topic=topic, outline=outline, ids=[t["id"] for t in themes])
        return llm('{"prompt": "ignored"}')

    monkeypatch.setattr(theme_selection, "select_theme", fake_select)
    monkeypatch.setattr(roles, "chat_json", lambda agent, prompt, **k: {"theme_id": "tang"})
    assert roles.theme_pick("虎门销烟", ["林则徐禁烟"], ["default", "tang"]) == "tang"
    assert seen == {"topic": "虎门销烟", "outline": "林则徐禁烟", "ids": ["default", "tang"]}
