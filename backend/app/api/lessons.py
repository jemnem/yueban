"""API：教案创建/查询/生成/进度/编辑（文档 12.1）"""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, HTTPException
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from ..config import settings
from ..config_store import get_config
from ..constants import ESTIMATED_SECONDS_CONTENT
from ..db import SessionLocal
from ..models import Artifact, GenerationTask, InquiryCard, Lesson, LlmUsage, PlaySession, Source, utcnow
from ..pipeline.runner import release, reset_stages, run_pipeline, try_acquire

router = APIRouter(prefix="/api/lessons", tags=["lessons"])


def now() -> datetime:
    return datetime.now(timezone.utc)


def _cb_lessons():
    """cloudbase 驱动的 REST 存储层（延迟导入，SQLA 路径零开销）"""
    from ..storage_cb import lessons as cb_lessons
    return cb_lessons


@router.post("", status_code=201)
def create_lesson(body: dict):
    topic = (body or {}).get("topic", "").strip().rstrip("。.,，、！!？?；;：: ")
    if not topic:
        raise HTTPException(400, "topic 不能为空")
    if settings.db_driver == "cloudbase":
        row = _cb_lessons().insert(topic=topic, now=now())
        return {"lesson_id": row["id"], "topic": row["topic"], "status": row["status"]}
    with SessionLocal() as s:
        lesson = Lesson(topic=topic, status="draft", created_at=now(), updated_at=now())
        s.add(lesson)
        s.commit()
        return {"lesson_id": lesson.id, "topic": lesson.topic, "status": lesson.status}


@router.get("")
def list_lessons():
    """课件库列表（快照，不轮询）：created_at 倒序，上限 50 条并提示截断"""
    def _item(r) -> dict:
        g = lambda k: (r.get(k) if isinstance(r, dict) else getattr(r, k, None))  # noqa: E731 双形态读取
        return {"id": g("id"), "topic": g("topic"), "description": g("description") or "",
                "dynasty": g("dynasty") or "",
                "status": g("status"),
                "sandbox_status": g("sandbox_status") or "draft",
                "script_status": g("script_status") or "draft",
                "inquiry_status": g("inquiry_status") or "draft",
                "approved_count": sum(1 for f in ("status", "sandbox_status", "script_status", "inquiry_status")
                                      if (g(f) or "") == "approved"),
                "is_published": bool(g("is_published")),
                "is_trial": bool(g("is_trial")),
                "created_at": g("created_at")}

    if settings.db_driver == "cloudbase":
        rows, total = _cb_lessons().list_recent(50)  # 总数走 RPC lesson_count
        return {"lessons": [_item(r) for r in rows], "truncated": total > 50}
    with SessionLocal() as s:
        rows = s.scalars(select(Lesson).order_by(Lesson.created_at.desc()).limit(50)).all()
        total = s.scalar(select(func.count()).select_from(Lesson)) or 0
        return {"lessons": [_item(r) for r in rows], "truncated": total > 50}


@router.patch("/{lesson_id}/publish")
def patch_publish(lesson_id: str, body: dict):
    """上架/下架（spec: public-catalog）：玩家可见 = is_published AND script_status=ready。
    上架校验至少一个产物 approved 才允许；下架即时生效（目录与游玩数据随之 404）。"""
    want = bool((body or {}).get("is_published"))
    if settings.db_driver == "cloudbase":
        cb = _cb_lessons()
        row = cb.get(lesson_id)
        if not row:
            raise HTTPException(404, "课件不存在")
        # spec: product-review-gate——≥1 个产物 approved 才可上架（content 产物=lessons.status 列）
        if want and not any((row.get(f) or "") == "approved"
                            for f in ("status", "sandbox_status", "script_status", "inquiry_status")):
            raise HTTPException(400, "尚无任何产物通过审核（approved），不可上架")
        patch = {"is_published": want, "published_at": now().isoformat() if want else None,
                 "updated_at": now().isoformat()}
        cb.update_fields(lesson_id, patch)
        return {"lesson_id": lesson_id, "is_published": want, "published_at": patch["published_at"]}
    with SessionLocal() as s:
        lesson = s.get(Lesson, lesson_id)
        if not lesson:
            raise HTTPException(404, "课件不存在")
        # spec: product-review-gate——课题级上架单按钮：≥1 个产物 approved 才可上架
        from ..pipeline.product_gate import any_approved
        if want and not any_approved(lesson):
            raise HTTPException(400, "尚无任何产物通过审核（approved），不可上架")
        lesson.is_published = want
        lesson.published_at = now() if want else None
        lesson.updated_at = now()
        s.commit()
        return {"lesson_id": lesson.id, "is_published": lesson.is_published, "published_at": lesson.published_at}


@router.patch("/{lesson_id}")
def patch_lesson(lesson_id: str, body: dict):
    """改课题名 / 主题描述 / 朝代归类（门户筛选轴，枚举见 app/dynasty.py，管理后台可编辑）
    / 体验卷标记（spec: add-anon-trial-entitlement D1；仅已上架课件可设，匿名权益口径）"""
    from ..dynasty import DYNASTY_IDS

    body = body or {}
    topic = str(body.get("topic", "") or "").strip()[:100]
    desc = body.get("description")
    desc = None if desc is None else str(desc).strip()[:300]
    dynasty = str(body.get("dynasty", "") or "").strip()
    if dynasty and dynasty not in DYNASTY_IDS:
        raise HTTPException(400, "dynasty 需为合法枚举值（app/dynasty.py DYNASTIES）")
    want_trial = bool(body["is_trial"]) if "is_trial" in body else None
    if not topic and desc is None and "dynasty" not in body and want_trial is None:
        raise HTTPException(400, "topic / description / dynasty / is_trial 至少提供一项")
    if settings.db_driver == "cloudbase":
        cb = _cb_lessons()
        row = cb.get(lesson_id)
        if not row:
            raise HTTPException(404, "课件不存在")
        if want_trial and not row.get("is_published"):
            raise HTTPException(400, "仅已上架课件可设为体验卷")
        patch = {"updated_at": now().isoformat()}
        if topic:
            patch["topic"] = topic
        if desc is not None:
            patch["description"] = desc
        if "dynasty" in body:
            patch["dynasty"] = dynasty
        if want_trial is not None:
            patch["is_trial"] = want_trial
        cb.update_fields(lesson_id, patch)
        row = cb.get(lesson_id)
        return {"topic": row["topic"], "description": row.get("description"), "dynasty": row.get("dynasty") or "",
                "is_trial": bool(row.get("is_trial"))}
    with SessionLocal() as s:
        lesson = s.get(Lesson, lesson_id)
        if not lesson:
            raise HTTPException(404, "课件不存在")
        if want_trial and not lesson.is_published:
            raise HTTPException(400, "仅已上架课件可设为体验卷")
        if topic:
            lesson.topic = topic
        if desc is not None:
            lesson.description = desc
        if "dynasty" in body:
            lesson.dynasty = dynasty
        if want_trial is not None:
            lesson.is_trial = want_trial
        lesson.updated_at = now()
        s.commit()
        return {"topic": lesson.topic, "description": lesson.description, "dynasty": lesson.dynasty,
                "is_trial": lesson.is_trial}


# 课件级联子表清单（P1 修复批次：单一来源，delete 与任何未来清理逻辑共用；新子表必须登记于此）
LESSON_CHILDREN = (Source, GenerationTask, Artifact, LlmUsage, PlaySession, InquiryCard)


@router.delete("/{lesson_id}")
def delete_lesson(lesson_id: str):
    """级联删除课件及其关联记录；主流程或附属产物生成中拒绝（后台任务仍会写库）。分享功能已下线。"""
    if settings.db_driver == "cloudbase":
        cb = _cb_lessons()
        row = cb.get(lesson_id)
        if not row:
            raise HTTPException(404, "课件不存在")
        if any((row.get(c) or "") == "generating" for c in
               ("status", "script_status", "sandbox_status", "inquiry_status")):
            raise HTTPException(409, "课件或其附属产物正在生成中，稍后再删")
        cb.delete_cascade(lesson_id)  # REST 逐表删除（DB 层 FK CASCADE 双保险）
        return {"deleted": lesson_id}
    with SessionLocal() as s:
        lesson = s.get(Lesson, lesson_id)
        if not lesson:
            raise HTTPException(404, "课件不存在")
        if any(getattr(lesson, c) == "generating" for c in
               ("status", "script_status", "sandbox_status", "inquiry_status")):
            raise HTTPException(409, "课件或其附属产物正在生成中，稍后再删")
        for model in LESSON_CHILDREN:
            s.query(model).filter(model.lesson_id == lesson_id).delete(synchronize_session=False)
        s.delete(lesson)
        s.commit()
        return {"deleted": lesson_id}


@router.get("/{lesson_id}")
def get_lesson(lesson_id: str):
    if settings.db_driver == "cloudbase":
        cb = _cb_lessons()
        row = cb.get(lesson_id)
        if not row:
            raise HTTPException(404, "lesson 不存在")
        return {
            "lesson_id": row["id"],
            "topic": row["topic"],
            "description": row.get("description") or "",
            "dynasty": row.get("dynasty") or "",
            "status": row["status"],
            "sandbox_status": row.get("sandbox_status") or "draft",
            "content": row.get("content_json"),
            "updated_at": row["updated_at"],
            "stages": [{"stage": t["stage"], "status": t["status"], "error": t["error"]}
                       for t in cb.stages(lesson_id)],
        }
    with SessionLocal() as s:
        lesson = s.get(Lesson, lesson_id)
        if not lesson:
            raise HTTPException(404, "lesson 不存在")
        # 主流程工序状态（0-99）：创作页进度条轮询此接口渲染（SSE 因 EventSource 无法带
        # Authorization 头恒 401 已废弃）
        tasks = s.scalars(
            select(GenerationTask)
            .where(GenerationTask.lesson_id == lesson_id, GenerationTask.stage < 100)
            .order_by(GenerationTask.stage)
        ).all()
        return {
            "lesson_id": lesson.id,
            "topic": lesson.topic,
            "description": lesson.description or "",
            "dynasty": lesson.dynasty,
            "status": lesson.status,
            "sandbox_status": lesson.sandbox_status or "draft",
            "content": lesson.content_json,
            "updated_at": lesson.updated_at,
            "stages": [{"stage": t.stage, "status": t.status, "error": t.error} for t in tasks],
        }


@router.post("/{lesson_id}/description/generate")
def generate_description(lesson_id: str):
    """AI 生成主题描述（客观史实向，门户卡片/详情用）；覆盖已有值，管理后台可再编辑"""
    from ..agents import roles

    if settings.db_driver == "cloudbase":
        cb = _cb_lessons()
        row = cb.get(lesson_id)
        if not row:
            raise HTTPException(404, "课件不存在")
        facts_text = "；".join(
            f.get("text", "") for sec in (row.get("content_json") or {}).get("sections") or []
            for f in sec.get("fact") or [] if f.get("text")
        )
        if not facts_text:
            raise HTTPException(400, "课件无事实材料，请先生成课件内容")
        topic = row["topic"]
    else:
        with SessionLocal() as s:
            lesson = s.get(Lesson, lesson_id)
            if not lesson:
                raise HTTPException(404, "课件不存在")
            facts_text = "；".join(
                f.get("text", "") for sec in (lesson.content_json or {}).get("sections") or []
                for f in sec.get("fact") or [] if f.get("text")
            )
            if not facts_text:
                raise HTTPException(400, "课件无事实材料，请先生成课件内容")
            topic = lesson.topic
    try:
        desc = roles.lesson_description(topic, facts_text)[:300]
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"描述生成失败: {e}")
    if settings.db_driver == "cloudbase":
        _cb_lessons().update_fields(lesson_id, {"description": desc, "updated_at": now().isoformat()})
    else:
        with SessionLocal() as s:
            lesson = s.get(Lesson, lesson_id)
            lesson.description = desc
            lesson.updated_at = now()
            s.commit()
    return {"description": desc}


@router.get("/{lesson_id}/sources")
def list_sources(lesson_id: str):
    """已落库素材列表（只读，不消耗额度）——素材确认页恢复用"""
    if settings.db_driver == "cloudbase":
        cb = _cb_lessons()
        if not cb.exists(lesson_id):
            raise HTTPException(404, "lesson 不存在")
        rows = cb.list_sources(lesson_id, excluded=False)
        return {"candidates": [_source_item(r) for r in rows]}
    with SessionLocal() as s:
        if not s.get(Lesson, lesson_id):
            raise HTTPException(404, "lesson 不存在")
        rows = s.scalars(select(Source).where(Source.lesson_id == lesson_id, Source.excluded.is_(False)).order_by(Source.id)).all()
        return {"candidates": [_source_item(r) for r in rows]}


def _source_item(r) -> dict:
    """素材候选行白名单（ORM 对象 / REST dict 双形态）"""
    g = lambda k: (r.get(k) if isinstance(r, dict) else getattr(r, k, None))  # noqa: E731
    return {"id": g("id"), "title": g("title"), "author": g("author"), "url": g("url"),
            "excerpt": (g("excerpt") or "")[:120], "voteup": g("voteup"),
            "authority_level": g("authority_level")}


@router.get("/{lesson_id}/sources/excluded")
def list_excluded_sources(lesson_id: str):
    """已剔除素材列表（审阅中心「已剔除」折叠 + 恢复入口用）"""
    if settings.db_driver == "cloudbase":
        cb = _cb_lessons()
        if not cb.exists(lesson_id):
            raise HTTPException(404, "lesson 不存在")
        rows = cb.list_sources(lesson_id, excluded=True)
        return {"excluded": [{"id": r["id"], "title": r["title"], "author": r["author"],
                              "authority_level": r["authority_level"], "url": r["url"]}
                             for r in rows]}
    with SessionLocal() as s:
        if not s.get(Lesson, lesson_id):
            raise HTTPException(404, "lesson 不存在")
        rows = s.scalars(select(Source).where(Source.lesson_id == lesson_id, Source.excluded.is_(True)).order_by(Source.id)).all()
        return {
            "excluded": [
                {"id": x.id, "title": x.title, "author": x.author,
                 "authority_level": x.authority_level, "url": x.url}
                for x in rows
            ]
        }


@router.post("/{lesson_id}/sources/custom", status_code=201)
def create_custom_source(lesson_id: str, body: dict):
    """教师自备素材：不检索，直接落库为可勾选候选"""
    import hashlib

    b = body or {}
    title = str(b.get("title") or "").strip()
    text = str(b.get("text") or "").strip()
    authority = b.get("authority_level", 3)
    if not title or len(title) > 200:
        raise HTTPException(400, "title 必填且不超过 200 字")
    if not text or len(text) > 20000:
        raise HTTPException(400, "text 必填且不超过 20000 字")
    if not isinstance(authority, int) or not 1 <= authority <= 4:
        raise HTTPException(400, "authority_level 需为 1-4")
    if settings.db_driver == "cloudbase":
        cb = _cb_lessons()
        if not cb.exists(lesson_id):
            raise HTTPException(404, "课件不存在")
        row = cb.insert_source({"lesson_id": lesson_id, "external_id": "", "url": "",
                                "author": "教师自备", "title": title, "excerpt": text,
                                "voteup": 0, "authority_level": authority,
                                "content_hash": hashlib.sha256(text.encode()).hexdigest(),
                                "excluded": False, "fetched_at": now().isoformat()})
        return _source_item(row)
    with SessionLocal() as s:
        if not s.get(Lesson, lesson_id):
            raise HTTPException(404, "课件不存在")
        src = Source(lesson_id=lesson_id, external_id="", url="", author="教师自备",
                     title=title, excerpt=text, voteup=0, authority_level=authority,
                     content_hash=hashlib.sha256(text.encode()).hexdigest(), fetched_at=now())
        s.add(src)
        s.commit()
        return {"id": src.id, "title": src.title, "author": src.author, "url": src.url,
                "excerpt": src.excerpt[:120], "voteup": src.voteup,
                "authority_level": src.authority_level}


@router.patch("/{lesson_id}/sources/{source_id}/exclude", status_code=200)
def exclude_source(lesson_id: str, source_id: int, body: dict):
    """老师剔除素材（不删行，可恢复）：excluded 素材不进任何产物流水线与候选列表。
    重新纳入传 {"excluded": false}。剔除后建议调 acquire/recheck 更新覆盖度裁决。"""
    want = bool((body or {}).get("excluded", True))
    if settings.db_driver == "cloudbase":
        cb = _cb_lessons()
        src = cb.get_source(source_id)
        if not src or src["lesson_id"] != lesson_id:
            raise HTTPException(404, "素材不存在")
        cb.update_source(source_id, {"excluded": want})
        return {"id": src["id"], "excluded": want}
    with SessionLocal() as s:
        src = s.get(Source, source_id)
        if not src or src.lesson_id != lesson_id:
            raise HTTPException(404, "素材不存在")
        src.excluded = want
        s.commit()
        return {"id": src.id, "excluded": src.excluded}


@router.get("/{lesson_id}/sources/{source_id}/fulltext")
def source_fulltext(lesson_id: str, source_id: int):
    """全文预览：知乎素材服务端抓取正文；失败或自定义素材回退全量摘录（DB 存的 excerpt 即最长文本）"""
    from ..tools import zhihu_client

    if settings.db_driver == "cloudbase":
        src = _cb_lessons().get_source(source_id)
        if not src or src["lesson_id"] != lesson_id:
            raise HTTPException(404, "素材不存在")
        excerpt, url = src["excerpt"], src["url"]
    else:
        with SessionLocal() as s:
            src = s.get(Source, source_id)
            if not src or src.lesson_id != lesson_id:
                raise HTTPException(404, "素材不存在")
            excerpt, url = src.excerpt, src.url
    if not url:
        return {"content": excerpt, "fallback": True}
    try:
        content = zhihu_client.fetch_full_text(url)
    except Exception:  # noqa: BLE001
        content = None
    if content:
        return {"content": content, "fallback": False}
    return {"content": excerpt, "fallback": True}


@router.post("/{lesson_id}/acquire", status_code=202)
def acquire(lesson_id: str, background_tasks: BackgroundTasks, body: dict | None = None):
    """素材采集编排器（design D5）：后台 研读→反查→覆盖度→补采，前端轮询 GET 同路径"""
    from ..pipeline.acquisition_runner import fail_acquisition, run_acquisition
    from ..pipeline.materials import any_generating
    from ..pipeline import store

    body = body or {}
    model = body.get("model") or "fast"
    if model not in ("fast", "thinking"):
        raise HTTPException(400, "model 需为 fast 或 thinking")
    # 事实缺口定向补采：按缺失维度追加检索（工作台缺口徽标直达）
    focus_dims = [x for x in (body.get("focus_dims") or []) if isinstance(x, str)][:7]
    lesson = store.get_lesson(lesson_id)
    if not lesson:
        raise HTTPException(404, "lesson 不存在")
    # 产物生成中禁止重新采集：避免本轮产物读到半新半旧的素材池（工作台同规则）
    if any_generating(lesson):
        raise HTTPException(409, "有产物正在生成，请生成完成后再重新采集")
    # 原子抢占（P1 竞态修复）：stage=299 哨兵行 + 唯一约束 (lesson_id, stage)，
    # 并发双触发只有一个插入成功（cloudbase: acquire_claim RPC；SQLA: INSERT ON CONFLICT）；
    # 超 30 分钟的残留哨兵视为崩溃残留先清掉
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=30)
    if settings.db_driver == "cloudbase":
        from ..storage_cb import client
        claimed = bool(client.rpc("acquire_claim", {
            "p_lesson_id": lesson_id, "p_cutoff_minutes": 30}))
    else:
        with SessionLocal() as s:
            s.execute(delete(GenerationTask).where(
                GenerationTask.lesson_id == lesson_id, GenerationTask.stage == 299,
                GenerationTask.started_at.isnot(None), GenerationTask.started_at < cutoff))
            claim = s.execute(
                pg_insert(GenerationTask)
                .values(lesson_id=lesson_id, stage=299, status="running", started_at=utcnow())
                .on_conflict_do_nothing(index_elements=["lesson_id", "stage"])
                .returning(GenerationTask.id))  # psycopg3 的 INSERT rowcount 恒为 -1，冲突与否必须用 RETURNING 判定
            s.commit()
            claimed = claim.first() is not None
    if not claimed:
        raise HTTPException(409, "素材采集中，请稍候")
    reset_stages(lesson_id, 300, 399)  # 清采集工序行（防进度条重放上一轮 done；299 哨兵保留）

    def job():
        try:
            run_acquisition(lesson_id, model, focus_dims)
        except Exception as e:  # noqa: BLE001  后台线程异常兜底：标记失败，绝不静默挂死
            fail_acquisition(lesson_id, str(e))
        finally:
            reset_stages(lesson_id, 299, 299)  # 哨兵行无论成败都收回（防残留永久 409）

    background_tasks.add_task(job)
    return {"accepted": True}


@router.get("/{lesson_id}/acquire")
def acquire_progress(lesson_id: str):
    """采集进度 + 报告（前端轮询用）：stages 推断采集态，acquisition_json 组装覆盖度报告"""
    from ..pipeline.acquisition_runner import get_acquisition

    data = get_acquisition(lesson_id)
    if data is None:
        raise HTTPException(404, "lesson 不存在")
    return data


@router.post("/{lesson_id}/acquire/recheck")
def acquire_recheck(lesson_id: str):
    """重新核查（spec 7.2）：对未剔除素材重跑覆盖度检查（1 次 LLM 调用），同步更新报告并返回（与 GET acquire 同构）"""
    from ..pipeline.acquisition_runner import NoSourcesError, recheck_coverage

    try:
        return recheck_coverage(lesson_id)
    except LookupError:
        raise HTTPException(404, "lesson 不存在")
    except NoSourcesError as e:
        raise HTTPException(400, str(e))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"重新核查失败: {e}")


@router.post("/{lesson_id}/facts/extract", status_code=202)
def extract_fact_base(lesson_id: str, background_tasks: BackgroundTasks):
    """从现有素材重新抽取 7 维事实（不重新检索、不耗检索额度）。

    与素材采集解耦：采集成功但事实抽取失败时，工作台可单独重试（1 次 LLM 调用）。
    """
    from ..pipeline import store
    from ..pipeline.facts import mark_failed, run_extraction
    from ..pipeline.materials import any_generating, collecting, count_sources

    lesson = store.get_lesson(lesson_id)
    if not lesson:
        raise HTTPException(404, "lesson 不存在")
    if collecting(lesson_id):
        raise HTTPException(409, "素材采集中，请稍候")
    if any_generating(lesson):
        raise HTTPException(409, "有产物正在生成，请生成完成后再抽取事实")
    if not count_sources(lesson_id):
        raise HTTPException(400, "无可用素材，请先采集")
    task = store.stage_get(lesson_id, 305)
    if task and task.get("status") == "running":
        raise HTTPException(409, "事实抽取中，请稍候")
    store.stage_upsert(lesson_id, 305, "running", error="")

    def job():
        try:
            run_extraction(lesson_id)
        except Exception as e:  # noqa: BLE001
            mark_failed(lesson_id, str(e))

    background_tasks.add_task(job)
    return {"accepted": True}


@router.post("/{lesson_id}/generate", status_code=202)
def generate(lesson_id: str, background_tasks: BackgroundTasks, body: dict | None = None):
    from ..pipeline import store
    from ..pipeline.materials import collecting, count_sources

    raw = (body or {}).get("source_ids")
    source_ids = [x for x in raw if isinstance(x, int)] if isinstance(raw, list) else None
    lesson = store.get_lesson(lesson_id)
    if not lesson:
        raise HTTPException(404, "lesson 不存在")
    # 采集/生成互斥：素材在途时拒绝生成，避免读到半新半旧的素材池
    if collecting(lesson_id):
        raise HTTPException(409, "素材采集中，请稍后再发起生成")
    if not source_ids:  # 缺省/空 → 全部未剔除素材（spec 7.2 直接生成）；≥1 守卫前置
        if not count_sources(lesson_id):
            raise HTTPException(400, "无可用水素材，请先采集")
        source_ids = None
    # 原子抢占（P1 竞态修复）：并发双触发只有一个能置 generating
    # spec: product-review-gate——只允许 draft/failed 重新生成；
    # pending_review/approved 的重生成一律走审核操作条（避免抢占撞在途草稿后卡死 generating）
    st = lesson.get("status") or "draft"
    if st in ("pending_review", "approved"):
        raise HTTPException(400, "导读已生成待审核或已通过——请从「课前导读」进入审核/重新生成")
    if settings.db_driver == "cloudbase":
        from ..storage_cb import client
        claimed = bool(client.update("lessons",
                                     filters={"id": f"eq.{lesson_id}",
                                              "status": "in.(draft,failed)"},
                                     payload={"status": "generating", "mode": "open"}))
    else:
        with SessionLocal() as s:
            claimed = s.execute(
                update(Lesson)
                .where(Lesson.id == lesson_id, Lesson.status.in_(["draft", "failed"]))
                .values(status="generating", mode="open"))
            s.commit()
            claimed = claimed.rowcount > 0
    if not claimed:
        raise HTTPException(409, "该教案正在生成中")
    reset_stages(lesson_id, 0, 99)  # 清主流程工序行（防进度条重放上一轮 done）
    if not try_acquire(get_config("max_concurrent_generations")):
        store.update_lesson(lesson_id, {"status": "draft"})
        raise HTTPException(429, "生成并发已达上限，请稍后再试")

    def job():
        try:
            run_pipeline(lesson_id, source_ids)
        finally:
            release()

    background_tasks.add_task(job)
    return {"accepted": True, "task_id": f"gen_{lesson_id}",
            "estimated_seconds": ESTIMATED_SECONDS_CONTENT}


@router.patch("/{lesson_id}/sections/{no}")
def patch_section(lesson_id: str, no: str, body: dict):
    """单屏编辑文案 / 重生成（D6：不联动其他屏）"""
    regenerate = bool((body or {}).get("regenerate"))
    if regenerate:
        return regenerate_section(lesson_id, no)
    from ..pipeline import store

    lesson = store.get_lesson(lesson_id)
    if not lesson or not lesson.get("content_json"):
        raise HTTPException(404, "lesson 不存在或未生成")
    content = lesson["content_json"]
    sec = next((x for x in content["sections"] if x["no"] == no), None)
    if not sec:
        raise HTTPException(404, "section 不存在")
    if body.get("text") is not None and sec["fact"]:  # 事件叙事屏 fact 为空，不编辑事实行
        sec["fact"][0]["text"] = str(body["text"])[:60]
    if body.get("caption") is not None:
        sec["caption"] = str(body["caption"])[:30]
    store.update_lesson(lesson_id, {"content_json": content, "updated_at": now().isoformat()})
    return {"section": sec}


def regenerate_section(lesson_id: str, no: str):
    """单屏重生成：重跑该屏的抽取 + 史实核对（约 2 次 LLM 调用，同步返回）。图形层已移除，不碰 figure。"""
    from ..agents import roles
    from ..pipeline import store
    from ..pipeline.checks import filter_by_era, language_check

    lesson = store.get_lesson(lesson_id)
    if not lesson or lesson.get("status") != "approved" or not lesson.get("content_json"):
        raise HTTPException(400, "教案未就绪，无法重生成")  # spec: product-review-gate 值域
    content = lesson["content_json"]
    sec = next((x for x in content["sections"] if x["no"] == no), None)
    if not sec:
        raise HTTPException(404, "section 不存在")
    sources = store.load_sources(lesson_id)
    course = {"name": lesson["topic"], "outline": [], "era": None, "id": "open"}

    # 重抽取该维度
    try:
        dims = roles.extract_facts(course, sources)["dims"]
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"重生成失败（抽取）: {e}")
    dims = [d for d in dims if d["dim"] == sec["dim"]]
    if not dims:
        raise HTTPException(502, "重抽取未返回该维度事实")
    dims, _ = filter_by_era(dims, course.get("era"))
    try:
        bad = roles.fact_check(course, dims)  # 审核失败 fail closed
    except roles.ReviewRejected as e:
        raise HTTPException(502, f"史实核对未通过: {e.issues}")
    frags = [b["fragment"] for b in bad if b.get("fragment")]
    for d in dims:
        d["facts"] = [f for f in d["facts"] if not any(fr in f["text"] for fr in frags)]
    dim = next((d for d in dims if d["dim"] == sec["dim"] and d["facts"]), None)
    if not dim:
        raise HTTPException(502, "重生成剔除后无有效事实，请稍后再试或手动编辑")

    # 更新 section（不联动其他屏，不碰 figure）
    content = lesson["content_json"]
    sec = next((x for x in content["sections"] if x["no"] == no), None)
    sec["fact"] = [
        {"text": f["text"], "track": f["track"],
         "sources": [i + 1 for i in f["source_idx"] if i < len(sources)]}
        for f in dim["facts"]
    ]
    sec["sources"] = sorted({sid for f in sec["fact"] for sid in f["sources"]})
    content["review_marks"] = language_check(content["sections"])
    store.update_lesson(lesson_id, {"content_json": content, "updated_at": now().isoformat()})
    return {"section": sec, "dropped": frags}
