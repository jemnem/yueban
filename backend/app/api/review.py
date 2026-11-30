"""产物级审核 API（spec: product-review-gate，require_admin）：
GET  /api/review/{lesson_id}/products              四产物状态 + 正式/草稿内容（只读预览）
POST /api/review/{lesson_id}/{product}/approve     草稿原子切换为正式内容
POST /api/review/{lesson_id}/{product}/reject      草稿留档意见 → 以意见为 feedback 触发全新草稿

不变式（design D3）：驳回对象永远是草稿；正式内容只被 approve 写入；
同产物同时只允许一个 pending_review 草稿在途。
cloudbase 驱动：approve/withdraw 走 RPC/条件更新（完整迁移）；reject/regenerate
的派发依赖 pipeline（B5），统一 503 守卫。"""
from datetime import timedelta

from fastapi import APIRouter, BackgroundTasks, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import func, select

from ..config import settings
from ..db import SessionLocal
from ..models import ContentDraft, GenerationTask, InquiryCard, Lesson, Source, utcnow
from ..pipeline.facts import facts_summary
from ..pipeline.materials import (MIN_CHARS, MIN_SOURCES, any_generating, collecting,
                                  material_sufficient, material_stats, material_rev)
from ..pipeline.product_gate import (PRODUCT_FIELDS, PRODUCTS, REV_FIELDS, any_approved,
                                     approve_draft, _field, is_approved, latest_draft,
                                     pending_draft, reject_draft, stamp_material_rev,
                                     withdraw_product)

router = APIRouter(prefix="/api/review", tags=["review"])


def _cb_review():
    if settings.db_driver == "cloudbase":
        from ..storage_cb import review as cb_review
        return cb_review
    return None


def _get_lesson(s, lesson_id: str) -> Lesson:
    lesson = s.get(Lesson, lesson_id)
    if not lesson:
        raise HTTPException(404, "课件不存在")
    return lesson


def _require_product(product: str) -> None:
    if product not in PRODUCT_FIELDS:
        raise HTTPException(400, f"未知产物类型: {product}")


def _draft_view(d: ContentDraft | dict | None) -> dict | None:
    if d is None:
        return None
    return {"id": d["id"] if isinstance(d, dict) else d.id,
            "status": d["status"] if isinstance(d, dict) else d.status,
            "draft_json": d.get("draft_json") if isinstance(d, dict) else d.draft_json,
            "feedback_note": (d.get("feedback_note") if isinstance(d, dict) else d.feedback_note),
            "created_at": (d.get("created_at") if isinstance(d, dict) else d.created_at),
            "decided_at": (d.get("decided_at") if isinstance(d, dict) else d.decided_at)}


@router.get("/{lesson_id}/products")
def review_products(lesson_id: str, response: Response = None) -> dict:
    """审核面板数据源：四产物状态徽标 + 正式版/草稿版内容（只读）。"""
    response.headers["Cache-Control"] = "no-store"  # 状态流转频繁，严禁缓存
    cb = _cb_review()
    if cb is not None:
        from ..storage_cb.lessons import get as _get
        lesson = _get(lesson_id)
        if lesson is None:
            raise HTTPException(404, "课件不存在")
        now_iso = utcnow().isoformat()
        cb.heal_stale(lesson_id, (utcnow() - timedelta(minutes=15)).isoformat(), now_iso)
        items = []
        for product in PRODUCTS:
            status_col, json_col = PRODUCT_FIELDS[product]
            item = {
                "product": product,
                "status": lesson.get(status_col) or "draft",
                "formal_json": lesson.get(json_col),
                "approved": (lesson.get(status_col) or "") == "approved",
                "draft": _draft_view(cb.pending_draft(lesson_id, product)),
                "latest": _draft_view(cb.latest_draft(lesson_id, product)),
            }
            if product == "inquiry":
                # 玩家端（InquiryView）展示的是逐篇审核通过的 AI 观点，不是立场/证据卡原料
                cards = cb.approved_ai_cards(lesson_id)
                item["player_view"] = {"analyses": [{
                    "card_id": c["id"], "angle": c["stance"], "title": c["claim"],
                    "content": (c.get("evidence_json") or {}).get("content", ""),
                } for c in cards]}
            items.append(item)
        return {"lesson_id": lesson["id"], "topic": lesson["topic"],
                "is_published": bool(lesson.get("is_published")),
                "any_approved": any((lesson.get(c[0]) or "") == "approved" for c in cb.PRODUCT_COLS.values()),
                "products": items}
    with SessionLocal() as s:
        lesson = _get_lesson(s, lesson_id)
        # 预约超时自愈：重生成预约（draft_json=None）超过 15 分钟未履约（管线失败未清理）→ 标记失败
        stale = s.scalars(select(ContentDraft).where(
            ContentDraft.lesson_id == lesson_id, ContentDraft.status == "pending_review",
            ContentDraft.draft_json.is_(None),
            ContentDraft.created_at < utcnow() - timedelta(minutes=15))).all()
        for d in stale:
            d.status = "rejected"
            d.feedback_note = d.feedback_note or "生成超时失败"
            d.decided_at = utcnow()
        if stale:
            s.commit()
        items = []
        for product in PRODUCTS:
            status_col, json_col = PRODUCT_FIELDS[product]
            with_formal = product == "inquiry"  # inquiry 正式包在 lesson.inquiry_json
            item = {
                "product": product,
                "status": getattr(lesson, status_col) or "draft",
                "formal_json": getattr(lesson, json_col),
                "approved": (getattr(lesson, status_col) or "") == "approved",
                "draft": _draft_view(pending_draft(s, lesson_id, product)),
                "latest": _draft_view(latest_draft(s, lesson_id, product)),
            }
            if product == "inquiry":
                # 玩家端（InquiryView）展示的是逐篇审核通过的 AI 观点，不是立场/证据卡原料
                cards = s.scalars(select(InquiryCard).where(
                    InquiryCard.lesson_id == lesson_id, InquiryCard.origin == "ai",
                    InquiryCard.status == "approved").order_by(InquiryCard.created_at.desc())).all()
                item["player_view"] = {"analyses": [{
                    "card_id": c.id, "angle": c.stance, "title": c.claim,
                    "content": (c.evidence_json or {}).get("content", ""),
                } for c in cards]}
            items.append(item)
        return {"lesson_id": lesson.id, "topic": lesson.topic,
                "is_published": lesson.is_published,
                "any_approved": any_approved(lesson),
                "products": items}


@router.get("/{lesson_id}/workbench")
def review_workbench(lesson_id: str, response: Response = None) -> dict:
    """课件工作台聚合数据源：素材底座状态 + 四产物卡片状态 + 门禁可操作性。

    素材池是课题级持久化底座（sources 表），四个产物只读消费；
    此处把「底座 → 产物」的约束（素材条数、导读审核门禁、版本失配）一次性算好，
    前端只按 can_generate/block_reason 渲染，不再自己记规则。"""
    response.headers["Cache-Control"] = "no-store"
    cb = _cb_review()
    if cb is not None:
        from ..storage_cb.lessons import get as _get
        lesson = _get(lesson_id)
        if lesson is None:
            raise HTTPException(404, "课件不存在")
        from datetime import timedelta as _td
        cb.heal_stale(lesson_id, (utcnow() - _td(minutes=15)).isoformat(), utcnow().isoformat())
        n, chars = cb.material_stats(lesson_id)
        sufficient = material_sufficient(n, chars)
        rev = cb.material_rev(lesson)
        report = lesson.get("acquisition_json") or {}
        coverage = report.get("coverage") or []
        fetched_at = cb.latest_fetched_at(lesson_id)
        acq_rows = cb.acq_stages(lesson_id)
        collecting_now = cb.collecting(lesson_id)

        products = []
        for product in PRODUCTS:
            status = lesson.get(PRODUCT_FIELDS[product][0]) or "draft"
            draft = cb.pending_draft(lesson_id, product)
            approved = status == "approved"
            can_generate, reason = _gate_product(product, lesson, status, n, chars,
                                                 sufficient, draft)
            products.append({
                "product": product,
                "status": status,
                "approved": approved,
                # 新版本草稿已就绪（已通过产物也能有在途新版，审核时替换正式内容）
                "new_version_ready": bool(approved and draft is not None and draft.get("draft_json") is not None),
                "generating": status == "generating" or (draft is not None and draft.get("draft_json") is None),
                # 版本失配：通过时记录的素材版本 ≠ 当前版本
                "stale": bool(approved and (lesson.get(REV_FIELDS[product]) or "")
                              and lesson.get(REV_FIELDS[product]) != rev),
                "approved_rev": lesson.get(REV_FIELDS[product]) or "",
                "can_generate": can_generate,
                "block_reason": reason,
            })

        return {
            "lesson": {"id": lesson["id"], "topic": lesson["topic"],
                       "description": lesson.get("description") or "",
                       "is_published": bool(lesson.get("is_published")),
                       "status": lesson.get("status")},
            "materials": {
                "count": n,
                "total_chars": chars,
                "sufficient": sufficient,
                "rev": rev,
                "min_sources": MIN_SOURCES,
                "min_chars": MIN_CHARS,
                "coverage_total": len(coverage),
                "coverage_satisfied": sum(1 for c in coverage if c.get("verdict") == "satisfied"),
                "coverage_degraded": bool(report.get("coverage_degraded")),
                "dims_basic_missing": bool(report.get("dims_basic_missing")),
                "degraded": bool(report.get("degraded")),
                "acquired_at": fetched_at,
                "has_report": bool(report),
                "global_supplement": report.get("global_supplement"),
                # 事实基座摘要：与素材摘要同卡展示（工作台不出现第二层可见结构）
                "facts": cb.facts_summary(lesson),
            },
            "collection": {
                "collecting": collecting_now,
                # 事实抽取是独立工序：素材采集结束后仍可能单独重试
                "facts_extracting": any(t.get("stage") == 305 and t.get("status") == "running"
                                        for t in acq_rows),
                "stages": [{"stage": t.get("stage"), "status": t.get("status"),
                            "error": t.get("error") or "", "output": t.get("output_json")}
                           for t in acq_rows],
            },
            "busy": {"any_generating": any((lesson.get(c[0]) or "") == "generating"
                                           for c in cb.PRODUCT_COLS.values())},
            "approved_count": sum(1 for p in products if p["approved"]),
            "any_approved": any(p["approved"] for p in products),
            "products": products,
        }
    with SessionLocal() as s:
        lesson = _get_lesson(s, lesson_id)
        _heal_stale_reservations(s, lesson_id)
        n, chars = material_stats(lesson_id)
        sufficient = material_sufficient(n, chars)
        rev = material_rev(lesson_id)
        report = lesson.acquisition_json or {}
        coverage = report.get("coverage") or []
        fetched_at = s.scalar(select(func.max(Source.fetched_at)).where(
            Source.lesson_id == lesson_id, Source.excluded.is_(False)))
        acq_stages = s.scalars(
            select(GenerationTask)
            .where(GenerationTask.lesson_id == lesson_id,
                   GenerationTask.stage.between(300, 399))
            .order_by(GenerationTask.stage)).all()
        collecting_now = collecting(lesson_id)

        products = []
        for product in PRODUCTS:
            status = getattr(lesson, PRODUCT_FIELDS[product][0]) or "draft"
            draft = pending_draft(s, lesson_id, product)
            approved = status == "approved"
            can_generate, reason = _gate_product(product, lesson, status, n, chars, sufficient, draft)
            products.append({
                "product": product,
                "status": status,
                "approved": approved,
                # 新版本草稿已就绪（已通过产物也能有在途新版，审核时替换正式内容）
                "new_version_ready": bool(approved and draft is not None and draft.draft_json is not None),
                "generating": status == "generating" or (draft is not None and draft.draft_json is None),
                # 版本失配：通过时记录的素材版本 ≠ 当前版本
                "stale": bool(approved and (getattr(lesson, REV_FIELDS[product]) or "")
                              and getattr(lesson, REV_FIELDS[product]) != rev),
                "approved_rev": getattr(lesson, REV_FIELDS[product]) or "",
                "can_generate": can_generate,
                "block_reason": reason,
            })

        return {
            "lesson": {"id": lesson.id, "topic": lesson.topic,
                       "description": lesson.description or "",
                       "is_published": bool(lesson.is_published),
                       "status": lesson.status},
            "materials": {
                "count": n,
                "total_chars": chars,
                "sufficient": sufficient,
                "rev": rev,
                "min_sources": MIN_SOURCES,
                "min_chars": MIN_CHARS,
                "coverage_total": len(coverage),
                "coverage_satisfied": sum(1 for c in coverage if c.get("verdict") == "satisfied"),
                "coverage_degraded": bool(report.get("coverage_degraded")),
                "dims_basic_missing": bool(report.get("dims_basic_missing")),
                "degraded": bool(report.get("degraded")),
                "acquired_at": fetched_at,
                "has_report": bool(report),
                "global_supplement": report.get("global_supplement"),
                # 事实基座摘要：与素材摘要同卡展示（工作台不出现第二层可见结构）
                "facts": facts_summary(lesson_id),
            },
            "collection": {
                "collecting": collecting_now,
                # 事实抽取是独立工序：素材采集结束后仍可能单独重试
                "facts_extracting": any(t.stage == 305 and t.status == "running" for t in acq_stages),
                "stages": [{"stage": t.stage, "status": t.status, "error": t.error,
                            "output": t.output_json} for t in acq_stages],
            },
            "busy": {"any_generating": any_generating(lesson)},
            "approved_count": sum(1 for p in products if p["approved"]),
            "any_approved": any_approved(lesson),
            "products": products,
        }


def _draft_json(d) -> dict | None:
    """草稿内容兼容两种形态：ORM 对象 / REST dict 行。"""
    return d.get("draft_json") if isinstance(d, dict) else d.draft_json


def _gate_product(product: str, lesson, status: str, n: int, chars: int,
                  sufficient: bool, draft) -> tuple[bool, str]:
    """生成按钮的可操作性判定（与后端各生成端点的守卫同值域）。
    lesson / draft 兼容 ORM 对象与 REST dict 两种形态。

    素材门槛 = 条数 ≥5 且 总摘录 ≥3000 字；全网补检后仍不足则四个产物都禁用。"""
    if status == "generating" or (draft is not None and _draft_json(draft) is None):
        return False, "生成中"
    short = f"素材不足（{n} 条 / {chars} 字，需 ≥{MIN_SOURCES} 条且 ≥{MIN_CHARS} 字）"
    if product == "content":
        if status in ("pending_review", "approved"):
            return False, "已生成，请审核"
        if not sufficient:
            return False, short
        return True, ""
    # 沙盘 / 剧本杀 / 深度探究：与导读平级，只看素材底座就绪
    if not sufficient:
        return False, short
    if status in ("", "draft", "failed"):
        return True, ""
    return False, "已生成，请审核"


PROGRESS_STAGES: dict[str, list[tuple[int, str]]] = {
    "content": [(0, "课题解析"), (1, "素材采集"), (2, "素材审核"), (3, "事实抽取"),
                (4, "知识图谱"), (5, "史实核对"), (6, "观点聚类"),
                (8, "主题选择"), (9, "适宜性审核"), (10, "结构校验")],
    "sandbox": [(101, "决策点抽取"), (102, "态势与分支"), (103, "复盘与审核"), (104, "落库")],
    "script": [(400, "角色挖掘"), (401, "角色与幕次"), (402, "分支与结局"),
               (403, "适宜性审核"), (404, "落库")],
    "inquiry": [(201, "立场与证据"), (202, "卡片落库")],
}


@router.get("/{lesson_id}/progress")
def review_progress(lesson_id: str, product: str, response: Response = None) -> dict:
    """产物生成进度：返回该产物的工序节点、状态与输出摘要（产物页轮询用）。"""
    response.headers["Cache-Control"] = "no-store"
    _require_product(product)
    nodes = PROGRESS_STAGES[product]
    stages = [{"stage": n, "label": label, "status": "pending", "output": None, "error": ""}
              for n, label in nodes]
    by_stage = {x["stage"]: x for x in stages}
    has_content = False
    cb = _cb_review()
    if cb is not None:
        from ..storage_cb.lessons import get as _get
        lesson = _get(lesson_id)
        if lesson is None:
            raise HTTPException(404, "课件不存在")
        _, json_col = PRODUCT_FIELDS[product]
        pending = cb.pending_draft(lesson_id, product)
        has_content = lesson.get(json_col) is not None or (
            pending is not None and pending.get("draft_json") is not None)
        rows = cb.tasks_in(lesson_id, [n for n, _ in nodes])
        for t in rows:
            item = by_stage.get(t.get("stage"))
            if item is None:
                continue
            item["status"] = t.get("status")
            item["output"] = t.get("output_json")
            item["error"] = t.get("error") or ""
    else:
        with SessionLocal() as s:
            lesson = _get_lesson(s, lesson_id)
            _, json_col = PRODUCT_FIELDS[product]
            pending = pending_draft(s, lesson_id, product)
            has_content = getattr(lesson, json_col) is not None or (
                pending is not None and pending.draft_json is not None)
            rows = s.scalars(select(GenerationTask).where(
                GenerationTask.lesson_id == lesson_id,
                GenerationTask.stage.in_([n for n, _ in nodes])).order_by(GenerationTask.stage)).all()
            for t in rows:
                item = by_stage.get(t.stage)
                if item is None:
                    continue
                item["status"] = t.status
                item["output"] = t.output_json
                item["error"] = t.error or ""
    done = sum(1 for x in stages if x["status"] == "done")
    running = next((x for x in stages if x["status"] == "running"), None)
    failed = next((x for x in stages if x["status"] == "failed"), None)
    return {
        "product": product,
        "done": done,
        "total": len(stages),
        "has_content": has_content,
        "current_label": (running or failed or next((x for x in reversed(stages) if x["status"] == "done"), None) or stages[0])["label"],
        "failed": failed is not None,
        "running": running is not None,
        "stages": stages,
    }


def _heal_stale_reservations(s, lesson_id: str) -> None:
    """预约草稿超时自愈（与 review_products 同一规则）：
    重生成预约（draft_json=None）超 15 分钟未履约 → 标记失败，避免永久「生成中」。"""
    stale = s.scalars(select(ContentDraft).where(
        ContentDraft.lesson_id == lesson_id, ContentDraft.status == "pending_review",
        ContentDraft.draft_json.is_(None),
        ContentDraft.created_at < utcnow() - timedelta(minutes=15))).all()
    for d in stale:
        d.status = "rejected"
        d.feedback_note = d.feedback_note or "生成超时失败"
        d.decided_at = utcnow()
    if stale:
        s.commit()


class RejectBody(BaseModel):
    note: str


DEFAULT_REGEN_NOTES = {
    ("script", "patch"): "保持当前剧本的结构与角色不变，优化台词与场景衔接。",
    ("script", "rewrite"): "不额外改动，按原有方法基于当前素材重新生成完整剧本。",
    ("sandbox", "patch"): "保持当前沙盘结构与节点不变，优化推演逻辑与文案。",
    ("sandbox", "rewrite"): "不额外改动，按原有方法基于当前素材重新生成沙盘。",
    ("inquiry", "append"): "补充与现有视角角度不同的新视角，不改动已有视角与观点。",
    ("content", "rewrite"): "不额外改动，按原有方法重新生成导读。",
}


def _dispatch_regen(background_tasks: BackgroundTasks, lesson_id: str, product: str, note: str,
                    mode: str = "rewrite", base_script: dict | None = None,
                    base_json: dict | None = None, keep_candidates: bool = True) -> str:
    """四路分发：驳回重生成的 feedback 回喂对应 runner（design D3）。
    mode=patch 时以当前内容（base_script / base_json）为基底做局部调整，
    mode=rewrite 时丢弃当前结构整篇重写；两种模式都把提示词作为全局约束传给流水线。
    keep_candidates=True 复用已核验角色（script 局部调整/驳回）；False 重新筛角色（整篇重写）。"""
    from ..pipeline.runner import reset_stages

    # 空提示词给一句兜底语义，避免模型把“没有要求”误解成“随便改”
    note = (note or "").strip() or DEFAULT_REGEN_NOTES.get(
        (product, mode), "不额外改动，按原有方法重新生成。")

    # 重生成前清空该产物段的历史工序行，避免进度条重放上一轮 done。
    # 剧本杀复用候选时保留 400（角色候选缓存）；整篇重写则连 400 一起重跑。
    ranges = {"script": ((401, 499) if keep_candidates else (400, 499)),
              "sandbox": (100, 199), "inquiry": (200, 298), "content": (0, 99)}
    reset_stages(lesson_id, *ranges[product])
    if product == "script":
        from ..pipeline.script_runner import run_script_pipeline

        def job():
            try:
                run_script_pipeline(lesson_id, feedback=note, reuse_candidates=keep_candidates,
                                    mode=mode, base_script=base_script)
            except Exception as e:  # noqa: BLE001
                from ..pipeline.script_runner import fail_script
                fail_script(lesson_id, str(e))

        background_tasks.add_task(job)
        return "script_pipeline"
    if product == "sandbox":
        from ..pipeline.sandbox_runner import fail_sandbox, run_sandbox_pipeline

        def job():
            try:
                run_sandbox_pipeline(lesson_id, feedback=note, mode=mode, base=base_json)
            except Exception as e:  # noqa: BLE001
                fail_sandbox(lesson_id, str(e))

        background_tasks.add_task(job)
        return "sandbox_pipeline"
    if product == "inquiry":
        from ..pipeline.inquiry_runner import fail_inquiry, run_inquiry_pipeline

        def job():
            try:
                run_inquiry_pipeline(lesson_id, feedback=note, mode=mode, base=base_json)
            except Exception as e:  # noqa: BLE001
                fail_inquiry(lesson_id, str(e))

        background_tasks.add_task(job)
        return "inquiry_pipeline"
    # content（导读）：重跑主管线（11 阶段，含采集复用）；提示词仅作用于问题设计。
    # audit_sources=False：重新生成不复核/删除素材，避免改变素材版本牵连其他已通过产物
    from ..pipeline.runner import run_pipeline

    background_tasks.add_task(run_pipeline, lesson_id, feedback=note, audit_sources=False)
    return "main_pipeline"


@router.post("/{lesson_id}/{product}/approve")
def review_approve(lesson_id: str, product: str) -> dict:
    _require_product(product)
    cb = _cb_review()
    if cb is not None:
        from ..storage_cb.lessons import get as _get
        lesson = _get(lesson_id)
        if lesson is None:
            raise HTTPException(404, "课件不存在")
        now_iso = utcnow().isoformat()
        cb.approve(lesson_id, product, cb.material_rev(lesson), now_iso)
        return {"lesson_id": lesson_id, "product": product,
                "status": "approved", "approved_at": now_iso}
    with SessionLocal() as s:
        lesson = _get_lesson(s, lesson_id)
        pending = pending_draft(s, lesson_id, product)
        if pending is not None:
            try:
                approve_draft(s, lesson, product)
            except ValueError as e:
                raise HTTPException(400, str(e))
        elif ((getattr(lesson, PRODUCT_FIELDS[product][0]) or "") == "pending_review"
              and _field(lesson, product, "json") is not None):
            # 已撤回产物（内容在正式列，无草稿）：审核通过 = 状态回 approved + 重盖素材版本
            setattr(lesson, PRODUCT_FIELDS[product][0], "approved")
            setattr(lesson, REV_FIELDS[product], stamp_material_rev(lesson_id, product))
        else:
            raise HTTPException(400, f"{product} 无可审核内容")
        s.commit()
        return {"lesson_id": lesson.id, "product": product,
                "status": "approved", "approved_at": utcnow()}


@router.post("/{lesson_id}/{product}/reject")
def review_reject(lesson_id: str, product: str, body: RejectBody,
                  background_tasks: BackgroundTasks) -> dict:
    _require_product(product)
    note = (body.note or "").strip()
    if not note:
        raise HTTPException(400, "驳回意见必填（将作为 AI 重写要求）")
    cb = _cb_review()
    if cb is not None:
        # 驳回留档（reject_product RPC，原子）：未过审产物置 generating；
        # 已通过产物保持 approved（旧版继续可见可玩），RPC 补预约草稿表征「新版在途」
        now_iso = utcnow().isoformat()
        result = cb.reject(lesson_id, product, note, now_iso)
        engine = _dispatch_regen(background_tasks, lesson_id, product, note)
        return {"lesson_id": lesson_id, "product": product,
                "status": "generating", "engine": engine, "feedback_note": note,
                "reservation": result}
    with SessionLocal() as s:
        lesson = _get_lesson(s, lesson_id)
        if pending_draft(s, lesson_id, product) is None:
            raise HTTPException(400, f"{product} 无在途待审草稿")
        reject_draft(s, lesson, product, note)
        # 驳回后进入重生成：未过审产物置 generating；已通过产物保持 approved（旧版继续可见可玩），
        # 补一个预约草稿表征「新版在途」，供产物页展示新版生成中
        if not is_approved(lesson, product):
            setattr(lesson, PRODUCT_FIELDS[product][0], "generating")
        else:
            s.flush()
            s.add(ContentDraft(lesson_id=lesson_id, product=product, draft_json=None,
                               status="pending_review", feedback_note=note))
        s.commit()
        lesson_id_str = lesson.id

    engine = _dispatch_regen(background_tasks, lesson_id, product, note)
    return {"lesson_id": lesson_id_str, "product": product,
            "status": "generating", "engine": engine, "feedback_note": note}


class RegenerateBody(BaseModel):
    note: str = ""  # 选填：空则按产物/模式的默认语义重做
    mode: str = "rewrite"  # script: patch=基于当前剧本局部调整 / rewrite=整篇重写


def _rest_regen_reserve(lesson_id: str, product: str, note: str) -> None:
    """REST 顺序实现重生成预约流转（对齐 SQLA 事务语义；单 worker 下竞争窗口等价）：
    - 在途内容草稿 → 留档 rejected；未过审产物置 generating / 已过审补预约草稿
    - approved → 预约新草稿（正式列不动，旧版保持可见可玩）
    - pending_review 无草稿（撤回回来的正式内容）→ 预约 + generating"""
    from ..storage_cb import client
    from ..storage_cb.review import DRAFTS, PRODUCT_COLS, insert_reservation, pending_draft as _cb_pending
    from ..pipeline import store as _store

    lesson = _store.get_lesson(lesson_id)
    if lesson is None:
        raise HTTPException(404, "课件不存在")
    status_col = PRODUCT_COLS[product][0]
    cur = lesson.get(status_col) or ""
    approved = cur == "approved"
    now_iso = utcnow().isoformat()
    pending = _cb_pending(lesson_id, product)
    if pending is not None:
        if pending.get("draft_json") is None:
            raise HTTPException(409, "上一版仍在生成中，请稍后再试")
        # 当前待审内容留档 → 以提示词重生成全新内容
        client.update(DRAFTS, filters={"id": "eq.%s" % pending["id"]},
                      payload={"status": "rejected", "feedback_note": note,
                               "decided_at": now_iso})
        if not approved:
            client.update("lessons", filters={"id": f"eq.{lesson_id}"},
                          payload={status_col: "generating", "updated_at": now_iso})
        else:
            insert_reservation(lesson_id, product, note, now_iso)
        return
    if approved:
        # 已通过：预约新草稿，正式列与 approved 状态均不动（旧版保持可见可玩）
        insert_reservation(lesson_id, product, note, now_iso)
        return
    if cur != "pending_review":
        raise HTTPException(400, "产物不在待审核状态（未生成或已下线，请走产物页生成入口）")
    # 无草稿（撤回回来的正式内容）：直接预约重生成
    insert_reservation(lesson_id, product, note, now_iso)
    client.update("lessons", filters={"id": f"eq.{lesson_id}"},
                  payload={status_col: "generating", "updated_at": now_iso})


@router.post("/{lesson_id}/{product}/regenerate")
def review_regenerate(lesson_id: str, product: str, body: RegenerateBody,
                      background_tasks: BackgroundTasks) -> dict:
    """重新生成（提示词作为全局约束贯穿流水线）：
    - script 支持 mode=patch（以当前剧本为基底局部调整）或 rewrite（整篇重写）
    - pending_review 且有在途内容草稿：旧草稿留档 → 以提示词重生成
    - pending_review 且无草稿（已撤回的已通过产物）：当前内容即正式列，重生成产出新草稿
    - approved：预约新草稿，正式版继续对用户可见（新版通过后原子替换，spec 重生成②）"""
    _require_product(product)
    note = (body.note or "").strip()  # 选填：不填按默认语义重做，填了作为全局约束贯穿流水线
    mode = (body.mode or "rewrite").strip().lower()
    if mode not in ("patch", "rewrite"):
        raise HTTPException(400, "mode 仅支持 patch / rewrite")
    if product == "content":
        # 导读正文由已核验史料自动组装，没有可被提示词改写的段落，只支持整篇重新生成
        mode = "rewrite"
    if product == "inquiry":
        # 深度探究不再区分模式：重新生成视角 = 以当前视角卡包为基底做增量补充
        mode = "append"
    base_script = None
    base_json = None
    cb = _cb_review()
    if cb is not None:
        if mode in ("patch", "append"):
            # 基底：优先用户当前正在看的在途草稿，其次正式列
            from ..pipeline import store as _store
            from ..storage_cb.review import PRODUCT_COLS
            lesson = _store.get_lesson(lesson_id)
            if lesson is None:
                raise HTTPException(404, "课件不存在")
            pending = cb.pending_draft(lesson_id, product)
            json_col = PRODUCT_COLS[product][1]
            base = (_draft_json(pending) if pending is not None else None) \
                or lesson.get(json_col)
            if not isinstance(base, dict) or not base:
                msg = ("当前还没有视角卡包，请先完成首次生成" if product == "inquiry"
                       else "当前没有可局部调整的内容，请改用「重新生成」")
                raise HTTPException(400, msg)
            if product == "script":
                base_script = base
            else:
                base_json = base
        _rest_regen_reserve(lesson_id, product, note)
        _dispatch_regen(background_tasks, lesson_id, product, note, mode=mode,
                        base_script=base_script, base_json=base_json,
                        keep_candidates=(mode == "patch"))
        return {"lesson_id": lesson_id, "product": product,
                "status": "generating", "engine": "dispatched", "feedback_note": note, "mode": mode}
    with SessionLocal() as s:
        lesson = _get_lesson(s, lesson_id)
        approved = is_approved(lesson, product)
        pending = pending_draft(s, lesson_id, product)
        # 基底：优先用户当前正在看的在途草稿，其次正式列；在 reject/预约新草稿前捕获
        if mode in ("patch", "append"):
            base = (pending.draft_json if pending is not None and pending.draft_json
                    else _field(lesson, product, "json"))
            if not isinstance(base, dict) or not base:
                msg = ("当前还没有视角卡包，请先完成首次生成" if product == "inquiry"
                       else "当前没有可局部调整的内容，请改用「重新生成」")
                raise HTTPException(400, msg)
            if product == "script":
                base_script = base
            else:
                base_json = base
        if pending is not None:
            if pending.draft_json is None:
                raise HTTPException(409, "上一版仍在生成中，请稍后再试")
            # 当前待审内容留档 → 以提示词重生成全新内容
            reject_draft(s, lesson, product, note)
            if not approved:
                setattr(lesson, PRODUCT_FIELDS[product][0], "generating")
            else:
                s.flush()
                s.add(ContentDraft(lesson_id=lesson_id, product=product, draft_json=None,
                                   status="pending_review", feedback_note=note))
            s.commit()
        elif approved:
            # 已通过：预约新草稿，正式列与 approved 状态均不动（旧版保持可见可玩）
            s.add(ContentDraft(lesson_id=lesson_id, product=product, draft_json=None,
                               status="pending_review", feedback_note=note))
            s.commit()
        elif (getattr(lesson, PRODUCT_FIELDS[product][0]) or "") != "pending_review":
            raise HTTPException(400, "产物不在待审核状态（未生成或已下线，请走产物页生成入口）")
        else:
            # 无草稿（撤回回来的正式内容）：直接预约重生成
            s.add(ContentDraft(lesson_id=lesson_id, product=product, draft_json=None,
                               status="pending_review", feedback_note=note))
            setattr(lesson, PRODUCT_FIELDS[product][0], "generating")
            s.commit()

    _dispatch_regen(background_tasks, lesson_id, product, note, mode=mode,
                    base_script=base_script, base_json=base_json,
                    keep_candidates=(mode == "patch"))
    return {"lesson_id": lesson.id, "product": product,
            "status": "generating", "engine": "dispatched", "feedback_note": note, "mode": mode}


@router.post("/{lesson_id}/{product}/withdraw")
def review_withdraw(lesson_id: str, product: str) -> dict:
    """撤回：approved → draft。正式内容保留，闸门即时对用户隐藏（spec: 撤回与恢复）。"""
    _require_product(product)
    cb = _cb_review()
    if cb is not None:
        from ..storage_cb.lessons import get as _get
        if _get(lesson_id) is None:
            raise HTTPException(404, "课件不存在")
        cb.withdraw(lesson_id, product, utcnow().isoformat())
        return {"lesson_id": lesson_id, "product": product, "status": "pending_review"}
    with SessionLocal() as s:
        lesson = _get_lesson(s, lesson_id)
        try:
            withdraw_product(s, lesson, product)
            s.commit()
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"lesson_id": lesson.id, "product": product, "status": "pending_review"}


class RegenerateAllBody(BaseModel):
    note: str = "基于最新素材重新生成"
    products: list[str] | None = None


@router.post("/{lesson_id}/regenerate-all")
def review_regenerate_all(lesson_id: str, body: RegenerateAllBody,
                          background_tasks: BackgroundTasks) -> dict:
    """素材更新后的批量重建：逐个产物撤回 → 预约草稿 → 派发管线。

    约束（与单产物重生成一致，避免撞在途草稿）：
    - 已通过 → 先撤回（生成期间对玩家暂时不可见，重新审核通过后恢复）；
    - 四产物平级，批量重建彼此互不阻塞（各自只看素材池）；
    - 未生成过的产物不批量代劳（素材就绪后由各自卡片单独发起）。"""
    note = (body.note or "").strip() or "基于最新素材重新生成"
    targets = [p for p in (body.products or list(PRODUCTS)) if p in PRODUCT_FIELDS]
    cb = _cb_review()
    dispatched: list[str] = []
    skipped: list[dict] = []
    if cb is not None:
        from ..storage_cb import client
        from ..storage_cb.review import PRODUCT_COLS, pending_draft as _cb_pending
        from ..pipeline import store as _store

        lesson = _store.get_lesson(lesson_id)
        if lesson is None:
            raise HTTPException(404, "课件不存在")
        now_iso = utcnow().isoformat()
        statuses = {p: (lesson.get(PRODUCT_COLS[p][0]) or "") for p in targets}
        for product in targets:
            status_col = PRODUCT_COLS[product][0]
            status = statuses[product]
            if status == "generating":
                skipped.append({"product": product, "reason": "正在生成中"})
                continue
            if status == "approved":
                # 撤回（条件更新防竞态，同 cb.withdraw）
                rows = client.update("lessons",
                                     filters={"id": f"eq.{lesson_id}",
                                              status_col: "eq.approved"},
                                     payload={status_col: "pending_review",
                                              "updated_at": now_iso})
                if rows:
                    status = "pending_review"
                    statuses[product] = status
            if status == "":
                skipped.append({"product": product, "reason": "尚未生成，请单独发起"})
                continue
            if status not in ("pending_review", "failed"):
                skipped.append({"product": product, "reason": "状态不支持重新生成"})
                continue
            pending = _cb_pending(lesson_id, product)
            if pending is not None and pending.get("draft_json") is None:
                skipped.append({"product": product, "reason": "上一版仍在生成"})
                continue
            if pending is not None:
                client.update("content_drafts",
                              filters={"id": "eq.%s" % pending["id"]},
                              payload={"status": "rejected", "feedback_note": note,
                                       "decided_at": now_iso})
            if _cb_pending(lesson_id, product) is None:
                cb.insert_reservation(lesson_id, product, note, now_iso)
            client.update("lessons", filters={"id": f"eq.{lesson_id}"},
                          payload={status_col: "generating", "updated_at": now_iso})
            statuses[product] = "generating"
            dispatched.append(product)
    else:
        with SessionLocal() as s:
            lesson = _get_lesson(s, lesson_id)
            for product in targets:
                status = getattr(lesson, PRODUCT_FIELDS[product][0]) or ""
                if status == "generating":
                    skipped.append({"product": product, "reason": "正在生成中"})
                    continue
                if status == "approved":
                    withdraw_product(s, lesson, product)
                    status = "pending_review"
                if status == "":
                    skipped.append({"product": product, "reason": "尚未生成，请单独发起"})
                    continue
                if status not in ("pending_review", "failed"):
                    skipped.append({"product": product, "reason": "状态不支持重新生成"})
                    continue
                pending = pending_draft(s, lesson_id, product)
                if pending is not None and pending.draft_json is None:
                    skipped.append({"product": product, "reason": "上一版仍在生成"})
                    continue
                if pending is not None:
                    reject_draft(s, lesson, product, note)
                if pending_draft(s, lesson_id, product) is None:
                    s.add(ContentDraft(lesson_id=lesson_id, product=product, draft_json=None,
                                       status="pending_review", feedback_note=note))
                setattr(lesson, PRODUCT_FIELDS[product][0], "generating")
                dispatched.append(product)
            s.commit()

    for product in dispatched:
        _dispatch_regen(background_tasks, lesson_id, product, note)
    return {"dispatched": dispatched, "skipped": skipped, "note": note}



