"""ops-mvp1 AI 起草测试（design D6）：mock LLM 三条路径 + 调用上限 + fail-closed 降级"""
import pytest

from app.models import Lesson
from app.ops import draft as draft_mod
from app.ops.draft import _valid_card, character_slice, draft_card, draft_cards

_EV = {"lesson_rate": 42.0, "median": 60.0, "lesson_n": 25, "char_rate": 38.5,
       "char_n": 13, "siblings": [{"id": "cA", "name": "林则徐", "rate": 70.0, "n": 20}],
       "window": {"start": "2026-01-01T00:00:00+00:00", "end": "2026-01-15T00:00:00+00:00", "days": 14},
       "first_attempt": True}


def _lesson() -> Lesson:
    return Lesson(id="lx", topic="虎门销烟", script_json={
        "meta": {"title": "虎门销烟"},
        "characters": [{"id": "cB", "name": "义律"}, {"id": "cA", "name": "林则徐"}],
        "acts": [{"character_id": "cB", "no": 1, "choices": []},
                 {"character_id": "cA", "no": 1, "choices": []}],
        "endings": [{"id": "e1", "character_id": "cB", "title": "败退", "rule": "fate<30"}],
        "branches": {"cB-a1": "ending:e1", "cA-a1": "cA-a2"},
    })


def test_character_slice_scoped_to_target():
    sl = character_slice(_lesson().script_json, "cB")
    assert [c["id"] for c in sl["characters"]] == ["cB"]
    assert [a["no"] for a in sl["acts"]] == [1]
    assert [e["id"] for e in sl["endings"]] == ["e1"]
    assert sl["branches"] == {"cB-a1": "ending:e1"}  # 只保留目标角色的 branch


def test_valid_card_normalizes():
    card = _valid_card({"title": " 修复义律线第二幕节奏 ", "diagnosis": "线索密度不足",
                        "revision_brief": "压缩第二幕选择项", "expected_effect": "完局率回升"})
    assert card == {"title": "修复义律线第二幕节奏", "diagnosis": "线索密度不足",
                    "revision_brief": "压缩第二幕选择项", "expected_effect": "完局率回升"}


def test_invalid_cards_fail_closed():
    base = {"title": "t", "diagnosis": "d", "revision_brief": "b", "expected_effect": "e"}
    assert _valid_card({**base, "title": ""}) is None
    assert _valid_card({**base, "diagnosis": None}) is None
    assert _valid_card({**base, "revision_brief": "   "}) is None
    assert _valid_card({**base, "expected_effect": 42}) is None
    assert _valid_card({**base, "title": "字" * 31}) is None      # >30
    assert _valid_card({**base, "diagnosis": "字" * 201}) is None  # >200
    assert _valid_card("not a dict") is None
    assert _valid_card(None) is None


def test_draft_card_ok(monkeypatch):
    monkeypatch.setattr(draft_mod, "chat_json", lambda *a, **k: {
        "title": "义律第二幕减负", "diagnosis": "第二幕「照会」选择项语义过载（原文：……）",
        "revision_brief": "只改义律第二幕：拆分照会选择项，其余角色与结局不动",
        "expected_effect": "义律完局率回升带动课题完局率"})
    card, called = draft_card(_lesson(), "cB", "义律", _EV)
    assert called is True
    assert card and card["title"] == "义律第二幕减负"


def test_draft_card_missing_field_degrades(monkeypatch):
    # 调用成功但缺 expected_effect → fail-closed：card=None，但调用已发生（对账 llm_usage）
    monkeypatch.setattr(draft_mod, "chat_json", lambda *a, **k: {
        "title": "t", "diagnosis": "d", "revision_brief": "b"})
    card, called = draft_card(_lesson(), "cB", "义律", _EV)
    assert card is None and called is True


def test_draft_card_exception_degrades(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("llm down")
    monkeypatch.setattr(draft_mod, "chat_json", boom)
    card, called = draft_card(_lesson(), "cB", "义律", _EV)
    assert card is None and called is False


def test_draft_cards_call_cap_two(monkeypatch):
    calls = []

    def fake(*a, **k):
        calls.append(1)
        return {"title": "t", "diagnosis": "d", "revision_brief": "b", "expected_effect": "e"}

    monkeypatch.setattr(draft_mod, "chat_json", fake)
    specs = [{"lesson_id": "lx", "character_id": f"c{i}", "insight_type": "action",
              "evidence": _EV} for i in range(4)]  # 已按差距降序
    out, n = draft_cards(_lesson(), specs)
    assert n == 2 and len(calls) == 2          # 单轮 ≤2 次
    assert out[0]["llm_used"] and out[1]["llm_used"]
    assert out[2]["llm_card"] is None and out[2]["llm_used"] is False
    assert out[3]["llm_used"] is False
