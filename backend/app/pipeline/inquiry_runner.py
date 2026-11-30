"""深度探究生成流水线（spec: inquiry-content）：证据卡包 Agent → 守卫 → 适宜性审核 → 落库。
单会话 commit、全程保护（绝不静默挂死）——教训继承自 sandbox_runner。
"""
from datetime import datetime, timezone
import re

from sqlalchemy import select

from ..agents import roles
from ..db import SessionLocal
from ..models import GenerationTask, InquiryCard, Lesson, Source


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _stage(s, lesson_id: str, stage: int):
    t = s.scalar(select(GenerationTask).where(GenerationTask.lesson_id == lesson_id, GenerationTask.stage == stage))
    if not t:
        t = GenerationTask(lesson_id=lesson_id, stage=stage)
        s.add(t)
    return t


def _set(s, t, status: str, output=None, error: str = "") -> None:
    t.status = status
    if output is not None:
        t.output_json = output
    t.error = error[:500]
    t.finished_at = _now()
    s.commit()


def _fail(s, lesson_id: str, stage: int, err: str):
    t = _stage(s, lesson_id, stage)
    _set(s, t, "failed", error=err)
    from .product_gate import fail_pending_reservation

    lesson = s.get(Lesson, lesson_id)
    if lesson.inquiry_status == "approved":
        # 已通过产物重生成失败：正式版继续可见，只结束预约占位
        fail_pending_reservation(s, lesson_id, "inquiry", err)
    else:
        lesson.inquiry_status = "failed"
    s.commit()


def save_deep_analysis(lesson_id: str, angle: str, title: str, content: str, *,
                       origin: str = "ai", status: str = "pending_review",
                       card_id: str = "") -> str:
    """深度观点落库：先过适宜性闸门（fail closed，直达学生的内容不能裸奔），通过才建卡。返回 card_id。

    - origin=ai（管理端生成）：默认 pending_review，由管理员逐篇审核；
    - origin=student（公开端生成）：沿用旧行为直接 approved；
    - card_id 命中同课件的 AI 未通过卡时原地覆盖（重新生成，不堆重复行）。"""
    roles.suitability_check([], extra_text=f"标题：{title}\n{content}")
    with SessionLocal() as s:
        card = s.get(InquiryCard, card_id) if card_id else None
        if card is not None and (card.lesson_id != lesson_id or card.origin != "ai"
                                 or card.status == "approved"):
            card = None  # 只允许覆盖未通过的 AI 观点；已通过版本保留给用户，重生成走新卡
        if card is None:
            card = InquiryCard(lesson_id=lesson_id, student_name="AI 深度推演", stance=angle,
                               claim=title, evidence_json={"content": content, "zhida_used": True},
                               origin=origin, status=status, created_at=_now())
            s.add(card)
        else:
            card.stance = angle
            card.claim = title
            card.evidence_json = {"content": content, "zhida_used": True}
            card.status = status
            card.feedback_note = ""
            card.decided_at = None
            card.created_at = _now()
        s.commit()
        return card.id



def fail_inquiry(lesson_id: str, err: str) -> None:
    """顶层兜底（API 后台任务调用）：任何未捕获异常都标记失败"""
    with SessionLocal() as s:
        _fail(s, lesson_id, 0, f"流水线异常: {err[:400]}")


def run_inquiry_pipeline(lesson_id: str, feedback: str = "", mode: str = "rewrite",
                         base: dict | None = None) -> None:
    try:
        _run(lesson_id, feedback, mode, base)
    except Exception as e:  # noqa: BLE001  顶层兜底
        fail_inquiry(lesson_id, str(e))


def _norm_stance(s: str) -> str:
    """立场名归一：去空白与标点，用于去重与近义判断。"""
    return re.sub(r"[\s，。、“”\"'·：:；;（）()\[\]《》<>/\\|_-]", "", s or "").lower()


def merge_stances(existing: list[dict], generated: list[dict], limit: int = 6) -> list[dict]:
    """增量模式合并：保留现有立场（名称/描述不变），只追加角度不同的新立场。
    同名或近义（一方包含另一方）直接丢弃，避免换句话说的重复视角。"""
    out: list[dict] = []
    keys: list[str] = []
    for st in list(existing) + list(generated):
        name = str((st or {}).get("stance") or "").strip()
        key = _norm_stance(name)
        if not key:
            continue
        if any(key == k or (min(len(key), len(k)) >= 2 and (key in k or k in key)) for k in keys):
            continue
        keys.append(key)
        out.append({"stance": name, "desc": str(st.get("desc") or "")[:40]})
        if len(out) >= limit:
            break
    return out


def _run(lesson_id: str, feedback: str = "", mode: str = "rewrite",
         base: dict | None = None) -> None:
    current = base if mode in ("patch", "append") and isinstance(base, dict) and base else None
    with SessionLocal() as s:
        lesson = s.get(Lesson, lesson_id)
        if not lesson:  # 四产物平级：探究数据只依赖素材池，不依赖导读
            return
        topic = lesson.topic
        rows = s.scalars(select(Source).where(Source.lesson_id == lesson_id, Source.excluded.is_(False))
                         .order_by(Source.id)).all()
        sources = [{"id": r.id, "title": r.title, "author": r.author, "excerpt": r.excerpt,
                    "voteup": r.voteup, "authority_level": r.authority_level, "url": r.url} for r in rows]
    course = {"name": topic}
    # 证据卡包（1 次 LLM 调用）+ 守卫
    with SessionLocal() as s:
        _set(s, _stage(s, lesson_id, 201), "running")
    try:
        pkg = roles.inquiry_package(course, sources, teacher_note=feedback, current=current)
    except Exception as e:  # noqa: BLE001
        with SessionLocal() as s:
            _fail(s, lesson_id, 201, f"证据卡包生成失败: {e}")
        return
    generated = [x for x in (pkg.get("stances") or []) if isinstance(x, dict) and x.get("stance")]
    existing = ([x for x in (current.get("stances") or []) if isinstance(x, dict) and x.get("stance")]
                if current else [])
    # 增量模式：现有立场保留在前，新立场追加重排；非增量沿用生成结果
    stances = merge_stances(existing, generated) if existing else generated[:4]
    if existing:
        existing_keys = {_norm_stance(x["stance"]) for x in existing}
        if not any(_norm_stance(x["stance"]) not in existing_keys for x in stances):
            with SessionLocal() as s:
                _fail(s, lesson_id, 201, "未能补充新的视角（与现有视角重复），请调整修改指令后重试")
            return
    if len(stances) < 2:
        with SessionLocal() as s:
            _fail(s, lesson_id, 201, f"立场数不足（{len(stances)} < 2），请补充素材后重试")
        return
    stance_names = {x["stance"] for x in stances}
    cards = []
    # 全部素材都成为证据卡（不剔除）：idx 与 sources 列表严格对齐，
    # 否则学生提交的溯源会错位引用到错误素材；url + 完整摘录透传（学生要能读到史料）
    for i, p in enumerate(sources):
        assign = next((a for a in (pkg.get("assign") or []) if a.get("idx") == i), None)
        stance = assign.get("stance") if assign and assign.get("stance") in stance_names else "未分组"
        summary = str((assign or {}).get("summary") or "")[:24] or (p.get("excerpt") or "")[:24]
        cards.append({"idx": i, "stance": stance,
                      "summary": summary,
                      "title": p["title"] or f"素材{i + 1}", "author": p["author"],
                      "excerpt": (p.get("excerpt") or "")[:500],
                      "url": p.get("url") or "",
                      "authority_level": p["authority_level"]})
    with SessionLocal() as s:
        _set(s, _stage(s, lesson_id, 201), "done", output={"stances": len(stances), "cards": len(cards)})

    # 落库（单会话，全程保护）
    try:
        with SessionLocal() as s:
            _set(s, _stage(s, lesson_id, 202), "running")
            lesson = s.get(Lesson, lesson_id)
            # spec: product-review-gate——产物落草稿，正式列由审核 approve 写入
            from .product_gate import submit_draft
            if submit_draft(s, lesson, "inquiry", {
                "meta": {"title": f"{topic} · 深度探究"},
                "stances": stances,
                "cards": cards,
                "theme": (lesson.content_json or {}).get("theme") or "default",
                "src": f"证据卡取自本课件已审核素材（{len(cards)} 条），学生论证内容为其本人观点。",
            }) is None:
                pass  # 在途草稿互斥：已有待审草稿，本次产物未入队
            lesson.updated_at = _now()
            _set(s, _stage(s, lesson_id, 202), "done", output={"cards": len(cards)})
            s.commit()
    except Exception as e:  # noqa: BLE001
        with SessionLocal() as s:
            _fail(s, lesson_id, 202, f"落库失败: {e}")


