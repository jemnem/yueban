"""API：剧本杀生成与查询 + 人工审核流（spec: script-content，design D3 状态机）
状态机："" / draft → generating → pending_review → (approved | failed)。AI 初稿在 content_drafts 表流转；画布仅编辑 approved 正式版。
pending_review 对学生不可见（前端按 GET 返回的 status 判定，约定：仅 status=="approved" 可展示剧本数据）。
画布保存（spec: add-script-branch-canvas D5）：整体回写 + 重校验 + 回到 pending_review 重新过审。
"""
from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select, update

import logging

from ..config import settings
from ..db import SessionLocal
from ..models import GenerationTask, Lesson, Source
from .lessons import now as _now

router = APIRouter(prefix="/api/lessons", tags=["script"])


def _cb_review():
    if settings.db_driver == "cloudbase":
        from ..storage_cb import review as cb_review
        return cb_review
    return None

_CANVAS_EDITABLE = ("approved", "failed")  # spec: product-review-gate：AI 初稿在草稿表只读预览，画布仅精修正式版（failed 且有 script_json = 恢复编辑）


def _get_lesson(s, lesson_id: str) -> Lesson:
    lesson = s.get(Lesson, lesson_id)
    if not lesson:
        raise HTTPException(404, "lesson 不存在")
    return lesson


def _canvas_lesson(s, lesson_id: str) -> Lesson:
    """画布操作的剧本前置校验：存在 + 状态可编辑 + 有剧本数据。
    failed 且已有 script_json 也放行——内容是上次定稿，重跑失败不应锁死已有成果（编辑即审核）。"""
    lesson = _get_lesson(s, lesson_id)
    if lesson.script_status not in _CANVAS_EDITABLE or not lesson.script_json:
        raise HTTPException(400, f"剧本未就绪，画布仅可编辑 approved/failed 的正式版剧本（当前 {lesson.script_status or 'draft'}）")
    return lesson


def _lesson_sources(s, lesson_id: str) -> list[dict]:
    rows = s.scalars(select(Source).where(Source.lesson_id == lesson_id, Source.excluded.is_(False)).order_by(Source.id)).all()
    return [{"id": r.id, "title": r.title, "author": r.author, "excerpt": r.excerpt,
             "authority_level": r.authority_level, "url": r.url} for r in rows]


@router.post("/{lesson_id}/script", status_code=202)
def generate_script(lesson_id: str, background_tasks: BackgroundTasks):
    """触发生成剧本杀（课件须 ready；生成中 409）"""
    from ..pipeline import store
    from ..pipeline.materials import MIN_SOURCES, collecting, count_sources
    from ..pipeline.runner import reset_stages
    from ..pipeline.script_runner import run_script_pipeline

    # 四产物平级：生成只看素材底座就绪，不看导读状态
    lesson = store.get_lesson(lesson_id)
    if not lesson:
        raise HTTPException(404, "lesson 不存在")
    if collecting(lesson_id):
        raise HTTPException(409, "素材采集中，请稍后再生成剧本杀")
    n = count_sources(lesson_id)
    if n < MIN_SOURCES:
        raise HTTPException(400, f"素材不足（当前 {n} 条，至少需要 {MIN_SOURCES} 条），请先在素材底座补采")
    # 原子抢占（P1 竞态修复）：check-then-set 在并发双击下双方都能通过 → 双流水线撞
    # GenerationTask 唯一约束卡死 generating；UPDATE ... WHERE 守卫保证只有一个胜者
    if settings.db_driver == "cloudbase":
        from ..storage_cb import client
        claimed = bool(client.update(
            "lessons",
            filters={"id": f"eq.{lesson_id}",
                     "or": "(script_status.neq.generating,script_status.is.null)"},
            payload={"script_status": "generating"}))
    else:
        with SessionLocal() as s:
            claimed = s.execute(
                update(Lesson)
                .where(Lesson.id == lesson_id,
                       func.coalesce(Lesson.script_status, "") != "generating")
                .values(script_status="generating"))
            s.commit()
            claimed = claimed.rowcount > 0
    if not claimed:
        raise HTTPException(409, "剧本杀正在生成中")
    reset_stages(lesson_id, 400, 499)  # 清剧本杀工序行（防进度条重放上一轮 done）

    def job():
        try:
            run_script_pipeline(lesson_id)
        except Exception as e:  # noqa: BLE001  后台线程异常兜底：标记失败，绝不静默挂死
            from ..pipeline.script_runner import fail_script
            fail_script(lesson_id, str(e))

    background_tasks.add_task(job)
    return {"accepted": True, "estimated_seconds": 120}


@router.get("/{lesson_id}/script")
def get_script(lesson_id: str):
    """剧本杀状态 + 数据（老师审核界面与前端轮询共用；status 由调用方判定学生可见性）。
    spec: product-review-gate——pending_review 时返回在途草稿内容（审核即审草稿）；
    approved/failed 返回正式 script_json。"""
    cb = _cb_review()
    if cb is not None:
        from ..storage_cb.lessons import get as _get
        lesson = _get(lesson_id)
        if lesson is None:
            raise HTTPException(404, "lesson 不存在")
        from ..pipeline.store import heal_stale_script_stages
        heal_stale_script_stages(lesson_id)  # 惰性自愈孤儿 running（服务重启/超时中断）
        status = lesson.get("script_status") or "draft"
        script = lesson.get("script_json")
        if status == "pending_review":
            draft = cb.pending_draft(lesson_id, "script")
            if draft is not None:
                script = draft.get("draft_json")
        tasks = cb.script_stages(lesson_id)
        return {
            "lesson_id": lesson_id,
            "status": status,
            "script": script,
            "updated_at": lesson.get("updated_at"),
            "script_version": lesson.get("script_version") or 0,
            "stages": [{"stage": t.get("stage"), "status": t.get("status"),
                        "error": t.get("error") or ""} for t in tasks],
        }
    with SessionLocal() as s:
        lesson = _get_lesson(s, lesson_id)
        status = lesson.script_status or "draft"
        script = lesson.script_json
        if status == "pending_review":
            from ..pipeline.product_gate import pending_draft
            draft = pending_draft(s, lesson_id, "script")
            if draft is not None:
                script = draft.draft_json
        from ..pipeline.store import heal_stale_script_stages
        heal_stale_script_stages(lesson_id)  # 惰性自愈孤儿 running（服务重启/超时中断）
        tasks = s.scalars(
            select(GenerationTask)
            .where(GenerationTask.lesson_id == lesson_id, GenerationTask.stage >= 400)
            .order_by(GenerationTask.stage)
        ).all()
        return {
            "lesson_id": lesson_id,
            "status": status,
            "script": script,
            "updated_at": lesson.updated_at,
            "script_version": lesson.script_version or 0,
            "stages": [{"stage": t.stage, "status": t.status, "error": t.error} for t in tasks],
        }


class ReviewBody(BaseModel):
    action: str  # approve | reject
    note: str | None = None


@router.post("/{lesson_id}/script/review")
def review_script(lesson_id: str, body: ReviewBody, background_tasks: BackgroundTasks):
    """人工审核（spec: product-review-gate D3：增量式草稿制）：
    approve → 在途草稿原子切换为正式内容（script_status=approved）；
    reject → 草稿置 rejected 留档意见，以 note 为 feedback 后台重跑 S2-S4 产出全新草稿
    （1 次封顶：草稿带 review_rejected 标记再次 reject → failed，仅可手动重试）。
    正式内容全程不被修改——驳回的永远是草稿。前端轮询 GET /script 取进度。"""
    from ..pipeline.script_runner import run_script_pipeline

    if body.action not in ("approve", "reject"):
        raise HTTPException(400, "action 需为 approve 或 reject")
    cb = _cb_review()
    if cb is not None:
        from ..storage_cb.lessons import get as _get
        lesson = _get(lesson_id)
        if lesson is None:
            raise HTTPException(404, "lesson 不存在")
        draft = cb.pending_draft(lesson_id, "script")
        if (lesson.get("script_status") or "") != "pending_review" or draft is None:
            raise HTTPException(400, f"剧本不在待审核状态（当前 {lesson.get('script_status') or 'draft'}）")
        if body.action == "approve":
            from ..storage_cb.review import material_rev
            cb.approve(lesson_id, "script", material_rev(lesson), _now().isoformat())
            try:  # ops-mvp1 上架钩子（cloudbase 轨，无对应任务时静默）
                from ..storage_cb import ops as cb_ops
                cb_ops.on_script_approved(lesson_id)
            except Exception:
                logging.getLogger(__name__).exception("ops on_script_approved 失败 lesson=%s", lesson_id)
            return {"status": "approved"}
        # reject：封顶/重跑（pipeline 已迁移，顺序实现）
        from ..storage_cb import client as cb_client

        note = body.note or "审核未通过，请整改"
        now_iso = _now().isoformat()
        draft_payload = {"status": "rejected", "feedback_note": note, "decided_at": now_iso}
        try:  # ops-mvp1 打回钩子（cloudbase 轨）
            from ..storage_cb import ops as cb_ops
            cb_ops.on_script_rejected(lesson_id)
        except Exception:
            logging.getLogger(__name__).exception("ops on_script_rejected 失败 lesson=%s", lesson_id)
        if (draft.get("draft_json") or {}).get("review_rejected"):
            # 已打回过一次 → failed（封顶）
            cb_client.update("lessons", filters={"id": f"eq.{lesson_id}"},
                             payload={"script_status": "failed", "updated_at": now_iso})
            cb_client.update("content_drafts", filters={"id": f"eq.{draft['id']}"},
                             payload=draft_payload)
            return {"status": "failed"}
        cb_client.update("content_drafts", filters={"id": f"eq.{draft['id']}"},
                         payload=draft_payload)
        cb_client.update("lessons", filters={"id": f"eq.{lesson_id}"},
                         payload={"script_status": "generating", "updated_at": now_iso})
    else:
        from ..pipeline.product_gate import approve_draft, pending_draft, reject_draft

        with SessionLocal() as s:
            lesson = _get_lesson(s, lesson_id)
            draft = pending_draft(s, lesson_id, "script")
            if lesson.script_status != "pending_review" or draft is None:
                raise HTTPException(400, f"剧本不在待审核状态（当前 {lesson.script_status or 'draft'}）")
            if body.action == "approve":
                approve_draft(s, lesson, "script")
                s.commit()
                try:
                    from ..ops.actions import on_script_approved
                    on_script_approved(s, lesson_id)  # ops-mvp1 上架钩子（无对应任务时静默）
                except Exception:  # 钩子失败不影响过审主流程
                    logging.getLogger(__name__).exception("ops on_script_approved 失败 lesson=%s", lesson_id)
                return {"status": "approved"}
            # reject：已打回过一次 → failed（封顶）；否则草稿留档意见并后台重跑
            if (draft.draft_json or {}).get("review_rejected"):
                lesson.script_status = "failed"
                reject_draft(s, lesson, "script", body.note or "审核未通过，请整改")
                s.commit()
                try:
                    from ..ops.actions import on_script_rejected
                    on_script_rejected(s, lesson_id)  # ops-mvp1 打回钩子（累加轮次）
                except Exception:
                    logging.getLogger(__name__).exception("ops on_script_rejected 失败 lesson=%s", lesson_id)
                return {"status": "failed"}
            reject_draft(s, lesson, "script", body.note or "审核未通过，请整改")
            lesson.script_status = "generating"
            s.commit()
            try:
                from ..ops.actions import on_script_rejected
                on_script_rejected(s, lesson_id)  # ops-mvp1 打回钩子（累加轮次）
            except Exception:
                logging.getLogger(__name__).exception("ops on_script_rejected 失败 lesson=%s", lesson_id)

    def job():
        try:
            run_script_pipeline(lesson_id, feedback=body.note or "审核未通过，请整改", reuse_candidates=True)
        except Exception as e:  # noqa: BLE001  后台线程异常兜底
            from ..pipeline.script_runner import fail_script
            fail_script(lesson_id, str(e))

    background_tasks.add_task(job)
    return {"status": "generating"}


# ---------- 分支画布（spec: add-script-branch-canvas）----------

class CanvasSaveBody(BaseModel):
    script: dict                      # 整体回写的 script_json（含 canvas_layout 可选字段）
    base_version: int | None = None   # 画布乐观锁：老师打开画布时的 lesson.script_version（P1 修复批次）
    base_updated_at: str | None = None  # 旧客户端兼容：updated_at 冲突检测（有 base_version 时忽略）


@router.put("/{lesson_id}/script/canvas")
def save_script_canvas(lesson_id: str, body: CanvasSaveBody):
    """编辑器整体回写：全套结构+分支校验（fail-closed，返回 issues 定位）→ 落库并直接 ready
    （编辑即审核：老师逐字段确认过的内容不需要再走一遍放行仪式；spec: add-script-branch-canvas
    合并修订——pending_review 仅保留给「AI 初稿待过目」，学生不可见性由生成流与 is_published 把守）。"""
    from ..pipeline import script_checks as kc

    cb = _cb_review()
    if cb is not None:
        from ..storage_cb import client as cb_client
        from ..storage_cb.lessons import get as _get
        from ..storage_cb.review import unexcluded_ids
        lesson = _get(lesson_id)
        if lesson is None:
            raise HTTPException(404, "lesson 不存在")
        st = lesson.get("script_status") or ""
        if st not in _CANVAS_EDITABLE or not lesson.get("script_json"):
            raise HTTPException(400, f"剧本未就绪，画布仅可编辑 approved/failed 的正式版剧本（当前 {st or 'draft'}）")
        # 乐观锁：script_version 条件更新（REST 单语句，返回空 = 并发冲突）
        if body.base_version is not None and body.base_version != (lesson.get("script_version") or 0):
            raise HTTPException(409, "剧本已被其他操作更新，请刷新画布后再保存")
        script = body.script or {}
        if not script.get("acts") or not script.get("endings"):
            raise HTTPException(400, "剧本数据不完整（缺 acts/endings）")
        kc.ensure_act_ids(script.get("acts") or [])
        timeline = kc.project_timeline(lesson.get("content_json"))
        n_sources = len(unexcluded_ids(lesson_id))
        issues = kc.check_script(script, timeline, n_sources)
        if not issues:  # 正史路径保持（D6）：全史料选择沿 goto 走必须命中该角色 real 结局
            ok, why = kc.check_real_path(script.get("acts") or [], script.get("endings") or [])
            if not ok:
                issues = [f"正史路径校验未通过: {why}"]
        if issues:
            raise HTTPException(400, {"issues": issues[:8], "warnings": []})
        _, warnings = kc.check_branches(script.get("acts") or [], script.get("endings") or [])
        new_version = (lesson.get("script_version") or 0) + 1
        filters = {"id": f"eq.{lesson_id}"}
        if body.base_version is not None:
            filters["script_version"] = f"eq.{lesson.get('script_version') or 0}"
        elif (body.base_updated_at and lesson.get("updated_at")
              and body.base_updated_at != lesson.get("updated_at")):
            raise HTTPException(409, "剧本已被其他操作更新，请刷新画布后再保存")
        rows = cb_client.update("lessons", filters=filters, payload={
            "script_json": script, "script_status": "approved",
            "script_version": new_version, "updated_at": _now().isoformat()})
        if not rows:
            raise HTTPException(409, "剧本已被其他操作更新，请刷新画布后再保存")
        return {"status": "approved", "warnings": warnings[:6], "script_version": new_version}
    with SessionLocal() as s:
        lesson = _canvas_lesson(s, lesson_id)
        # 乐观锁：优先 script_version（画布专用计数器，与流水线 bump 的 updated_at 解耦；
        # 旧客户端只带 base_updated_at 时回落旧检测）
        if body.base_version is not None:
            if body.base_version != (lesson.script_version or 0):
                raise HTTPException(409, "剧本已被其他操作更新，请刷新画布后再保存")
        elif (body.base_updated_at and lesson.updated_at
                and body.base_updated_at != lesson.updated_at):
            raise HTTPException(409, "剧本已被其他操作更新，请刷新画布后再保存")
        script = body.script or {}
        if not script.get("acts") or not script.get("endings"):
            raise HTTPException(400, "剧本数据不完整（缺 acts/endings）")
        kc.ensure_act_ids(script.get("acts") or [])
        timeline = kc.project_timeline(lesson.content_json)
        n_sources = len(_lesson_sources(s, lesson_id))
        issues = kc.check_script(script, timeline, n_sources)
        if not issues:  # 正史路径保持（D6）：全史料选择沿 goto 走必须命中该角色 real 结局
            ok, why = kc.check_real_path(script.get("acts") or [], script.get("endings") or [])
            if not ok:
                issues = [f"正史路径校验未通过: {why}"]
        if issues:
            raise HTTPException(400, {"issues": issues[:8], "warnings": []})
        _, warnings = kc.check_branches(script.get("acts") or [], script.get("endings") or [])
        lesson.script_json = script
        lesson.script_status = "approved"  # 编辑即审核：老师保存 = 定稿
        lesson.script_version = (lesson.script_version or 0) + 1
        lesson.updated_at = _now()
        s.commit()
        return {"status": "approved", "warnings": warnings[:6], "script_version": lesson.script_version}


class DraftActBody(BaseModel):
    from_act_id: str
    intent: str


@router.post("/{lesson_id}/script/canvas/draft-act", status_code=201)
def draft_branch_act(lesson_id: str, body: DraftActBody):
    """AI 分支幕草案：起点幕 + 一句意图 → 单幕草案（过剧本杀适宜性闸门，fail closed）。
    仅草案不落库；画布确认插入后随整体保存走全套校验。"""
    from ..agents import roles
    from ..pipeline import script_checks as kc

    cb = _cb_review()
    if cb is not None:
        from ..storage_cb.lessons import get as _get, list_sources
        lesson = _get(lesson_id)
        if lesson is None:
            raise HTTPException(404, "lesson 不存在")
        st = lesson.get("script_status") or ""
        script = lesson.get("script_json") or {}
        if st not in _CANVAS_EDITABLE or not script:
            raise HTTPException(400, f"剧本未就绪，画布仅可编辑 approved/failed 的正式版剧本（当前 {st or 'draft'}）")
        acts = script.get("acts") or []
        from_act = next((a for a in acts if kc.act_id(a) == body.from_act_id.strip()), None)
        if not from_act:
            raise HTTPException(404, "起点幕不存在")
        character = next((c for c in script.get("characters") or []
                          if c.get("id") == from_act.get("character_id")), None)
        if not character:
            raise HTTPException(400, "起点幕角色缺失")
        intent = body.intent.strip()
        if not intent:
            raise HTTPException(400, "intent 不能为空")
        sources = list_sources(lesson_id, excluded=False)  # 字段与 SQLA 投影一致
        topic = lesson.get("topic") or ""
    else:
        # 注意：cloudbase 轨 SessionLocal 是占位实现（会 raise），必须走 else 分支隔离
        with SessionLocal() as s:
            lesson = _canvas_lesson(s, lesson_id)
            script = lesson.script_json
            acts = script.get("acts") or []
            from_act = next((a for a in acts if kc.act_id(a) == body.from_act_id.strip()), None)
            if not from_act:
                raise HTTPException(404, "起点幕不存在")
            character = next((c for c in script.get("characters") or []
                              if c.get("id") == from_act.get("character_id")), None)
            if not character:
                raise HTTPException(400, "起点幕角色缺失")
            intent = body.intent.strip()
            if not intent:
                raise HTTPException(400, "intent 不能为空")
            sources = _lesson_sources(s, lesson_id)
            topic = lesson.topic

    try:
        draft = roles.script_draft_branch_act({"name": topic}, character, from_act,
                                              intent, script.get("timeline") or [], sources)
    except roles.ReviewRejected as e:
        raise HTTPException(400, f"分支幕草案未通过适宜性审核: {'；'.join(e.issues)[:200]}")
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"草案生成失败: {e}")

    # 轻量归一：锚点年份须在时间线内（取最近年份，确定性兜底）；推演选项 ≤2
    timeline = script.get("timeline") or []
    years = [str(t.get("year")) for t in timeline]
    if draft["anchor_year"] not in years and years:
        draft["anchor_year"] = min(years, key=lambda y: abs(int(y) - int(draft["anchor_year"] or y or 0)))
    choices = draft["choices"]
    real = [c for c in choices if c.get("plausible") is False]
    infer = [c for c in choices if c.get("plausible") is not False][:2]
    draft["choices"] = (real[:1] + infer) if real else choices[:2]
    for c in draft["choices"]:
        d = (c.get("deltas") or {}).get("fate")
        c["deltas"] = {"fate": max(-20, min(20, int(d))) if isinstance(d, (int, float)) else 0}
        c["label"] = str(c.get("label") or "未命名")[:16]
        c["seal"] = str(c.get("seal") or "行")[:1]
    draft["branches"] = {f"{i}": str(draft["branches"].get(str(i)) or f"你选择了「{c['label']}」，局势由此展开。")[:60]
                         for i, c in enumerate(draft["choices"])}
    suggested_no = max((a.get("no") or 0) for a in acts) + 1
    return {"draft": draft, "suggested_no": suggested_no,
            "suggested_id": f"{from_act.get('character_id')}-a{suggested_no}"}
