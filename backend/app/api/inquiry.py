"""API：深度探究生成/论证卡/深度观点审核（文档 12.1）"""
from fastapi import APIRouter, BackgroundTasks, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import func, select, update

from ..config import settings
from ..constants import ESTIMATED_SECONDS_INQUIRY
from ..db import SessionLocal
from ..models import GenerationTask, InquiryCard, Lesson, Source, uid
from .lessons import now

router = APIRouter(prefix="/api/lessons", tags=["inquiry"])


def _cb_inquiry():
    if settings.db_driver == "cloudbase":
        from ..storage_cb import inquiry as cb_inq
        return cb_inq
    return None


def _package(s, lesson: Lesson) -> dict | None:
    """当前可用的视角卡包：在途草稿优先（重新生成视角后先看新卡），其次正式版。"""
    from ..pipeline.product_gate import pending_draft

    d = pending_draft(s, lesson.id, "inquiry")
    if d is not None and d.draft_json:
        return d.draft_json
    return lesson.inquiry_json



@router.post("/{lesson_id}/inquiry", status_code=202)
def generate_inquiry(lesson_id: str, background_tasks: BackgroundTasks):
    from ..pipeline import store
    from ..pipeline.materials import MIN_SOURCES, collecting, count_sources
    from ..pipeline.runner import reset_stages
    from ..pipeline.inquiry_runner import run_inquiry_pipeline

    lesson = store.get_lesson(lesson_id)
    if not lesson:
        raise HTTPException(404, "lesson 不存在")
    # 四产物平级：生成只看素材底座就绪，不看导读状态
    if collecting(lesson_id):
        raise HTTPException(409, "素材采集中，请稍后再生成深度探究")
    n = count_sources(lesson_id)
    if n < MIN_SOURCES:
        raise HTTPException(400, f"素材不足（当前 {n} 条，至少需要 {MIN_SOURCES} 条），请先在素材底座补采")
    # 原子抢占（P1 竞态修复）：并发双触发只有一个能置 generating
    if settings.db_driver == "cloudbase":
        from ..storage_cb import client
        claimed = bool(client.update(
            "lessons",
            filters={"id": f"eq.{lesson_id}",
                     "or": "(inquiry_status.neq.generating,inquiry_status.is.null)"},
            payload={"inquiry_status": "generating"}))
    else:
        with SessionLocal() as s:
            claimed = s.execute(
                update(Lesson)
                .where(Lesson.id == lesson_id,
                       func.coalesce(Lesson.inquiry_status, "") != "generating")
                .values(inquiry_status="generating"))
            s.commit()
            claimed = claimed.rowcount > 0
    if not claimed:
        raise HTTPException(409, "深度探究正在生成中")
    reset_stages(lesson_id, 200, 298)  # 清探究工序行（299 是采集哨兵段，不动）

    def job():
        try:
            run_inquiry_pipeline(lesson_id)
        except Exception as e:  # noqa: BLE001
            from ..pipeline.inquiry_runner import fail_inquiry
            fail_inquiry(lesson_id, str(e))

    background_tasks.add_task(job)
    return {"accepted": True, "estimated_seconds": ESTIMATED_SECONDS_INQUIRY}


@router.get("/{lesson_id}/inquiry")
def get_inquiry(lesson_id: str):
    cb = _cb_inquiry()
    if cb is not None:
        from ..storage_cb.lessons import get as _get
        lesson = _get(lesson_id)
        if lesson is None:
            raise HTTPException(404, "lesson 不存在")
        tasks = cb.tasks_200(lesson_id)
        return {
            "lesson_id": lesson_id,
            "status": lesson.get("inquiry_status") or "draft",
            "inquiry": cb.package(lesson_id),
            "stages": [{"stage": t.get("stage"), "status": t.get("status"),
                        "error": t.get("error") or ""} for t in tasks],
        }
    with SessionLocal() as s:
        lesson = s.get(Lesson, lesson_id)
        if not lesson:
            raise HTTPException(404, "lesson 不存在")
        tasks = s.scalars(
            select(GenerationTask)
            .where(GenerationTask.lesson_id == lesson_id, GenerationTask.stage.between(200, 298))
            .order_by(GenerationTask.stage)
        ).all()
        return {
            "lesson_id": lesson_id,
            "status": lesson.inquiry_status or "draft",
            "inquiry": _package(s, lesson),
            "stages": [{"stage": t.stage, "status": t.status, "error": t.error} for t in tasks],
        }


@router.post("/{lesson_id}/inquiry/cards", status_code=201)
def submit_inquiry_card(lesson_id: str, body: dict):
    """学生论证卡提交：红线双检（≥1 条反证且回应非空）+ 学生文本适宜性（fail closed）+ 匹配提示（非阻塞）"""
    from ..agents import roles
    from ..models import InquiryCard

    cb = _cb_inquiry()
    if cb is not None:
        from ..storage_cb.lessons import get as _get, list_sources
        lesson = _get(lesson_id)
        if not lesson or lesson.get("inquiry_status") != "approved" or not lesson.get("inquiry_json"):
            raise HTTPException(400, "深度探究未就绪")
        src_rows = list_sources(lesson_id, excluded=False)
        src_by_idx = {i: {"title": r.get("title") or "", "authority_level": r.get("authority_level") or 1}
                      for i, r in enumerate(src_rows)}
        src_list = [{"title": r.get("title") or "", "excerpt": r.get("excerpt") or "",
                     "author": r.get("author") or "", "url": r.get("url") or "",
                     "voteup": r.get("voteup") or 0, "authority_level": r.get("authority_level") or 1}
                    for r in src_rows]
    else:
        with SessionLocal() as s:
            lesson = s.get(Lesson, lesson_id)
            if not lesson or lesson.inquiry_status != "approved" or not lesson.inquiry_json:
                raise HTTPException(400, "深度探究未就绪")
            sources = s.scalars(select(Source).where(Source.lesson_id == lesson_id, Source.excluded.is_(False)).order_by(Source.id)).all()
            src_by_idx = {i: {"title": r.title, "authority_level": r.authority_level} for i, r in enumerate(sources)}
            src_list = [{"title": r.title, "excerpt": r.excerpt, "author": r.author, "url": r.url,
                         "voteup": r.voteup, "authority_level": r.authority_level} for r in sources]

    body = body or {}
    student_name = str(body.get("student_name") or "").strip()[:32]
    stance = str(body.get("stance") or "").strip()[:120]
    claim = str(body.get("claim") or "").strip()[:300]
    evidences = body.get("evidences") or []
    if not student_name or not stance or not claim:
        raise HTTPException(400, "学生名、立场、主张均不能为空")
    clean_ev = []
    for e in evidences:
        idx = e.get("source_idx")
        if not isinstance(idx, int) or idx not in src_by_idx:
            continue
        clean_ev.append({"source_idx": idx,
                         "side": "against" if e.get("side") == "against" else "support",
                         "reason": str(e.get("reason") or "").strip()[:200]})
    if len(clean_ev) < 2:
        raise HTTPException(400, "至少需要 2 条证据（含支持与反对）")
    against = [e for e in clean_ev if e["side"] == "against" and e["reason"]]
    if not against:
        raise HTTPException(400, "教学红线：必须纳入至少 1 条反对证据，并填写你的回应")

    # 学生自由文本适宜性（fail closed）
    try:
        roles.suitability_check([], extra_text=f"主张：{claim}\n回应：{'；'.join(e['reason'] for e in against)}")
    except roles.ReviewRejected as e:
        raise HTTPException(400, f"内容未通过适宜性审核: {e.issues}")

    # 匹配提示（非阻塞）
    try:
        hints = roles.argument_check(claim, clean_ev, src_list)
    except Exception:  # noqa: BLE001
        hints = []

    if cb is not None:
        card = cb.insert_card({
            "id": uid(), "lesson_id": lesson_id, "student_name": student_name,
            "stance": stance, "claim": claim,
            "evidence_json": {"evidences": clean_ev, "hints": hints},
            "origin": "student", "status": "approved", "created_at": now().isoformat()})
        return {"card_id": card["id"]}
    with SessionLocal() as s:
        card = InquiryCard(lesson_id=lesson_id, student_name=student_name, stance=stance,
                           claim=claim, evidence_json={"evidences": clean_ev, "hints": hints},
                           created_at=now())
        s.add(card)
        s.commit()
        return {"card_id": card.id}


inquiry_router = APIRouter(prefix="/api/inquiry", tags=["inquiry"])


@inquiry_router.get("/cards/{card_id}")
def get_inquiry_card(card_id: str):
    """单条深度分析读取（rail 切换）：含素材标题与权威等级"""
    from ..models import InquiryCard

    cb = _cb_inquiry()
    if cb is not None:
        card = cb.get_card(card_id)
        if not card:
            raise HTTPException(404, "论证卡不存在")
        sources = cb.sources_for_card(card["lesson_id"])
        from ..storage_cb.lessons import get as _get_lesson
        lesson = _get_lesson(card["lesson_id"])
        ev = []
        for e in (card.get("evidence_json") or {}).get("evidences", []):
            src = sources[e["source_idx"]] if 0 <= e["source_idx"] < len(sources) else None
            ev.append({**e, "title": (src.get("title") if src else "素材缺失"),
                       "excerpt": ((src.get("excerpt") or "") if src else "")[:500],
                       "url": (src.get("url") or "") if src else "",
                       "authority_level": (src.get("authority_level") or 0) if src else 0})
        return {"card_id": card["id"], "topic": (lesson.get("topic") if lesson else ""),
                "student_name": card["student_name"], "stance": card["stance"],
                "claim": card["claim"],
                "content": (card.get("evidence_json") or {}).get("content", ""),
                "evidences": ev, "hints": (card.get("evidence_json") or {}).get("hints", []),
                "regen_feedback": (card.get("evidence_json") or {}).get("regen_feedback", ""),
                "created_at": card.get("created_at"), "origin": card["origin"],
                "status": card["status"], "feedback_note": card.get("feedback_note"),
                "decided_at": card.get("decided_at")}
    with SessionLocal() as s:
        card = s.get(InquiryCard, card_id)
        if not card:
            raise HTTPException(404, "论证卡不存在")
        sources = s.scalars(select(Source).where(Source.lesson_id == card.lesson_id, Source.excluded.is_(False))).all()
        lesson = s.get(Lesson, card.lesson_id)
        ev = []
        for e in card.evidence_json.get("evidences", []):
            src = sources[e["source_idx"]] if 0 <= e["source_idx"] < len(sources) else None
            ev.append({**e, "title": src.title if src else "素材缺失",
                       "excerpt": (src.excerpt if src else "")[:500],
                       "url": src.url if src else "",
                       "authority_level": src.authority_level if src else 0})
        return {"card_id": card.id, "topic": lesson.topic if lesson else "", "student_name": card.student_name,
                "stance": card.stance, "claim": card.claim, "content": card.evidence_json.get("content", ""),
                "evidences": ev, "hints": card.evidence_json.get("hints", []),
                "regen_feedback": card.evidence_json.get("regen_feedback", ""),
                "created_at": card.created_at,
                "origin": card.origin, "status": card.status,
                "feedback_note": card.feedback_note, "decided_at": card.decided_at}


@router.get("/{lesson_id}/inquiry/analyze/stream")
def analyze_inquiry_stream(lesson_id: str, angle: str, card_id: str = "", feedback: str = ""):
    """流式生成一篇深度观点（SSE）：stage（阶段）→ delta（内容增量）→ done（落库完成）。

    一次只生成一篇；card_id 命中未通过的 AI 观点时原地覆盖（重新生成），
    已通过观点重生成会新建待审卡（旧版保持客户端可见）。"""
    import json as _json

    from ..agents import roles
    from ..pipeline.inquiry_runner import save_deep_analysis

    angle = angle.strip()[:40]
    if not angle:
        raise HTTPException(400, "angle 不能为空")
    if _cb_inquiry() is not None:
        # 落库走 save_deep_analysis（inquiry_runner，已驱动无关）
        from ..storage_cb.lessons import get as _get
        lesson = _get(lesson_id)
        if lesson is None:
            raise HTTPException(404, "lesson 不存在")
        pkg = _cb_inquiry().package(lesson_id)
        if not pkg:
            raise HTTPException(400, "视角卡片未就绪，请先生成视角卡")
        cards = pkg.get("cards", [])
        course_name = lesson["topic"]
    else:
        with SessionLocal() as s:
            lesson = s.get(Lesson, lesson_id)
            if not lesson:
                raise HTTPException(404, "lesson 不存在")
            pkg = _package(s, lesson)
            if not pkg:
                raise HTTPException(400, "视角卡片未就绪，请先生成视角卡")
            cards = pkg.get("cards", [])
            course_name = lesson.topic

    def gen():
        try:
            for kind, payload in roles.deep_analysis_stream(
                    course_name, angle, cards, lesson_id, feedback=feedback):
                if kind == "stage":
                    yield f"event: stage\ndata: {_json.dumps({'label': payload}, ensure_ascii=False)}\n\n"
                elif kind == "delta":
                    yield f"event: delta\ndata: {_json.dumps({'text': payload}, ensure_ascii=False)}\n\n"
                elif kind == "save":
                    try:
                        new_card_id = save_deep_analysis(
                            lesson_id, angle, payload["title"], payload["content"],
                            card_id=card_id, feedback=feedback)
                    except roles.ReviewRejected as e:
                        yield f"event: error\ndata: {_json.dumps({'message': f'内容未通过适宜性审核: {"; ".join(e.issues)[:200]}'}, ensure_ascii=False)}\n\n"
                        return
                    out = {"card_id": new_card_id, "title": payload["title"]}
                    yield f"event: done\ndata: {_json.dumps(out, ensure_ascii=False)}\n\n"
        except Exception:  # noqa: BLE001
            import logging
            logging.getLogger("inquiry.analyze").exception(
                "admin analyze stream 失败 lesson=%s angle=%s card=%s", lesson_id, angle, card_id)
            yield f"event: error\ndata: {_json.dumps({'message': '生成暂时不可用，请稍后再试'}, ensure_ascii=False)}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")


@router.get("/{lesson_id}/inquiry/analyses")
def list_inquiry_analyses(lesson_id: str):
    """该课件下全部 AI 观点（含逐篇审核状态，按时间倒序）；学生论证卡不在其中。"""
    cb = _cb_inquiry()
    if cb is not None:
        cards = cb.list_ai_cards(lesson_id)
        return {"analyses": [{"card_id": c["id"], "angle": c["stance"], "title": c["claim"],
                              "status": c["status"], "feedback_note": c.get("feedback_note"),
                              "created_at": c.get("created_at"), "decided_at": c.get("decided_at")}
                             for c in cards]}
    with SessionLocal() as s:
        cards = s.scalars(select(InquiryCard).where(
            InquiryCard.lesson_id == lesson_id,
            InquiryCard.origin == "ai").order_by(InquiryCard.created_at.desc())).all()
        return {"analyses": [{"card_id": c.id, "angle": c.stance, "title": c.claim,
                              "status": c.status, "feedback_note": c.feedback_note,
                              "created_at": c.created_at, "decided_at": c.decided_at}
                             for c in cards]}


class AnalysisNoteBody(BaseModel):
    note: str


def _get_own_analysis(s, lesson_id: str, card_id: str) -> InquiryCard:
    card = s.get(InquiryCard, card_id)
    if not card or card.lesson_id != lesson_id or card.origin != "ai":
        raise HTTPException(404, "观点不存在")
    return card


def _promote_inquiry_package(s, lesson: Lesson) -> None:
    """首篇观点通过 → 深度探究产物正式可用（草稿包原子转正；无草稿则状态回 approved）。"""
    from ..pipeline.product_gate import approve_draft, pending_draft, stamp_material_rev

    if (lesson.inquiry_status or "") == "approved":
        return
    d = pending_draft(s, lesson.id, "inquiry")
    if d is not None and d.draft_json is not None:
        approve_draft(s, lesson, "inquiry")
    else:
        from ..pipeline.product_gate import REV_FIELDS

        lesson.inquiry_status = "approved"
        setattr(lesson, REV_FIELDS["inquiry"], stamp_material_rev(lesson.id, "inquiry"))


@router.post("/{lesson_id}/inquiry/analyses/{card_id}/approve")
def approve_inquiry_analysis(lesson_id: str, card_id: str):
    """观点独立审核通过：仅该篇对学生可见；同视角旧通过版自动下线（避免客户端重复）。"""
    from ..models import utcnow

    cb = _cb_inquiry()
    if cb is not None:
        from ..storage_cb.lessons import get as _get
        lesson = _get(lesson_id)
        if not lesson:
            raise HTTPException(404, "lesson 不存在")
        card = cb.get_card(card_id)
        if not card or card["lesson_id"] != lesson_id or card["origin"] != "ai":
            raise HTTPException(404, "观点不存在")
        if card["status"] != "pending_review":
            raise HTTPException(400, "该观点不在待审核状态")
        others = [c for c in cb.list_ai_cards(lesson_id)
                  if c["status"] == "approved" and c["stance"] == card["stance"]
                  and c["id"] != card_id]
        for o in others:
            cb.card_update(o["id"], {"status": "rejected",
                                     "feedback_note": "已被同视角新版本替换",
                                     "decided_at": utcnow().isoformat()})
        cb.card_update(card_id, {"status": "approved", "feedback_note": "",
                                 "decided_at": utcnow().isoformat()})
        cb.promote_package(lesson_id, lesson, utcnow().isoformat())
        return {"card_id": card_id, "status": "approved", "superseded": len(others)}
    with SessionLocal() as s:
        lesson = s.get(Lesson, lesson_id)
        if not lesson:
            raise HTTPException(404, "lesson 不存在")
        card = _get_own_analysis(s, lesson_id, card_id)
        if card.status != "pending_review":
            raise HTTPException(400, "该观点不在待审核状态")
        others = s.scalars(select(InquiryCard).where(
            InquiryCard.lesson_id == lesson_id, InquiryCard.origin == "ai",
            InquiryCard.status == "approved", InquiryCard.stance == card.stance,
            InquiryCard.id != card.id)).all()
        for o in others:
            o.status = "rejected"
            o.feedback_note = "已被同视角新版本替换"
            o.decided_at = utcnow()
        card.status = "approved"
        card.feedback_note = ""
        card.decided_at = utcnow()
        _promote_inquiry_package(s, lesson)
        lesson.updated_at = utcnow()
        s.commit()
        return {"card_id": card.id, "status": "approved", "superseded": len(others)}


@router.post("/{lesson_id}/inquiry/analyses/{card_id}/reject")
def reject_inquiry_analysis(lesson_id: str, card_id: str, body: AnalysisNoteBody):
    """驳回：待审核 → 驳回；已通过 → 下线（二者互斥，通过后才可驳回）。意见留档供重生成参考。"""
    from ..models import utcnow

    note = (body.note or "").strip()
    if not note:
        raise HTTPException(400, "驳回意见必填")
    cb = _cb_inquiry()
    if cb is not None:
        from ..storage_cb.lessons import get as _get
        lesson = _get(lesson_id)
        if not lesson:
            raise HTTPException(404, "lesson 不存在")
        card = cb.get_card(card_id)
        if not card or card["lesson_id"] != lesson_id or card["origin"] != "ai":
            raise HTTPException(404, "观点不存在")
        if card["status"] not in ("pending_review", "approved"):
            raise HTTPException(400, "该观点当前不可驳回")
        cb.card_update(card_id, {"status": "rejected", "feedback_note": note[:500],
                                 "decided_at": utcnow().isoformat()})
        cb.touch_lesson(lesson_id, utcnow().isoformat())
        return {"card_id": card_id, "status": "rejected"}
    with SessionLocal() as s:
        lesson = s.get(Lesson, lesson_id)
        if not lesson:
            raise HTTPException(404, "lesson 不存在")
        card = _get_own_analysis(s, lesson_id, card_id)
        if card.status not in ("pending_review", "approved"):
            raise HTTPException(400, "该观点当前不可驳回")
        card.status = "rejected"
        card.feedback_note = note[:500]
        card.decided_at = utcnow()
        lesson.updated_at = utcnow()
        s.commit()
        return {"card_id": card.id, "status": "rejected"}


class CustomStanceBody(BaseModel):
    stance: str


@router.post("/{lesson_id}/inquiry/stances", status_code=201)
def create_inquiry_stance(lesson_id: str, body: CustomStanceBody):
    """新增自定义视角卡：先落一张视角卡（含描述与选中证据），观点由管理员在卡片上手动触发。"""
    import logging

    from ..agents import roles
    from ..models import utcnow
    from ..pipeline.product_gate import pending_draft

    name = (body.stance or "").strip()[:40]
    if not name:
        raise HTTPException(400, "视角不能为空")
    cb = _cb_inquiry()
    if cb is not None:
        from ..storage_cb.lessons import get as _get
        lesson = _get(lesson_id)
        if not lesson:
            raise HTTPException(404, "lesson 不存在")
        if (lesson.get("inquiry_status") or "") == "generating":
            raise HTTPException(409, "视角正在生成，请完成后再添加")
        d = cb.pending_draft(lesson_id, "inquiry")
        pkg = ((d or {}).get("draft_json") if d is not None else None) or lesson.get("inquiry_json")
        if not pkg:
            raise HTTPException(400, "请先生成视角卡包")
        stances = pkg.get("stances") or []
        for x in stances:
            if _stance_name(x) == name:
                cards = [c for c in (pkg.get("cards") or []) if c.get("stance") == name]
                return {"stance": name, "desc": (x.get("desc") if isinstance(x, dict) else "") or "",
                        "evidence_count": len(cards), "existed": True}
        cards = pkg.get("cards") or []
        try:
            picked = roles.inquiry_custom_stance(lesson.get("topic") or "", name, cards)
        except Exception:  # noqa: BLE001  证据挑选失败不阻塞建卡
            logging.getLogger("inquiry.stance").exception("自定义视角证据挑选失败 lesson=%s", lesson_id)
            picked = {"desc": "", "evidence": []}
        by_idx = {c.get("idx"): c for c in cards}
        extra = []
        for idx in picked["evidence"][:3]:
            c = by_idx.get(idx)
            if c is not None:
                extra.append({**c, "stance": name,
                              "summary": f"自定义视角：{c.get('summary') or ''}"[:24]})
        new_pkg = {**pkg, "stances": list(stances) + [{"stance": name, "desc": picked["desc"]}],
                   "cards": list(cards) + extra}
        if d is not None and d.get("draft_json"):
            cb.update_pending_draft(d["id"], new_pkg)
        else:
            cb.update_package(lesson_id, new_pkg, utcnow().isoformat())
        return {"stance": name, "desc": picked["desc"], "evidence_count": len(extra), "existed": False}
    from ..models import utcnow
    with SessionLocal() as s:
        lesson = s.get(Lesson, lesson_id)
        if not lesson:
            raise HTTPException(404, "lesson 不存在")
        if (lesson.inquiry_status or "") == "generating":
            raise HTTPException(409, "视角正在生成，请完成后再添加")
        d = pending_draft(s, lesson_id, "inquiry")
        pkg = d.draft_json if d is not None and d.draft_json else lesson.inquiry_json
        if not pkg:
            raise HTTPException(400, "请先生成视角卡包")
        stances = pkg.get("stances") or []
        for x in stances:
            if _stance_name(x) == name:
                cards = [c for c in (pkg.get("cards") or []) if c.get("stance") == name]
                return {"stance": name, "desc": (x.get("desc") if isinstance(x, dict) else "") or "",
                        "evidence_count": len(cards), "existed": True}
        cards = pkg.get("cards") or []
        try:
            picked = roles.inquiry_custom_stance(lesson.topic, name, cards)
        except Exception:  # noqa: BLE001  证据挑选失败不阻塞建卡
            logging.getLogger("inquiry.stance").exception("自定义视角证据挑选失败 lesson=%s", lesson_id)
            picked = {"desc": "", "evidence": []}
        by_idx = {c.get("idx"): c for c in cards}
        extra = []
        for idx in picked["evidence"][:3]:
            c = by_idx.get(idx)
            if c is not None:
                extra.append({**c, "stance": name,
                              "summary": f"自定义视角：{c.get('summary') or ''}"[:24]})
        new_pkg = {**pkg, "stances": list(stances) + [{"stance": name, "desc": picked["desc"]}],
                   "cards": list(cards) + extra}
        if d is not None and d.draft_json is pkg:
            d.draft_json = new_pkg
        else:
            lesson.inquiry_json = new_pkg
        lesson.updated_at = utcnow()
        s.commit()
        return {"stance": name, "desc": picked["desc"], "evidence_count": len(extra), "existed": False}


def _stance_name(s) -> str:
    return s if isinstance(s, str) else str((s or {}).get("stance") or "")


def _drop_stance(pkg: dict, name: str) -> dict:
    out = dict(pkg)
    out["stances"] = [x for x in (pkg.get("stances") or []) if _stance_name(x) != name]
    out["cards"] = [c for c in (pkg.get("cards") or []) if c.get("stance") != name]
    return out


@router.delete("/{lesson_id}/inquiry/stances/{stance_name}")
def delete_inquiry_stance(lesson_id: str, stance_name: str):
    """删除视角：从卡包移除视角及其证据卡，并级联删除该视角下的全部 AI 观点。"""
    from ..models import utcnow
    from ..pipeline.product_gate import pending_draft

    name = stance_name.strip()
    if not name:
        raise HTTPException(400, "视角名不能为空")
    cb = _cb_inquiry()
    if cb is not None:
        from ..storage_cb.lessons import get as _get
        lesson = _get(lesson_id)
        if not lesson:
            raise HTTPException(404, "lesson 不存在")
        if (lesson.get("inquiry_status") or "") == "generating":
            raise HTTPException(409, "视角正在生成，请完成后再删除")
        d = cb.pending_draft(lesson_id, "inquiry")
        formal = lesson.get("inquiry_json") or {}
        draft_pkg = (d or {}).get("draft_json") if d is not None else None
        found = False
        for pkg in (formal, draft_pkg):
            if pkg and any(_stance_name(x) == name for x in (pkg.get("stances") or [])):
                found = True
        if not found:
            raise HTTPException(404, "视角不存在")
        deleted = 0
        if formal and any(_stance_name(x) == name for x in (formal.get("stances") or [])):
            cb.update_package(lesson_id, _drop_stance(formal, name), utcnow().isoformat())
        if draft_pkg and any(_stance_name(x) == name for x in (draft_pkg.get("stances") or [])):
            cb.update_pending_draft(d["id"], _drop_stance(draft_pkg, name))
        deleted = cb.delete_cards_by_stance(lesson_id, name)
        return {"deleted": name, "deleted_analyses": deleted}
    from ..models import utcnow
    with SessionLocal() as s:
        lesson = s.get(Lesson, lesson_id)
        if not lesson:
            raise HTTPException(404, "lesson 不存在")
        if (lesson.inquiry_status or "") == "generating":
            raise HTTPException(409, "视角正在生成，请完成后再删除")
        found = False
        for pkg in (lesson.inquiry_json, getattr(pending_draft(s, lesson_id, "inquiry"), "draft_json", None)):
            if pkg and any(_stance_name(x) == name for x in (pkg.get("stances") or [])):
                found = True
        if not found:
            raise HTTPException(404, "视角不存在")
        if lesson.inquiry_json and any(_stance_name(x) == name for x in (lesson.inquiry_json.get("stances") or [])):
            lesson.inquiry_json = _drop_stance(lesson.inquiry_json, name)
        d = pending_draft(s, lesson_id, "inquiry")
        if d is not None and d.draft_json and any(
                _stance_name(x) == name for x in (d.draft_json.get("stances") or [])):
            d.draft_json = _drop_stance(d.draft_json, name)
        cards = s.scalars(select(InquiryCard).where(
            InquiryCard.lesson_id == lesson_id, InquiryCard.origin == "ai",
            InquiryCard.stance == name)).all()
        for c in cards:
            s.delete(c)
        lesson.updated_at = utcnow()
        s.commit()
        return {"deleted": name, "deleted_analyses": len(cards)}


@router.delete("/{lesson_id}/inquiry/analyses/{card_id}")
def delete_inquiry_analysis(lesson_id: str, card_id: str):
    """删除单篇观点：视角保留（回到未生成观点），已通过观点删除后客户端立即不可见。"""
    from ..models import utcnow

    cb = _cb_inquiry()
    if cb is not None:
        from ..storage_cb.lessons import get as _get
        lesson = _get(lesson_id)
        if not lesson:
            raise HTTPException(404, "lesson 不存在")
        card = cb.get_card(card_id)
        if not card or card["lesson_id"] != lesson_id or card["origin"] != "ai":
            raise HTTPException(404, "观点不存在")
        cb.card_delete(card_id)
        cb.touch_lesson(lesson_id, utcnow().isoformat())
        return {"card_id": card_id, "deleted": True}
    with SessionLocal() as s:
        lesson = s.get(Lesson, lesson_id)
        if not lesson:
            raise HTTPException(404, "lesson 不存在")
        card = _get_own_analysis(s, lesson_id, card_id)
        s.delete(card)
        lesson.updated_at = utcnow()
        s.commit()
        return {"card_id": card_id, "deleted": True}
