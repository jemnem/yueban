"""AI 深度分析落库的适宜性闸门单测：通过才建卡，拒绝不落库（fail closed）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from app.agents import roles
from app.db import SessionLocal
from app.models import InquiryCard
from app.pipeline.inquiry_runner import save_deep_analysis


def test_save_deep_analysis_passes_gate_and_saves(monkeypatch):
    from app.models import Lesson, utcnow
    with SessionLocal() as s:  # FK 约束：先建宿主课件行
        s.add(Lesson(id="lesson-1", topic="闸门测试", created_at=utcnow(), updated_at=utcnow()))
        s.commit()
    monkeypatch.setattr("app.pipeline.inquiry_runner.roles.suitability_check", lambda *a, **k: None)
    card_id = save_deep_analysis("lesson-1", "经济角度", "标题A", "正文内容")
    with SessionLocal() as s:
        card = s.get(InquiryCard, card_id)
        assert card is not None
        assert card.student_name == "AI 深度推演"
        assert card.stance == "经济角度"
        assert card.claim == "标题A"
        assert card.evidence_json["content"] == "正文内容"
        assert card.lesson_id == "lesson-1"


def test_save_deep_analysis_rejects_and_never_saves(monkeypatch):
    monkeypatch.setattr(
        "app.pipeline.inquiry_runner.roles.suitability_check",
        lambda *a, **k: (_ for _ in ()).throw(roles.ReviewRejected("适宜性审核", ["x"])),
    )
    with pytest.raises(roles.ReviewRejected):
        save_deep_analysis("lesson-2", "角度B", "标题B", "正文B")
    with SessionLocal() as s:
        assert s.query(InquiryCard).filter(InquiryCard.lesson_id == "lesson-2").count() == 0
