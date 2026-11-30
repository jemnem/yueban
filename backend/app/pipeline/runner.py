"""GenerationPipeline：编号阶段（v1.5：导读去图形、去三问屏）
0 课题锚点 → 1 素材采集 → 2 素材审核 → 3 事实抽取(+era过滤) → 4 KG抽取 → 5 史实核对(剔除)
→ 6 观点聚类 → 8 主题选择 → 9 适宜性审核 → 10 结构校验落库（7 问题生成已移除）
BackgroundTasks 执行；阶段 3/4/6 失败重试 1 次；审核闸门 fail closed；
任一阶段失败保留已完成产物（选项 A：不续跑）。
"""
import json
import threading
from datetime import datetime, timezone

from sqlalchemy import select

from ..agents import roles
from ..db import SessionLocal
from ..models import GenerationTask, Lesson, Source
from .checks import DIM_ORDER, audit_kg, build_lesson, check_authority, filter_by_era, is_low_authority_ext, language_check

# 与 frontend/src/design-system/themes/ 的主题文件一一对应；新增主题时同步
THEME_IDS = ["default", "late-qing", "republic", "song", "tang"]

_running = threading.Semaphore(3)
_running_count = {"n": 0}
_lock = threading.Lock()


def try_acquire(max_concurrent: int) -> bool:
    with _lock:
        if _running_count["n"] >= max_concurrent:
            return False
        _running_count["n"] += 1
        return True


def release() -> None:
    with _lock:
        _running_count["n"] -= 1


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _stage_ctx(s, lesson_id: str, stage: int):
    task = s.scalar(select(GenerationTask).where(GenerationTask.lesson_id == lesson_id, GenerationTask.stage == stage))
    if not task:
        task = GenerationTask(lesson_id=lesson_id, stage=stage)
        s.add(task)
    return task


def _set(s, task, status: str, output=None, error: str = "") -> None:
    task.status = status
    if output is not None:
        task.output_json = output
    task.error = error
    if status == "running":
        task.started_at = _now()
    else:
        task.finished_at = _now()
    s.commit()


def reset_stages(lesson_id: str, lo: int, hi: int) -> None:
    """新一轮生成触发时清空该产品段的历史工序行。

    GenerationTask 行跨轮次持久化（_stage_ctx 按 lesson_id+stage 复用），不清的话
    SSE 进度快照会在触发瞬间重放上一轮的 done 状态（第二次触发的进度条不清零即此因）。"""
    from sqlalchemy import delete
    with SessionLocal() as s:
        s.execute(delete(GenerationTask).where(
            GenerationTask.lesson_id == lesson_id,
            GenerationTask.stage >= lo, GenerationTask.stage <= hi))
        s.commit()


def _fail(s, lesson_id: str, stage: int, err: str):
    """标记阶段 failed + lesson failed（保留已完成阶段产物）。
    已通过产物的重生成失败：正式版继续可见，只结束预约占位。"""
    t = _stage_ctx(s, lesson_id, stage)
    _set(s, t, "failed", error=err[:500])
    from .product_gate import fail_pending_reservation

    lesson = s.get(Lesson, lesson_id)
    if lesson.status == "approved":
        fail_pending_reservation(s, lesson_id, "content", err)
    else:
        lesson.status = "failed"
    s.commit()


def run_pipeline(lesson_id: str, source_filter: list[int] | None = None, feedback: str = "",
                 audit_sources: bool = True) -> None:
    """audit_sources=False：复用现有素材、不重跑素材审核（导读重新生成用，避免删素材牵连其他产物）。"""
    stages_out: dict[int, dict] = {}

    def _run_llm_stage(stage: int, fn, retry: bool):
        with SessionLocal() as s:
            t = _stage_ctx(s, lesson_id, stage)
            _set(s, t, "running")
        attempts = 2 if retry else 1
        err = ""
        for attempt in range(attempts):
            try:
                out = fn()
                with SessionLocal() as s:
                    t = _stage_ctx(s, lesson_id, stage)
                    t.retried = attempt
                    _set(s, t, "done", output=out)
                stages_out[stage] = out
                return
            except Exception as e:  # noqa: BLE001
                err = str(e)
        with SessionLocal() as s:
            _fail(s, lesson_id, stage, f"Stage {stage} 失败: {err}")
        raise RuntimeError(f"Stage {stage} 失败: {err}")

    # Stage 0 课题解析（教材锚点功能暂缓，后期以结构化目录配置回归）
    with SessionLocal() as s:
        t = _stage_ctx(s, lesson_id, 0)
        _set(s, t, "running")
        lesson = s.get(Lesson, lesson_id)
        course = {"name": lesson.topic, "outline": [], "era": None, "id": "open"}
        _set(s, t, "done", output=course)
        stages_out[0] = course

    # Stage 1 素材采集（老师勾选素材：勾了什么用什么，无自动检索路径；source_filter=None 缺省=全部未剔除素材）
    with SessionLocal() as s:
        t = _stage_ctx(s, lesson_id, 1)
        _set(s, t, "running")
        if source_filter is None:
            saved = s.scalars(select(Source).where(
                Source.lesson_id == lesson_id, Source.excluded.is_(False))).all()
        else:
            saved = s.scalars(select(Source).where(
                Source.lesson_id == lesson_id, Source.id.in_(source_filter), Source.excluded.is_(False))).all()
        if not saved:
            _fail(s, lesson_id, 1, "无可用水素材" if source_filter is None else "请至少勾选 1 条素材")
            return
        picked = [r.id for r in saved]
        _set(s, t, "done", output={"count": len(saved),
                                   "mode": "teacher_picked" if source_filter is not None else "all_unexcluded"})
        stages_out[1] = {"count": len(saved)}

    # Stage 2 素材审核：不通过的素材直接从库中删除
    with SessionLocal() as s:
        t = _stage_ctx(s, lesson_id, 2)
        _set(s, t, "running")
        rows = s.scalars(select(Source).where(Source.lesson_id == lesson_id, Source.id.in_(picked))).all()
        src_list = [
            {"db_id": r.id, "title": r.title, "author": r.author, "excerpt": r.excerpt,
             "voteup": r.voteup, "authority_level": r.authority_level, "url": r.url}
            for r in rows
        ]
        bad_idx, reasons = roles.source_audit(stages_out[0], src_list) if audit_sources else ([], [])
        bad_db_ids = {src_list[i]["db_id"] for i in bad_idx}
        if bad_db_ids:
            s.query(Source).filter(Source.id.in_(bad_db_ids)).delete(synchronize_session=False)
            s.commit()
        _set(s, t, "done", output={"removed": len(bad_db_ids), "kept": len(src_list) - len(bad_db_ids),
                                   "reasons": reasons[:5], "skipped": not audit_sources})

    # 素材快照（审核后重取；权威优先排序，仅限老师勾选的素材）
    def _snapshot() -> list[dict]:
        with SessionLocal() as s:
            rows = s.scalars(select(Source).where(Source.lesson_id == lesson_id, Source.id.in_(picked))).all()
            return sorted(
                [
                    {"db_id": r.id, "title": r.title, "author": r.author, "excerpt": r.excerpt,
                     "voteup": r.voteup, "authority_level": r.authority_level, "url": r.url}
                    for r in rows
                ],
                key=lambda x: (x["authority_level"] >= 3, x["voteup"]),
                reverse=True,
            )

    sources = _snapshot()

    # Stage 3 事实抽取（重试 1）+ 时代范围确定性过滤
    _run_llm_stage(3, lambda: roles.extract_facts(stages_out[0], sources), retry=True)
    dims = stages_out[3]["dims"]
    dims, dropped_era = filter_by_era(dims, stages_out[0].get("era"))
    if dropped_era:
        with SessionLocal() as s:
            t = _stage_ctx(s, lesson_id, 3)
            t.output_json = {**stages_out[3], "dropped_era": dropped_era}
            s.commit()
    stages_out[3]["dims"] = dims

    # Stage 4 KG 抽取（重试 1，fail closed）：LLM 抽取 + 代码回验，产出有效三元组
    _run_llm_stage(4, lambda: roles.extract_kg(stages_out[0], sources), retry=True)
    valid_triples, kg_degraded = audit_kg(stages_out[4].get("triples") or [], sources)
    kg = {"entities": stages_out[4].get("entities") or [], "triples": valid_triples, "degraded": kg_degraded}
    stages_out[4] = kg

    # Stage 5 史实核对：坏事实定向剔除（spec 6.1 降级或丢弃；全空才 fail closed）
    with SessionLocal() as s:
        t = _stage_ctx(s, lesson_id, 5)
        _set(s, t, "running")
    bad = roles.fact_check(stages_out[0], dims, kg=kg)
    frags = [b["fragment"] for b in bad if b.get("fragment")]
    if frags:
        for d in dims:
            d["facts"] = [f for f in d["facts"] if not any(fr in f["text"] for fr in frags)]
        dims = [d for d in dims if d["facts"]]
        stages_out[3]["dims"] = dims
    # 自愈：维度缺失（era 过滤/核对剔除导致）→ 补抽一次并同样过滤核对
    missing = [d for d in DIM_ORDER if not any(x["dim"] == d and x["facts"] for x in dims)]
    if missing:
        for _ in range(2):
            try:
                extra = roles.extract_facts(stages_out[0], sources)["dims"]
            except Exception:
                break
            extra = [d for d in extra if d["dim"] in missing and d["facts"]]
            extra, _ = filter_by_era(extra, stages_out[0].get("era"))
            bad2 = roles.fact_check(stages_out[0], extra, kg=kg)
            frags2 = [b["fragment"] for b in bad2 if b.get("fragment")]
            for d in extra:
                d["facts"] = [f for f in d["facts"] if not any(fr in f["text"] for fr in frags2)]
            for d in extra:
                if d["facts"] and not any(x["dim"] == d["dim"] for x in dims):
                    dims.append(d)
            missing = [d for d in DIM_ORDER if not any(x["dim"] == d and x["facts"] for x in dims)]
            if not missing:
                break
        stages_out[3]["dims"] = dims
    # 阈值：总维度 >=6 且 起因/经过/结果 至少命中 2（叙事完整性，缺一断链）
    def _dims_ok(ds) -> bool:
        narr = sum(1 for d in ds if d["dim"] in ("起因", "经过", "结果"))
        return len(ds) >= 6 and narr >= 2

    if not _dims_ok(dims):
        _fail(s, lesson_id, 5, f"史实核对后维度不足（缺 {missing or '多项'}），无法成屏")
        return
    with SessionLocal() as s:
        t = _stage_ctx(s, lesson_id, 5)
        _set(s, t, "done", output={"dropped_facts": frags})

    # Stage 6 观点聚类（重试 1）
    _run_llm_stage(6, lambda: {"stances": roles.cluster_viewpoints(stages_out[0], sources)}, retry=True)

    # Stage 8 主题选择（图形规划已移除：每维 LLM 图形调用省掉，仅保留主题选择）
    _run_llm_stage(
        8,
        lambda: {"theme": roles.theme_pick(stages_out[0]["name"], stages_out[0]["outline"], THEME_IDS)},
        retry=False,
    )
    theme = stages_out[8]["theme"]

    # Stage 9 适宜性审核（fail closed；三问屏已移除，仅审事实）
    with SessionLocal() as s:
        t = _stage_ctx(s, lesson_id, 9)
        _set(s, t, "running")
    try:
        roles.suitability_check(dims)
    except roles.ReviewRejected as e:
        _fail(s, lesson_id, 9, f"{e.gate}: {e.issues}")
        return
    except Exception as ee:  # noqa: BLE001
        _fail(s, lesson_id, 9, f"适宜性审核执行失败: {ee}")
        return
    with SessionLocal() as s:
        t = _stage_ctx(s, lesson_id, 9)
        _set(s, t, "done", output={"verdict": "pass"})

    # Stage 10 结构校验 + 落库
    with SessionLocal() as s:
        t = _stage_ctx(s, lesson_id, 10)
        _set(s, t, "running")
        lesson = s.get(Lesson, lesson_id)  # 会话内重取，避免 detached 实例丢写
        try:
            # 权威与溯源：zhihu_ext 引用低权威来源的事实无条件丢弃（防幻觉闸门，不区分模式）；
            # 空引用（无溯源）的事实单独丢弃并记录
            dropped_auth = []
            for d in dims:
                keep = []
                for f in d["facts"]:
                    idxs = f.get("source_idx") or []
                    if is_low_authority_ext(f, sources) or not idxs:
                        dropped_auth.append(f["text"][:30])
                        continue
                    keep.append(f)
                d["facts"] = keep
            dims = [d for d in dims if d["facts"]]
            if not _dims_ok(dims):
                raise ValueError(f"权威过滤后维度不足: {[d['dim'] for d in dims]}，已丢弃: {dropped_auth}")
            content = build_lesson(lesson.topic, stages_out[0], dims, theme, sources,
                                   kg=kg, mode=lesson.mode)
            marks = language_check(content["sections"])
            content["review_marks"] = marks
            # 主题描述改为按需生成（POST /description/generate），不再占用每次生成的一次 LLM 调用
            # spec: product-review-gate——产物落草稿（pending_review），正式列由审核 approve 写入
            from .product_gate import submit_draft
            if submit_draft(s, lesson, "content", content) is None:
                content["review_marks"].append("已有在途待审草稿，本次产物未入队")
            lesson.updated_at = _now()
            _set(s, t, "done", output={"marks": marks, "dropped_authority": dropped_auth})
            s.commit()
        except Exception as e:  # noqa: BLE001
            _fail(s, lesson_id, 10, str(e))
            return

    # 主题描述：首次生成且为空时自动补一次（失败不影响课件本身，可在课件库手动重试）
    try:
        facts_text = "；".join(
            f.get("text", "") for sec in content.get("sections") or []
            for f in sec.get("fact") or [] if f.get("text")
        )
        with SessionLocal() as s:
            lesson = s.get(Lesson, lesson_id)
            need = bool(lesson and facts_text and not (lesson.description or "").strip())
            topic = lesson.topic if lesson else ""
        if need:
            desc = roles.lesson_description(topic, facts_text)[:300]
            with SessionLocal() as s:
                lesson = s.get(Lesson, lesson_id)
                if lesson is not None and not (lesson.description or "").strip():
                    lesson.description = desc
                    lesson.updated_at = _now()
                    s.commit()
    except Exception:  # noqa: BLE001
        pass
