"""pipeline 数据原语层（P2-B5b）：驱动无关的工序行/课件/素材/草稿/探究卡读写。

背景：pipeline 体内原先直接用 SessionLocal + ORM 对象（拿对象→改属性→commit），
该模式无法在 CloudBase REST 路径复用（无 TCP 直连、无跨语句事务）。
本层把 pipeline 的全部数据访问收敛为一组无 session 的原语函数，按
`settings.db_driver` 内部分发：
- sqlalchemy：自开 SessionLocal，逻辑自各 runner 原样搬运，返回 dict
  （datetime → ISO 串，与 REST 网关 JSON 形状对齐，调用侧两种驱动拿到同构数据）；
- cloudbase：走 storage_cb.client REST + 两个 RPC（pipeline_stage_upsert /
  pipeline_stage_fail，迁移 20261130121231），跨表原子操作不下沉网关层拼装。

调用约定：返回值一律是 dict / list[dict] / 标量；写入函数不返回 ORM 对象。
"""
from datetime import datetime, timedelta, timezone

from ..config import settings
from ..models import GenerationTask, InquiryCard, Lesson, Source, uid, utcnow


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# 公开别名（runner 等调用方写 updated_at 用）
now_iso = _now_iso


def _iso(v) -> str | None:
    return v.isoformat() if isinstance(v, datetime) else v


def _dict(obj) -> dict:
    """ORM 行 → dict（datetime → ISO 串，对齐 REST 网关 JSON 形状）。"""
    out = {}
    for c in type(obj).__table__.columns:
        v = getattr(obj, c.name)
        out[c.name] = _iso(v)
    return out


def is_cloudbase() -> bool:
    return settings.db_driver == "cloudbase"


# ---------- 工序行（generation_tasks） ----------

def stage_upsert(lesson_id: str, stage: int, status: str, output: dict | None = None,
                 error: str = "", retried: int | None = None) -> None:
    """查/建工序行并写状态（原子，RPC 下沉）。output=None 保留旧产物。"""
    if is_cloudbase():
        from ..storage_cb import client
        client.rpc("pipeline_stage_upsert", {
            "p_lesson_id": lesson_id, "p_stage": stage, "p_status": status,
            "p_output": output, "p_error": error, "p_retried": retried})
        return
    from ..db import SessionLocal
    with SessionLocal() as s:
        t = s.query(GenerationTask).filter(
            GenerationTask.lesson_id == lesson_id, GenerationTask.stage == stage).one_or_none()
        if t is None:
            t = GenerationTask(lesson_id=lesson_id, stage=stage)
            s.add(t)
        t.status = status
        if output is not None:
            t.output_json = output
        t.error = error[:500]
        if retried is not None:
            t.retried = retried
        if status == "running":
            t.started_at = utcnow()
            t.finished_at = None
        else:
            t.finished_at = utcnow()
        s.commit()


def stage_patch_output(lesson_id: str, stage: int, output: dict) -> None:
    """只改 output_json（runner Stage 3 era 过滤后合并 dropped_era 用）。"""
    if is_cloudbase():
        from ..storage_cb import client
        from ..storage_cb.lessons import TASKS
        client.update(TASKS, filters={"lesson_id": f"eq.{lesson_id}",
                                      "stage": f"eq.{stage}"},
                      payload={"output_json": output})
        return
    from ..db import SessionLocal
    with SessionLocal() as s:
        s.query(GenerationTask).filter(
            GenerationTask.lesson_id == lesson_id,
            GenerationTask.stage == stage).update({"output_json": output})
        s.commit()


def stage_get(lesson_id: str, stage: int) -> dict | None:
    """读单工序行（script_runner 复用已核验候选用）。"""
    if is_cloudbase():
        from ..storage_cb import client
        from ..storage_cb.lessons import TASKS
        rows = client.select(TASKS, filters={"lesson_id": f"eq.{lesson_id}",
                                             "stage": f"eq.{stage}"}, limit=1)
        return rows[0] if rows else None
    from ..db import SessionLocal
    with SessionLocal() as s:
        t = s.query(GenerationTask).filter(
            GenerationTask.lesson_id == lesson_id, GenerationTask.stage == stage).one_or_none()
        return _dict(t) if t else None


def stages_between(lesson_id: str, lo: int, hi: int) -> list[dict]:
    """工序行区间（get_acquisition 组装 stages 推断）。"""
    if is_cloudbase():
        from ..storage_cb import client
        from ..storage_cb.lessons import TASKS
        return client.select(TASKS, filters={
            "lesson_id": f"eq.{lesson_id}",
            "and": "(stage.gte.%d,stage.lte.%d)" % (lo, hi)}, order="stage")
    from ..db import SessionLocal
    from sqlalchemy import select
    with SessionLocal() as s:
        rows = s.scalars(select(GenerationTask).where(
            GenerationTask.lesson_id == lesson_id,
            GenerationTask.stage >= lo, GenerationTask.stage <= hi,
        ).order_by(GenerationTask.stage)).all()
        return [_dict(r) for r in rows]


def reset_stages(lesson_id: str, lo: int, hi: int) -> None:
    """新一轮生成触发时清空该产品段的历史工序行。

    GenerationTask 行跨轮次持久化（stage_upsert 按 lesson_id+stage 复用），不清的话
    SSE 进度快照会在触发瞬间重放上一轮的 done 状态（第二次触发的进度条不清零即此因）。"""
    if is_cloudbase():
        from ..storage_cb import client
        from ..storage_cb.lessons import TASKS
        client.delete(TASKS, filters={
            "lesson_id": f"eq.{lesson_id}",
            "and": "(stage.gte.%d,stage.lte.%d)" % (lo, hi)})
        return
    from ..db import SessionLocal
    from sqlalchemy import delete
    with SessionLocal() as s:
        s.execute(delete(GenerationTask).where(
            GenerationTask.lesson_id == lesson_id,
            GenerationTask.stage >= lo, GenerationTask.stage <= hi))
        s.commit()


def heal_stale_script_stages(lesson_id: str, timeout_minutes: int = 15) -> int:
    """剧本工序惰性自愈：running 超 timeout_minutes 未结束 → 置 failed。

    背景（2026-12-06 实测）：服务重启会杀掉 BackgroundTask，工序行永久停在
    running，进度条「一直生成中」且无停止手段；15 分钟预约草稿自愈只管
    draft_json=NULL 的空草稿，管不到工序行。正常单工序最长
    llm_stream_timeout(180s) × 重问次数 < 15 分钟，阈值安全。
    由剧本进度轮询端点（GET /script）惰性触发。返回自愈行数。"""
    cutoff = utcnow() - timedelta(minutes=timeout_minutes)
    stale_err = "生成中断（服务重启或超时），请重新触发"
    if is_cloudbase():
        from ..storage_cb import client
        from ..storage_cb.lessons import TASKS
        client.update(TASKS, filters={
            "lesson_id": f"eq.{lesson_id}",
            "and": "(stage.gte.400,stage.lte.404,status.eq.running,started_at.lt.%s)"
                   % cutoff.isoformat()},
            payload={"status": "failed", "error": stale_err,
                     "finished_at": _now_iso()})
        return 0  # REST update 不回行数，调用方重查即见
    from sqlalchemy import update as _update
    from ..db import SessionLocal
    with SessionLocal() as s:
        res = s.execute(_update(GenerationTask).where(
            GenerationTask.lesson_id == lesson_id,
            GenerationTask.stage >= 400, GenerationTask.stage <= 404,
            GenerationTask.status == "running",
            GenerationTask.started_at.isnot(None),
            GenerationTask.started_at < cutoff).values(
            status="failed", error=stale_err, finished_at=utcnow()))
        s.commit()
        return res.rowcount or 0


def fail_stage(lesson_id: str, stage: int, product: str, err: str) -> None:
    """工序行标 failed + 产物状态联动（RPC 原子）。

    product 为空串 → 只标工序（采集/事实抽取失败不动产物状态）。
    产物 approved → 正式版保持可见，仅结束预约草稿；否则产物状态列置 failed。
    """
    if is_cloudbase():
        from ..storage_cb import client
        client.rpc("pipeline_stage_fail", {
            "p_lesson_id": lesson_id, "p_stage": stage,
            "p_product": product or None, "p_error": err})
        return
    from ..db import SessionLocal
    from ..pipeline.product_gate import PRODUCT_FIELDS, fail_pending_reservation
    with SessionLocal() as s:
        t = s.query(GenerationTask).filter(
            GenerationTask.lesson_id == lesson_id, GenerationTask.stage == stage).one_or_none()
        if t is None:
            t = GenerationTask(lesson_id=lesson_id, stage=stage)
            s.add(t)
        t.status = "failed"
        t.error = err[:500]
        t.finished_at = utcnow()
        lesson = s.get(Lesson, lesson_id)
        if lesson is None:
            s.commit()
            return
        status_col = PRODUCT_FIELDS[product][0] if product in PRODUCT_FIELDS else None
        if status_col is None:
            s.commit()
            return
        if (getattr(lesson, status_col) or "") == "approved":
            # 已通过产物重生成失败：正式版继续可见，只结束预约占位
            fail_pending_reservation(s, lesson_id, product, err)
        else:
            setattr(lesson, status_col, "failed")
        s.commit()


# ---------- 课件（lessons） ----------

def get_lesson(lesson_id: str) -> dict | None:
    """全列 dict（无则 None）。调用侧按 dict 键读字段（lesson["topic"] 等）。"""
    if is_cloudbase():
        from ..storage_cb.lessons import get
        return get(lesson_id)
    from ..db import SessionLocal
    with SessionLocal() as s:
        lesson = s.get(Lesson, lesson_id)
        return _dict(lesson) if lesson else None


def update_lesson(lesson_id: str, payload: dict) -> None:
    """显式列更新（REST update 只写显式字段，SQLA 同口径 setattr）。"""
    if is_cloudbase():
        from ..storage_cb.lessons import update_fields
        update_fields(lesson_id, payload)
        return
    from ..db import SessionLocal
    with SessionLocal() as s:
        lesson = s.get(Lesson, lesson_id)
        if lesson is None:
            return
        for k, v in payload.items():
            setattr(lesson, k, v)
        s.commit()


# ---------- 素材（sources） ----------

def load_sources(lesson_id: str, *, excluded: bool | None = False,
                 ids: list[int] | None = None) -> list[dict]:
    """素材快照（按 id 排序）。excluded=None 不过滤该字段（stage 2 重取勾选素材）。"""
    if is_cloudbase():
        from ..storage_cb import client
        from ..storage_cb.lessons import SOURCES
        filters: dict[str, str] = {"lesson_id": f"eq.{lesson_id}"}
        if excluded is not None:
            filters["excluded"] = "eq.%s" % str(excluded).lower()
        if ids is not None:
            if not ids:
                return []
            filters["id"] = "in.(%s)" % ",".join(map(str, ids))
        rows = client.select(SOURCES, filters=filters, order="id")
        return sorted(rows, key=lambda r: int(r["id"]))
    from ..db import SessionLocal
    from sqlalchemy import select
    with SessionLocal() as s:
        q = select(Source).where(Source.lesson_id == lesson_id)
        if excluded is not None:
            q = q.where(Source.excluded.is_(excluded))
        if ids is not None:
            if not ids:
                return []
            q = q.where(Source.id.in_(ids))
        rows = s.scalars(q.order_by(Source.id)).all()
        return [_dict(r) for r in rows]


def delete_sources(ids: list[int]) -> None:
    """素材审核剔除（stage 2：不通过的素材直接删行）。"""
    if not ids:
        return
    if is_cloudbase():
        from ..storage_cb import client
        from ..storage_cb.lessons import SOURCES
        client.delete(SOURCES, filters={"id": "in.(%s)" % ",".join(map(str, ids))})
        return
    from ..db import SessionLocal
    from sqlalchemy import delete
    with SessionLocal() as s:
        s.execute(delete(Source).where(Source.id.in_(ids)))
        s.commit()


def source_urls(lesson_id: str) -> list[str]:
    """已有素材 url 全集（采集去重用，含已剔除行，url 非空）。"""
    if is_cloudbase():
        from ..storage_cb import client
        from ..storage_cb.lessons import SOURCES
        rows = client.select(SOURCES, filters={"lesson_id": f"eq.{lesson_id}",
                                               "url": "neq."},
                             columns="url")
        return [r["url"] for r in rows]
    from ..db import SessionLocal
    from sqlalchemy import select
    with SessionLocal() as s:
        return list(s.scalars(select(Source.url).where(
            Source.lesson_id == lesson_id, Source.url != "")).all())


def insert_source_row(payload: dict) -> dict:
    """单条素材入库（zhihu_client.save_sources 落库用），返回含 id 的完整行。"""
    if is_cloudbase():
        from ..storage_cb import client
        from ..storage_cb.lessons import SOURCES
        return client.insert(SOURCES, [payload])[0]
    from ..db import SessionLocal
    with SessionLocal() as s:
        src = Source(**payload)
        s.add(src)
        s.flush()
        row = _dict(src)
        s.commit()
        return row


def count_sources_all(lesson_id: str) -> int:
    """素材总数（不筛 excluded，get_acquisition candidates_count 用）。"""
    if is_cloudbase():
        from ..storage_cb import client
        from ..storage_cb.lessons import SOURCES
        rows = client.select(SOURCES, filters={"lesson_id": f"eq.{lesson_id}"},
                             columns="id")
        return len(rows)
    from ..db import SessionLocal
    from sqlalchemy import func, select
    with SessionLocal() as s:
        return int(s.scalar(select(func.count()).select_from(Source).where(
            Source.lesson_id == lesson_id)) or 0)


def unexcluded_ids(lesson_id: str) -> list[int]:
    """未剔除素材 id（materials/facts 共用，驱动无关）。"""
    if is_cloudbase():
        from ..storage_cb import client
        from ..storage_cb.lessons import SOURCES
        rows = client.select(SOURCES, filters={"lesson_id": f"eq.{lesson_id}",
                                               "excluded": "eq.false"},
                             columns="id", order="id")
        return [int(r["id"]) for r in rows]
    from ..db import SessionLocal
    from sqlalchemy import select
    with SessionLocal() as s:
        return list(s.scalars(select(Source.id).where(
            Source.lesson_id == lesson_id, Source.excluded.is_(False)
        ).order_by(Source.id)).all())


# ---------- 草稿（content_drafts，submit 闸门） ----------

def submit_draft(lesson_id: str, product: str, draft_json: dict) -> bool:
    """管线完成收尾：产物落草稿（pending_review），正式列不动。

    返回 True=入队/履约，False=互斥放弃（已有带内容的 pending_review 草稿）。
    **预约草稿履约**：由"approved 产物发起重生成"预先创建的空草稿（draft_json=NULL）
    此处直接填充——正式列与 approved 状态均不动（旧版保持对用户可见）。

    语义单点：SQLA 轨直接委托 product_gate.submit_draft（互斥/履约/状态联动逻辑唯一来源）；
    REST 轨按 decisions.decide_submit_draft 的同一决策表顺序实现
    （单 worker 约定下竞争窗口与 SQLA READ COMMITTED 等价）。
    """
    now = _now_iso()
    if is_cloudbase():
        from ..storage_cb import client
        from ..storage_cb.review import DRAFTS, PRODUCT_COLS, pending_draft
        from .decisions import (ACTION_FULFILL, ACTION_INSERT, ACTION_REJECT,
                                decide_submit_draft)
        lesson = get_lesson(lesson_id)
        if lesson is None:
            return False
        status_col = PRODUCT_COLS[product][0]
        cur_status = (lesson.get(status_col) or "")
        existing = pending_draft(lesson_id, product)
        action, set_pending = decide_submit_draft(
            cur_status, existing is not None,
            existing is not None and existing.get("draft_json") is None)

        def _set_pending() -> None:
            client.update("lessons", filters={"id": f"eq.{lesson_id}"},
                          payload={status_col: "pending_review", "updated_at": now})

        if action == ACTION_FULFILL:
            client.update(DRAFTS, filters={"id": "eq.%s" % existing["id"]},
                          payload={"draft_json": draft_json, "created_at": now})
        elif action == ACTION_INSERT:
            client.insert(DRAFTS, [{"lesson_id": lesson_id, "product": product,
                                    "draft_json": draft_json, "status": "pending_review",
                                    "created_at": now}])
        if set_pending:
            _set_pending()
        return action != ACTION_REJECT
    from ..db import SessionLocal
    from ..pipeline.product_gate import submit_draft as _gate_submit
    with SessionLocal() as s:
        lesson = s.get(Lesson, lesson_id)
        if lesson is None:
            return False
        result = _gate_submit(s, lesson, product, draft_json)
        s.commit()
        return result is not None


# ---------- 深度探究卡（inquiry_cards） ----------

def inquiry_card_get(card_id: str) -> dict | None:
    if is_cloudbase():
        from ..storage_cb import client
        from ..storage_cb.review import INQUIRY
        rows = client.select(INQUIRY, filters={"id": f"eq.{card_id}"}, limit=1)
        return rows[0] if rows else None
    from ..db import SessionLocal
    with SessionLocal() as s:
        card = s.get(InquiryCard, card_id)
        return _dict(card) if card else None


def inquiry_card_insert(payload: dict) -> dict:
    if is_cloudbase():
        from ..storage_cb import client
        from ..storage_cb.review import INQUIRY
        row = dict(payload)
        row.setdefault("id", uid())  # REST 直插绕过 ORM default=uid，缺 id 会撞 not-null
        return client.insert(INQUIRY, [row])[0]
    from ..db import SessionLocal
    with SessionLocal() as s:
        card = InquiryCard(**payload)
        s.add(card)
        s.flush()
        row = _dict(card)
        s.commit()
        return row


def inquiry_card_update(card_id: str, payload: dict) -> None:
    if is_cloudbase():
        from ..storage_cb import client
        from ..storage_cb.review import INQUIRY
        client.update(INQUIRY, filters={"id": f"eq.{card_id}"}, payload=payload)
        return
    from ..db import SessionLocal
    with SessionLocal() as s:
        card = s.get(InquiryCard, card_id)
        if card is None:
            return
        for k, v in payload.items():
            setattr(card, k, v)
        s.commit()
