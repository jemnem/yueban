"""覆盖度检查单测（tasks 4.1-4.3）：合法裁决 / 非法 verdict fail 方向 / 越界 evidence / 全缺失 / missing_query 兜底"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agents import roles  # noqa: E402
from app.pipeline.needs import NEEDS  # noqa: E402

SOURCES = [
    {"title": "辛亥革命始末", "excerpt": "1911年武昌起义……", "authority_level": 4},
    {"title": "保路运动", "excerpt": "铁路国有化……", "authority_level": 3},
]


def _run(items, topic="辛亥革命"):
    captured = {}

    def fake_chat(agent, prompt, **kw):
        captured["agent"], captured["prompt"] = agent, prompt
        return {"items": items}

    orig = roles.chat_json
    roles.chat_json = fake_chat
    try:
        out = roles.coverage_check(NEEDS, SOURCES, topic=topic)
    finally:
        roles.chat_json = orig
    return out, captured


def test_legal_verdicts_pass_through():
    items = [{"id": "dims_basic", "verdict": "satisfied", "evidence": [0]},
             {"id": "stances", "verdict": "missing", "missing_query": "自定义检索词"}]
    out, cap = _run(items)
    assert cap["agent"] == "coverage_check"
    assert {"id": "dims_basic", "verdict": "satisfied", "evidence": [0], "missing_query": ""} in out
    st = next(o for o in out if o["id"] == "stances")
    assert st["verdict"] == "missing" and st["missing_query"] == "自定义检索词"


def test_illegal_verdict_fails_missing_direction():
    items = [{"id": "dims_basic", "verdict": "probably-ok", "evidence": [0], "missing_query": ""}]
    out, _ = _run(items)
    d = next(o for o in out if o["id"] == "dims_basic")
    assert d["verdict"] == "missing"


def test_out_of_range_evidence_filtered_and_demoted():
    items = [{"id": "dims_basic", "verdict": "satisfied", "evidence": [0, 99, "x", 1, 0]},
             {"id": "causation", "verdict": "satisfied", "evidence": [99]}]
    out, _ = _run(items)
    d = next(o for o in out if o["id"] == "dims_basic")
    assert d["evidence"] == [0, 1] and d["verdict"] == "satisfied"  # 越界/非 int 剔除 + 去重
    c = next(o for o in out if o["id"] == "causation")
    assert c["verdict"] == "missing"  # satisfied 无实证 → 降级 missing


def test_all_missing_and_template_fallback():
    out, _ = _run([])
    assert len(out) == 9
    assert all(o["verdict"] == "missing" for o in out)
    mf = next(o for o in out if o["id"] == "minor_figures")
    assert mf["missing_query"] == "辛亥革命 关键人物 选择 结局"  # needs 模板按 topic 兜底


def test_missing_without_query_falls_back_to_template():
    items = [{"id": "factions", "verdict": "missing", "evidence": [], "missing_query": "  "}]
    out, _ = _run(items, topic="洋务运动")
    f = next(o for o in out if o["id"] == "factions")
    assert f["missing_query"] == "洋务运动 阵营 派系 对立 冲突"


def test_unadjudicated_need_appended_as_missing():
    items = [{"id": "dims_basic", "verdict": "satisfied", "evidence": [0]}]
    out, _ = _run(items)
    assert len(out) == 9
    assert all(o["verdict"] == "missing" for o in out if o["id"] != "dims_basic")
