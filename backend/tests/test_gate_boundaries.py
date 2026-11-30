"""两个 fail-closed 审核闸门（suitability_check / fact_check）与 source_audit 降级行为的边界用例。
mock 点：roles.chat_json（roles 内 from-import 的模块属性）。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from app.agents import roles

_DIMS = [{"dim": "时间", "facts": [{"text": "洋务运动起于1861年", "track": "zhihu_ext", "source_idx": [0]}]}]
_QUESTIONS = [{"assumption": "a", "statement": "s", "ask": "q", "type": "person"}]


def test_suitability_unknown_verdict_fails_closed(monkeypatch):
    monkeypatch.setattr(roles, "chat_json", lambda *a, **k: {"verdict": "unknown", "issues": []})
    with pytest.raises(roles.ReviewRejected, match="不可判定"):
        roles.suitability_check(_DIMS, _QUESTIONS)


def test_suitability_chat_error_wraps_as_review_rejected(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("网络超时")
    monkeypatch.setattr(roles, "chat_json", boom)
    with pytest.raises(roles.ReviewRejected, match="审核执行失败"):
        roles.suitability_check(_DIMS, _QUESTIONS)


def test_suitability_reject_with_empty_issues_binds_placeholder(monkeypatch):
    monkeypatch.setattr(roles, "chat_json", lambda *a, **k: {"verdict": "reject", "issues": []})
    with pytest.raises(roles.ReviewRejected) as exc:
        roles.suitability_check(_DIMS, _QUESTIONS)
    assert exc.value.issues == ["未说明"]


def test_suitability_pass_does_not_raise(monkeypatch):
    monkeypatch.setattr(roles, "chat_json", lambda *a, **k: {"verdict": "pass", "issues": ["建议改进表述"]})
    roles.suitability_check(_DIMS, _QUESTIONS)  # 不抛


def test_fact_check_unknown_verdict_fails_closed(monkeypatch):
    monkeypatch.setattr(roles, "chat_json", lambda *a, **k: {"verdict": "bogus", "bad": []})
    with pytest.raises(roles.ReviewRejected, match="不可判定"):
        roles.fact_check({"name": "x", "outline": ["要点"]}, _DIMS)


def test_fact_check_kg_triples_injected_into_prompt(monkeypatch):
    captured = {}

    def fake_chat(agent, prompt, *a, **k):
        captured["prompt"] = prompt
        return {"verdict": "pass", "bad": []}

    monkeypatch.setattr(roles, "chat_json", fake_chat)
    kg = {"triples": [{"s": "李鸿章", "p": "创办", "o": "江南制造总局", "source_idx": [0]}]}
    roles.fact_check({"name": "x", "outline": ["要点"]}, _DIMS, kg=kg)
    assert "李鸿章" in captured["prompt"] and "江南制造总局" in captured["prompt"]


def test_fact_check_open_mode_uses_degraded_basis(monkeypatch):
    captured = {}

    def fake_chat(agent, prompt, *a, **k):
        captured["prompt"] = prompt
        return {"verdict": "pass", "bad": []}

    monkeypatch.setattr(roles, "chat_json", fake_chat)
    roles.fact_check({"name": "x", "outline": []}, _DIMS)
    assert "开放模式" in captured["prompt"]


def test_fact_check_chat_error_fails_closed(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("LLM 挂了")
    monkeypatch.setattr(roles, "chat_json", boom)
    with pytest.raises(roles.ReviewRejected, match="审核执行失败"):
        roles.fact_check({"name": "x", "outline": []}, _DIMS)


def test_fact_check_reject_returns_fragments(monkeypatch):
    monkeypatch.setattr(roles, "chat_json", lambda *a, **k: {"verdict": "reject", "bad": ["1861年", "江南制造总局"]})
    bad = roles.fact_check({"name": "x", "outline": ["要点"]}, _DIMS)
    assert [b["fragment"] for b in bad] == ["1861年", "江南制造总局"]


def test_source_audit_chat_error_degrades_to_empty(monkeypatch):
    """审核 Agent 故障不阻塞采集：返回 ([], []) —— 有意的不 fail-closed"""
    def boom(*a, **k):
        raise RuntimeError("LLM 挂了")
    monkeypatch.setattr(roles, "chat_json", boom)
    assert roles.source_audit({"name": "x", "outline": []}, [{"title": "t", "excerpt": "e", "authority_level": 4}]) == ([], [])


def test_source_audit_out_of_range_indices_filtered(monkeypatch):
    monkeypatch.setattr(roles, "chat_json", lambda *a, **k: {"bad": [0, 5, -1, "x"], "reasons": ["r"]})
    bad, reasons = roles.source_audit({"name": "x", "outline": []}, [{"title": "t", "excerpt": "e", "authority_level": 4}] * 3)
    assert bad == [0]  # 越界 5、负数 -1、非整数 "x" 均被过滤
    assert reasons == ["r"]


def test_structured_output_retries_until_shape_valid(monkeypatch):
    prompts = []

    def fake(agent, prompt, **kwargs):
        prompts.append(prompt)
        return {"dims": []} if len(prompts) < 3 else {"dims": [{"dim": "时间", "facts": []}]}

    monkeypatch.setattr(roles, "chat_json", fake)
    out = roles._json("fact_extract", "base", spec={"dims": list}, nonempty=("dims",))
    assert out["dims"] and len(prompts) == 3
    assert "结构不符合要求" in prompts[-1]


def test_structured_output_gives_up_after_three(monkeypatch):
    calls = []

    def fake(*args, **kwargs):
        calls.append(1)
        return {}

    monkeypatch.setattr(roles, "chat_json", fake)
    with pytest.raises(roles.OutputFormatError):
        roles._json("fact_extract", "x", spec={"dims": list})
    assert len(calls) == 3
