"""深度探究「视角卡 → 逐篇观点独立审核」：AI 观点默认待审、通过后提升产物、客户端只见已通过。"""
import sys
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.db import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import InquiryCard, Lesson, PlaySession, utcnow  # noqa: E402
from app.pipeline.inquiry_runner import save_deep_analysis  # noqa: E402

client = TestClient(app)  # 不进上下文：conftest 全局放行 require_admin

PKG = {"meta": {"title": "测试包"}, "stances": [{"stance": "经济视角", "desc": ""}],
       "cards": [{"idx": 0, "stance": "经济视角", "title": "素材一", "excerpt": "摘录",
                  "authority_level": 3, "url": "", "author": ""}]}


def _lesson(**kw) -> str:
    # is_trial 默认 True：匿名 play 调用假定可达（体验卷分层见 test_anon_trial.py）
    fields = dict(topic="观点审核测试", status="approved", content_json={"sections": []},
                  inquiry_json=PKG, inquiry_status="pending_review", is_published=True,
                  is_trial=True)
    fields.update(kw)
    with SessionLocal() as s:
        lesson = Lesson(**fields)
        s.add(lesson)
        s.commit()
        return lesson.id


def _ai_card(lesson_id: str, *, status: str = "pending_review", angle: str = "经济视角") -> str:
    with SessionLocal() as s:
        card = InquiryCard(lesson_id=lesson_id, student_name="AI 深度推演", stance=angle,
                           claim="观点标题", evidence_json={"content": "正文"},
                           origin="ai", status=status, created_at=utcnow())
        s.add(card)
        s.commit()
        return card.id


def _finished(lesson_id: str, user_key: str = "u1") -> None:
    with SessionLocal() as s:
        s.add(PlaySession(lesson_id=lesson_id, user_id=user_key, session_type="script",
                          abandon_node="", verified=True))
        s.commit()


def test_ai_analysis_defaults_to_pending_review(monkeypatch):
    monkeypatch.setattr("app.pipeline.inquiry_runner.roles.suitability_check", lambda *a, **k: None)
    lid = _lesson()
    card_id = save_deep_analysis(lid, "经济视角", "标题", "正文")
    with SessionLocal() as s:
        card = s.get(InquiryCard, card_id)
        assert card.origin == "ai"
        assert card.status == "pending_review"


def test_approve_viewpoint_promotes_package_and_unlocks_client():
    lid = _lesson()
    card_id = _ai_card(lid)
    # 未通过任何观点：探究折可用性 False（虽有内容）
    data = client.get(f"/api/play/{lid}", headers={"x-user-key": "u1"}).json()
    assert data["folds_available"]["inquiry"] is False
    r = client.post(f"/api/lessons/{lid}/inquiry/analyses/{card_id}/approve")
    assert r.status_code == 200 and r.json()["status"] == "approved"
    with SessionLocal() as s:
        lesson = s.get(Lesson, lid)
        assert lesson.inquiry_status == "approved"  # 首篇通过 → 探究产物正式可用
    data = client.get(f"/api/play/{lid}", headers={"x-user-key": "u1"}).json()
    assert data["folds_available"]["inquiry"] is True


def test_portal_lists_only_approved_viewpoints():
    lid = _lesson(inquiry_status="approved")
    approved = _ai_card(lid, status="approved", angle="经济视角")
    pending = _ai_card(lid, status="pending_review", angle="军事视角")
    _finished(lid)
    r = client.get(f"/api/play/{lid}/inquiry/analyses", headers={"x-user-key": "u1"})
    assert r.status_code == 200
    ids = [a["card_id"] for a in r.json()["analyses"]]
    assert ids == [approved]
    assert client.get(f"/api/play/inquiry/cards/{pending}",
                      headers={"x-user-key": "u1"}).status_code == 404
    assert client.get(f"/api/play/inquiry/cards/{approved}",
                      headers={"x-user-key": "u1"}).status_code == 200


def test_reject_requires_note_and_marks_rejected():
    lid = _lesson()
    card_id = _ai_card(lid)
    assert client.post(f"/api/lessons/{lid}/inquiry/analyses/{card_id}/reject",
                       json={"note": "  "}).status_code == 400
    r = client.post(f"/api/lessons/{lid}/inquiry/analyses/{card_id}/reject",
                    json={"note": "论据不足"})
    assert r.status_code == 200 and r.json()["status"] == "rejected"
    with SessionLocal() as s:
        card = s.get(InquiryCard, card_id)
        assert card.status == "rejected" and card.feedback_note == "论据不足"


def test_regenerate_overwrites_rejected_card(monkeypatch):
    monkeypatch.setattr("app.pipeline.inquiry_runner.roles.suitability_check", lambda *a, **k: None)
    lid = _lesson()
    card_id = _ai_card(lid, status="rejected")
    new_id = save_deep_analysis(lid, "经济视角", "新标题", "新正文", card_id=card_id)
    assert new_id == card_id  # 未通过观点原地覆盖，不堆重复行
    with SessionLocal() as s:
        card = s.get(InquiryCard, card_id)
        assert card.claim == "新标题"
        assert card.status == "pending_review"
        assert card.evidence_json["content"] == "新正文"


def test_reject_approved_viewpoint_takes_it_off_client():
    """已通过 → 驳回下线：通过后才可驳回，驳回后客户端立即不可见。"""
    lid = _lesson(inquiry_status="approved")
    card_id = _ai_card(lid, status="approved")
    _finished(lid)
    assert client.get(f"/api/play/{lid}/inquiry/analyses",
                      headers={"x-user-key": "u1"}).json()["analyses"]
    r = client.post(f"/api/lessons/{lid}/inquiry/analyses/{card_id}/reject",
                    json={"note": "事实链不成立"})
    assert r.status_code == 200 and r.json()["status"] == "rejected"
    assert client.get(f"/api/play/{lid}/inquiry/analyses",
                      headers={"x-user-key": "u1"}).json()["analyses"] == []
    assert client.get(f"/api/play/{lid}", headers={"x-user-key": "u1"}).json()[
        "folds_available"]["inquiry"] is False


def test_delete_stance_cascades_articles_and_updates_package():
    """客户端先看视角再看观点：删视角必须连观点一起删，卡包同步移除该视角与证据卡。"""
    lid = _lesson()
    gone = _ai_card(lid, status="approved", angle="经济视角")
    kept = _ai_card(lid, status="pending_review", angle="军事视角")
    r = client.delete(f"/api/lessons/{lid}/inquiry/stances/{quote('经济视角')}")
    assert r.status_code == 200
    assert r.json()["deleted_analyses"] == 1
    with SessionLocal() as s:
        lesson = s.get(Lesson, lid)
        assert lesson.inquiry_json["stances"] == []
        assert lesson.inquiry_json["cards"] == []
        assert s.get(InquiryCard, gone) is None
        assert s.get(InquiryCard, kept) is not None


def test_delete_article_keeps_stance_package():
    lid = _lesson()
    card_id = _ai_card(lid)
    r = client.delete(f"/api/lessons/{lid}/inquiry/analyses/{card_id}")
    assert r.status_code == 200
    assert client.get(f"/api/inquiry/cards/{card_id}").status_code == 404
    with SessionLocal() as s:
        assert s.get(Lesson, lid).inquiry_json["stances"]  # 视角保留，可重新生成


def test_custom_stance_only_adds_card_not_article(monkeypatch):
    """自定义视角：先落视角卡（描述+证据），不直接生成观点文章。"""
    monkeypatch.setattr("app.agents.roles.inquiry_custom_stance",
                        lambda *a, **k: {"desc": "关注沿海百姓生计", "evidence": [0]})
    lid = _lesson()
    r = client.post(f"/api/lessons/{lid}/inquiry/stances", json={"stance": "沿海百姓生计"})
    assert r.status_code == 201
    assert r.json()["evidence_count"] == 1
    with SessionLocal() as s:
        pkg = s.get(Lesson, lid).inquiry_json
        assert pkg["stances"][-1]["stance"] == "沿海百姓生计"
        assert pkg["stances"][-1]["desc"] == "关注沿海百姓生计"
        assert [c["stance"] for c in pkg["cards"]].count("沿海百姓生计") == 1
        # 还没有生成任何观点文章
        assert s.scalars(select(InquiryCard).where(InquiryCard.lesson_id == lid)).all() == []



