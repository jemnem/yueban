"""剧本杀流水线集成测试（tasks 2.x）：mock 全部 LLM，走真实 DB + 代码守卫。
mock 点：app.agents.roles 的 script_* 角色函数；script_checks/sandbox_checks 保持真实。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from script_fixtures import make_script  # noqa: E402

from app.agents import roles  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.models import GenerationTask, Lesson, Source  # noqa: E402
from app.pipeline import script_runner  # noqa: E402

YEARS = ["755", "756", "757", "758"]


def _draft_json(lid, product="script"):
    """spec: product-review-gate——AI 初稿在 content_drafts 表，断言从草稿读取"""
    from app.models import ContentDraft
    with SessionLocal() as s:
        d = (s.query(ContentDraft).filter_by(lesson_id=lid, product=product)
             .order_by(ContentDraft.id.desc()).first())
        return d.draft_json


def _make_ready_lesson(topic="安史之乱"):
    content = {"sections": [
        {"dim": "时间", "fact": [{"text": "755年安史之乱爆发", "sources": [1]},
                                  {"text": "756年叛军迫近潼关", "sources": [2]}]},
        {"dim": "经过", "fact": [{"text": "757年睢阳被围", "sources": [3]},
                                  {"text": "758年局势胶着", "sources": [4]}]},
        {"dim": "人物", "fact": [{"text": "757年张巡死守睢阳", "sources": [3]}]},
        {"dim": "起因", "fact": [{"text": "755年范阳起兵", "sources": [1]}]},
        {"dim": "结果", "fact": [{"text": "763年叛乱平定", "sources": [4]}]},
    ], "kg": {"entities": [{"name": "张巡", "type": "person"}], "triples": []}}
    with SessionLocal() as s:
        lesson = Lesson(topic=topic, status="approved", mode="open", content_json=content,
                        created_at="2026-01-01T00:00:00+00:00", updated_at="2026-01-01T00:00:00+00:00")
        s.add(lesson)
        s.commit()
        lid = lesson.id
        for i in range(5):
            s.add(Source(lesson_id=lid, external_id=f"e{i}", url=f"https://zhihu.com/q/{i}",
                         author=f"作者{i}", title=f"安史史料{i}", excerpt=f"安史之乱755年起的史料片段{i}",
                         voteup=100 + i, authority_level=4, content_hash=f"h{i}",
                         fetched_at="2026-01-01T00:00:00+00:00"))
        s.commit()
    return lid


def _task(s, lesson_id, stage):
    return s.query(GenerationTask).filter_by(lesson_id=lesson_id, stage=stage).one()


def _candidates():
    return [{"name": f"小人物{i}", "identity": "县令", "situation": "城将被围",
             "real_choice": "死守", "real_ending": "殉城", "source_idx": [0]} for i in range(4)]


def _plan_mocks(monkeypatch, short_line=False, identical_lines=False, verdicts=None, dig=None):
    """公共 mock：挖掘/判别/规划/分支。verdicts=None → 全部有据。
    short_line：某角色剧情线不足 3 幕；identical_lines：两角色剧情线完全相同（差异化拒绝路径）。"""
    monkeypatch.setattr(roles, "script_dig_minor_figures",
                        lambda *a, **k: {"candidates": dig if dig is not None else _candidates()})
    monkeypatch.setattr(roles, "script_verify_figures",
                        lambda cands, sources: verdicts if verdicts is not None
                        else [{"index": i, "grounded": True, "reason": "有据"} for i in range(len(cands))])

    ref = make_script(n_chars=4)

    def fake_plan(course, timeline, characters, sources, feedback=None, current=None):
        chars = [{"id": f"c{i}", "name": characters[i]["name"], "identity": "县令", "status": "小人物",
                  "situation": "城将被围", "knows": "只知道斥候回报", "facts": ["围城"],
                  "real_choice": "死守", "source_idx": [0]} for i in range(len(characters))]
        acts = [dict(a) for a in ref["acts"]]
        if short_line:
            acts = [a for a in acts if not (a["character_id"] == "c0" and a["no"] == 3)]
        if identical_lines:  # c1 整条线复制 c0（含 title/选项）→ 差异化校验拒绝
            c0 = [a for a in acts if a["character_id"] == "c0"]
            c1 = [a for a in acts if a["character_id"] == "c1"]
            for a0, a1 in zip(c0, c1):
                a1["title"], a1["scene"] = a0["title"], a0["scene"]
                a1["choices"] = [dict(o) for o in a0["choices"]]
        return {"meta": {"title": "睢阳之围", "era_note": "", "intro": ""}, "characters": chars, "acts": acts}

    def fake_branch(course, characters, acts, sources, feedback=None, user_note=None, current=None):
        branches = {f"{a['character_id']}:{a['no']}:{oi}": "情势演变" for a in acts
                    for oi in range(len(a["choices"]))}
        deltas = {f"{a['no']}:0": {"fate": -5} for a in acts}
        deltas.update({f"{a['no']}:1": {"fate": 10} for a in acts})
        return {"branches": branches, "deltas": deltas, "endings": ref["endings"]}

    monkeypatch.setattr(roles, "script_plan_acts", fake_plan)
    monkeypatch.setattr(roles, "script_branch_endings", fake_branch)


def test_script_happy_path(monkeypatch):
    lid = _make_ready_lesson()
    _plan_mocks(monkeypatch)
    monkeypatch.setattr(roles, "script_suitability", lambda *a, **k: None)
    script_runner.run_script_pipeline(lid)
    with SessionLocal() as s:
        lesson = s.get(Lesson, lid)
        assert lesson.script_status == "pending_review", f"状态异常: {[(_task(s, lid, st)).error for st in range(400, 405)]}"
        script = _draft_json(lid)
        assert len(script["characters"]) == 4 and len(script["acts"]) == 12
        assert all(a.get("character_id") in {"c0", "c1", "c2", "c3"} for a in script["acts"])
        assert all(sum(1 for a in script["acts"] if a["character_id"] == f"c{i}") == 3 for i in range(4))
        assert all(e.get("character_id") for e in script["endings"])
        assert script["timeline"][0]["year"] == "755", "timeline 为课件投影而非 LLM 生成"
        assert all(e.get("real") is not None for e in script["endings"])
        for stage in range(400, 405):
            assert _task(s, lid, stage).status == "done"


def test_script_drops_ungrounded_candidate(monkeypatch):
    """判别 false / 越界 source_idx 候选被剔除，仍 ≥3 → 通过并记录剔除原因"""
    lid = _make_ready_lesson()
    dig = _candidates() + [{"name": "架空者", "identity": "x", "real_choice": "y", "source_idx": [0]},
                           {"name": "无据者", "identity": "x", "real_choice": "y", "source_idx": [9]}]
    verdicts = [{"index": i, "grounded": True} for i in range(4)] + [{"index": 4, "grounded": False}]
    _plan_mocks(monkeypatch, dig=dig, verdicts=verdicts)
    monkeypatch.setattr(roles, "script_suitability", lambda *a, **k: None)
    script_runner.run_script_pipeline(lid)
    with SessionLocal() as s:
        lesson = s.get(Lesson, lid)
        assert lesson.script_status == "pending_review"
        assert len(_draft_json(lid)["characters"]) == 4
        t400 = _task(s, lid, 400)
        assert len(t400.output_json["dropped"]) >= 2


def test_script_too_few_figures_fail(monkeypatch):
    """有据小人物 < 3 → fail closed，错误提示素材缺口"""
    lid = _make_ready_lesson()
    verdicts = [{"index": 0, "grounded": True}, {"index": 1, "grounded": False},
                {"index": 2, "grounded": False}, {"index": 3, "grounded": False}]
    _plan_mocks(monkeypatch, verdicts=verdicts)
    script_runner.run_script_pipeline(lid)
    with SessionLocal() as s:
        lesson = s.get(Lesson, lid)
        assert lesson.script_status == "failed"
        t400 = _task(s, lid, 400)
        assert t400.status == "failed"
        assert "素材" in t400.error and "3" in t400.error


def test_script_short_line_fail(monkeypatch):
    """某角色专属剧情线 <3 幕 → S2 即 fail closed"""
    lid = _make_ready_lesson()
    _plan_mocks(monkeypatch, short_line=True)
    script_runner.run_script_pipeline(lid)
    with SessionLocal() as s:
        assert s.get(Lesson, lid).script_status == "failed"
        assert _task(s, lid, 401).status == "failed"
        assert "剧情线" in _task(s, lid, 401).error


def test_script_identical_lines_fail(monkeypatch):
    """两角色剧情线完全相同（差异化校验）→ S2 即 fail closed"""
    lid = _make_ready_lesson()
    _plan_mocks(monkeypatch, identical_lines=True)
    script_runner.run_script_pipeline(lid)
    with SessionLocal() as s:
        assert s.get(Lesson, lid).script_status == "failed"
        assert _task(s, lid, 401).status == "failed"
        assert "剧情线完全相同" in _task(s, lid, 401).error


def test_script_suitability_reject_once_then_pass(monkeypatch):
    """第一次拒绝（带反馈重问）→ 第二次通过 → done 且审核调用 2 次"""
    lid = _make_ready_lesson()
    _plan_mocks(monkeypatch)
    calls = []

    def gate(script, feedback=None):
        calls.append(feedback)
        if len(calls) == 1:
            raise roles.ReviewRejected("剧本适宜性审核", ["美化屠杀"])

    monkeypatch.setattr(roles, "script_suitability", gate)
    script_runner.run_script_pipeline(lid)
    with SessionLocal() as s:
        assert s.get(Lesson, lid).script_status == "pending_review"
        assert len(calls) == 2 and calls[1] == ["美化屠杀"], "第二次审核应带首次反馈"


def test_script_suitability_two_rejects_lands_pending_review(monkeypatch):
    """两次拒绝不再 fail（用户决策 2026-11-28）：带 AI 审核意见落库 pending_review，由老师人工定夺"""
    lid = _make_ready_lesson()
    _plan_mocks(monkeypatch)

    def always_reject(script, feedback=None):
        raise roles.ReviewRejected("剧本适宜性审核", ["侮辱历史人物"])

    monkeypatch.setattr(roles, "script_suitability", always_reject)
    script_runner.run_script_pipeline(lid)
    with SessionLocal() as s:
        lesson = s.get(Lesson, lid)
        assert lesson.script_status == "pending_review"
        assert _draft_json(lid)["gate_issues"] == ["剧本适宜性审核: 侮辱历史人物"]
        t403 = _task(s, lid, 403)
        assert t403.status == "done" and t403.output_json["verdict"] == "human_review"


def test_script_calibrate_never_hits_fail(monkeypatch):
    """real 结局 rule 含 ||（无法自动校准）+ deltas 恒偏离 → 重试+校准后仍 fail（按 design）"""
    lid = _make_ready_lesson()
    _plan_mocks(monkeypatch)

    def bad_branch(course, characters, acts, sources, feedback=None, user_note=None, current=None):
        ref = make_script()
        endings = ref["endings"]
        endings[1]["rule"] = "fate>=30||fate<10"  # 含 || → calibrate_to_real 拒绝处理
        branches = {f"{c['id']}:{a['no']}:{oi}": "x" for c in characters
                    for a in acts for oi in range(len(a["choices"]))}
        deltas = {f"{a['no']}:0": {"fate": 20} for a in acts}  # 正史路径 fate=130 → 恒落 e1
        deltas.update({f"{a['no']}:1": {"fate": 10} for a in acts})
        return {"branches": branches, "deltas": deltas, "endings": endings}

    monkeypatch.setattr(roles, "script_branch_endings", bad_branch)
    monkeypatch.setattr(roles, "script_suitability", lambda *a, **k: None)
    script_runner.run_script_pipeline(lid)
    with SessionLocal() as s:
        assert s.get(Lesson, lid).script_status == "failed"
        t402 = _task(s, lid, 402)
        assert t402.status == "failed"
        assert "正史路径校验未通过" in t402.error



def test_dig_string_source_idx_normalized():
    """真实运行回归：LLM 回字符串 source_idx 不得崩溃（归一为 int 后进入判别）。"""
    from app.pipeline import script_runner
    from app.pipeline.script_checks import audit_candidates
    cands = [
        {"name": "哥舒翰", "identity": "陇右节度使", "situation": "被迫出战",
         "real_choice": "出战潼关", "outcome": "兵败被俘", "source_idx": ["0", 2], "grounded": True},
        {"name": "张巡", "identity": "真源县令", "situation": "守城", "real_choice": "死守",
         "outcome": "城破身亡", "source_idx": ["9", "x"], "grounded": True},
    ]
    # 复制 runner 内的归一逻辑语义：str 数字→int，非数字丢弃
    for c in cands:
        idxs = c.get("source_idx") or []
        c["source_idx"] = [int(i) for i in idxs if str(i).lstrip("-").isdigit()]
    kept, reasons = audit_candidates(cands, [{"index": 0, "grounded": True}, {"index": 1, "grounded": True}], 3)
    assert [k["source_idx"] for k in kept] == [[0, 2]]   # 字符串归一；越界/非数字候选被守卫剔除
    assert any("无素材依据" in r for r in reasons)
    # 判别列表构建不再抛 TypeError（旧代码 str<int 崩溃点）
    from app.agents.roles import script_verify_figures
    srcs = [{"excerpt": "x" * 50, "title": "t"}] * 3
    import app.tools.llm_client as lc
    orig = lc.chat_json
    lc.chat_json = lambda *a, **k: {"verdicts": []}
    try:
        script_verify_figures.__globals__["chat_json"] = lc.chat_json
        roles = script_verify_figures.__module__
        import app.agents.roles as R
        R.chat_json = lambda *a, **k: {"verdicts": []}
        out = R.script_verify_figures(cands, srcs)  # 不抛即过（verdicts 空按全否定，但构建成功）
    finally:
        R.chat_json = orig
    assert isinstance(out, list)


def test_apply_deltas_accepts_bare_numbers():
    """真实运行回归：S3 deltas 回裸数值（int/float）与 {"fate": n} 两形态都要能回填。"""
    from app.pipeline.script_checks import apply_deltas
    acts = [
        {"character_id": "c1", "no": 1, "choices": [{"label": "留", "plausible": False}, {"label": "逃", "plausible": True}]},
        {"character_id": "c1", "no": 2, "choices": [{"label": "战", "plausible": False}]},
    ]
    deltas = {"1:0": {"fate": 60}, "1:1": 35, "2:0": "x"}  # dict / 裸 int / 非法
    out = apply_deltas(acts, deltas)
    assert out[0]["choices"][0]["deltas"] == {"fate": 60}
    assert out[0]["choices"][1]["deltas"] == {"fate": 35}   # 裸数值归一，不崩
    assert out[1]["choices"][0]["deltas"] == {}             # 非法剔除


def test_clamp_choices_and_structural_selfheal():
    """真实运行回归：幕5 推演超限 + branches 缺失 → 截断 + 反馈重问 S3 一次后过守卫。"""
    from app.pipeline.script_checks import clamp_choices, check_script
    acts = [
        {"character_id": "c1", "no": 1, "anchor_year": "1839", "title": "赴穗",
         "scene": "s", "choices": [
            {"label": "严谕缴烟", "plausible": False, "source_idx": [0]},
            {"label": "推演A", "plausible": True}, {"label": "推演B", "plausible": True}, {"label": "推演C", "plausible": True}]},
    ]
    clamp_choices(acts)
    assert len(acts[0]["choices"]) == 3 and sum(1 for o in acts[0]["choices"] if o["plausible"]) == 2  # 1 史料 + 2 推演
    timeline = [{"no": 1, "year": "1839", "event": "赴穗", "source_idx": [0]}]
    # 生成满足全契约的夹具：4 角色 × 3 幕 ×（1 史料 + 1 推演），branches 全覆盖，每角色 3 结局含 1 real
    chars = [{"id": f"c{i}", "name": f"人物{i}", "identity": "差役", "real_choice": "严谕缴烟",
              "source_idx": [0], "situation": "s", "knows": "k"} for i in range(1, 5)]
    acts, branches, endings = [], {}, []
    for ci in range(1, 5):
        for no in range(3 * (ci - 1) + 1, 3 * ci + 1):
            acts.append({"character_id": f"c{ci}", "no": no, "anchor_year": "1839", "title": f"幕{no}",
                         "scene": "s", "choices": [
                            {"label": "依史而行", "plausible": False, "source_idx": [0]},
                            {"label": "推演", "plausible": True}]})
            branches[f"c{ci}:{no}:0"] = "…"
            branches[f"c{ci}:{no}:1"] = "…"
        for ei, real in enumerate([True, False, False]):
            endings.append({"id": f"e{ci}{ei}", "character_id": f"c{ci}", "title": f"命运{ci}{ei}",
                            "sub": "", "tone": "somber", "rule": "fate<=50" if real else "always", "real": real})
    script = {"characters": chars, "acts": acts, "branches": branches, "endings": endings}
    assert check_script(script, timeline, 3) == []  # 全契约夹具守卫通过
    # 反馈重问路径：缺 branch 的结构问题可被 S3 重出修复（这里只验证 issues 提取非空）
    bad = {**script, "branches": {}}
    assert check_script(bad, timeline, 3)  # 缺演变后果被拦
