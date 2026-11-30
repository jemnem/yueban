"""素材采集编排器（design D5，tasks 5.1-5.2）：主检索 → 直答研读 → 引用反查 → 覆盖度检查 → 补采（≤2 轮）→ 落 acquisition_json。
采集态由 stages 推断（仿 sandbox GET 模式），不设独立 status 字段；失败沿用 sandbox_runner 的 fail 模式。
素材去重：按 normalize_url 对已存在 Source 去重，同一课题重复采集不堆重复行。
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from sqlalchemy import func, select

from ..agents import roles
from ..db import SessionLocal
from ..models import GenerationTask, Lesson, Source
from ..pipeline.facts import FACT_DIMS, run_extraction
from ..pipeline.materials import MIN_CHARS, MIN_SOURCES
from ..pipeline.needs import NEEDS
from ..pipeline.verify_refs import normalize_url, verify_references
from ..tools import zhihu_client

STAGES = {300: "主检索", 301: "直答研读", 302: "引用反查", 303: "全网补检", 304: "定向补采",
          305: "事实抽取", 306: "事实核对"}
ZHIDA_MODELS = {"fast": "zhida-fast-1p5", "thinking": "zhida-thinking-1p5"}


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


def _set_stage(lesson_id: str, stage: int, status: str, output=None, error: str = "") -> None:
    with SessionLocal() as s:
        _set(s, _stage(s, lesson_id, stage), status, output=output, error=error)


def _fail(lesson_id: str, stage: int, err: str) -> None:
    _set_stage(lesson_id, stage, "failed", error=err)


def fail_acquisition(lesson_id: str, err: str) -> None:
    """顶层兜底：流水线任何未捕获异常都标记失败（API 后台任务调用，仿 fail_sandbox）"""
    _fail(lesson_id, 300, f"采集异常: {err[:400]}")


def _merge_sources(lesson_id: str, items: list[dict]) -> list[int]:
    """入库并按 normalize_url 去重（对已有 Source 与本批内均去重），返回新增 Source id"""
    with SessionLocal() as s:
        existing = {normalize_url(r.url) for r in s.scalars(
            select(Source).where(Source.lesson_id == lesson_id, Source.url != "")).all()}
    new_items, seen = [], set()
    for it in items:
        norm = normalize_url(it.get("url") or "")
        if not norm or norm in existing or norm in seen:
            continue
        seen.add(norm)
        new_items.append(it)
    return [x.id for x in zhihu_client.save_sources(lesson_id, new_items)]


def _load_sources(lesson_id: str) -> list[dict]:
    with SessionLocal() as s:
        rows = s.scalars(select(Source).where(Source.lesson_id == lesson_id, Source.excluded.is_(False))
                         .order_by(Source.id)).all()
        return [{"id": r.id, "title": r.title, "author": r.author, "excerpt": r.excerpt,
                 "voteup": r.voteup, "authority_level": r.authority_level, "url": r.url} for r in rows]


def _pin_evidence(coverage: list[dict], srcs: list[dict]) -> None:
    """evidence idx 固化为 Source 行 id（spec 7.1：审阅按行 id 关联，非快照序号）"""
    for c in coverage:
        c["evidence"] = [srcs[i]["id"] for i in c["evidence"] if i < len(srcs)]


def _save_report(lesson_id: str, report: dict) -> None:
    with SessionLocal() as s:
        lesson = s.get(Lesson, lesson_id)
        lesson.acquisition_json = report
        lesson.updated_at = _now()
        s.commit()


def run_acquisition(lesson_id: str, model: str = "fast", focus_dims: list[str] | None = None) -> None:
    with SessionLocal() as s:
        lesson = s.get(Lesson, lesson_id)
        if not lesson:
            return
        topic = lesson.topic

    # Stage 300 主检索 + Stage 301 直答研读并行：两者只依赖 topic，互不阻塞。
    # 300 一次取 30 条并复用为 302 的核对池，省掉 302 的重复 topic 检索。
    _set_stage(lesson_id, 300, "running")
    pool = ThreadPoolExecutor(max_workers=2)
    f_search = pool.submit(zhihu_client.search, topic, 30)
    f_brief = pool.submit(zhihu_client.zhida_brief, topic, NEEDS,
                          ZHIDA_MODELS.get(model, ZHIDA_MODELS["fast"]))
    try:
        items = f_search.result()
    except zhihu_client.QuotaExceeded as e:
        _fail(lesson_id, 300, str(e))
        pool.shutdown(wait=False, cancel_futures=True)
        return
    except Exception as e:  # noqa: BLE001
        _fail(lesson_id, 300, f"主检索失败: {e}")
        pool.shutdown(wait=False, cancel_futures=True)
        return
    saved = _merge_sources(lesson_id, items)
    _set_stage(lesson_id, 300, "done", output={"fetched": len(items), "saved": len(saved)})

    # 300 成功后才登记 301 工序：主检索失败时采集直接终止，不产生后续工序行
    _set_stage(lesson_id, 301, "running")
    brief: dict | None = None
    try:
        brief = f_brief.result()
    except Exception as e:  # noqa: BLE001  直答失败降级纯检索路径，不 fail
        _set_stage(lesson_id, 301, "done", output={"degraded": True, "error": str(e)[:200]})
    else:
        _set_stage(lesson_id, 301, "done", output={"degraded": False,
                                                   "sections": sorted(brief["sections"]), "refs": len(brief["refs"])})
    pool.shutdown(wait=True)

    # Stage 302 引用反查：复用 300 的检索池核对；命中素材入库去重合并，未命中只进报告
    _set_stage(lesson_id, 302, "running")
    verified, unverified = [], []
    if brief and brief["refs"]:
        verified, unverified = verify_references(brief["refs"], topic, pool_items=items)
    _merge_sources(lesson_id, verified)
    _set_stage(lesson_id, 302, "done", output={"verified": len(verified), "unverified": len(unverified)})

    # 事实缺口定向补采（工作台缺口徽标直达）：按缺失维度追加检索
    focus = [d for d in (focus_dims or []) if d in FACT_DIMS][:len(FACT_DIMS)]
    if focus:
        _set_stage(lesson_id, 304, "running")
        focus_log: list[dict] = []
        for dim in focus:
            query = f"{topic} {dim}"
            try:
                saved_ids = _merge_sources(lesson_id, zhihu_client.search(query))
                focus_log.append({"dim": dim, "query": query, "saved": len(saved_ids)})
            except zhihu_client.QuotaExceeded as e:  # 额度尽 → 停止补采，如实记录，不 fail
                focus_log.append({"dim": dim, "query": query, "error": str(e)})
                break
            except Exception as e:  # noqa: BLE001
                focus_log.append({"dim": dim, "query": query, "error": str(e)[:200]})
        _set_stage(lesson_id, 304, "done", output={"focus_dims": focus, "log": focus_log})

    # Stage 303 全网补检（兜底）：站内素材条数/内容不足时，用知乎全网搜索补一轮；
    # 失败降级为「补检失败」，不影响已采到的站内素材。
    sources = _load_sources(lesson_id)
    total_chars = sum(len(x.get("excerpt") or "") for x in sources)
    global_supplement = None
    if len(sources) < MIN_SOURCES or total_chars < MIN_CHARS:
        _set_stage(lesson_id, 303, "running")
        try:
            fetched = zhihu_client.global_search(topic)
            saved_ids = _merge_sources(lesson_id, fetched)
            global_supplement = {
                "triggered": True,
                "reason": f"站内素材不足（{len(sources)} 条 / {total_chars} 字）",
                "fetched": len(fetched), "saved": len(saved_ids),
                "total_after": len(_load_sources(lesson_id)),
            }
        except Exception as e:  # noqa: BLE001  补检失败降级，采集仍成功
            global_supplement = {"triggered": True, "fetched": 0, "saved": 0, "error": str(e)[:200]}
        _set_stage(lesson_id, 303, "done", output=global_supplement)

    # Stage 305 事实抽取 + Stage 306 引用核对：独立工序，失败只记录状态、不影响采集成功
    # （工作台可单独重试事实抽取，见 POST /api/lessons/{id}/facts/extract）
    run_extraction(lesson_id)

    # Stage 307 覆盖度核查（自动）：9 项需求逐项裁决；失败降级，不影响采集成功
    coverage: list[dict] = []
    coverage_degraded = False
    _set_stage(lesson_id, 307, "running")
    try:
        srcs = _load_sources(lesson_id)
        coverage = roles.coverage_check(NEEDS, srcs, topic)
        _pin_evidence(coverage, srcs)
        missing = [c["id"] for c in coverage if c.get("verdict") != "satisfied"]
        _set_stage(lesson_id, 307, "done", output={
            "total": len(coverage),
            "satisfied": len(coverage) - len(missing),
            "missing": missing,
        })
    except Exception as e:  # noqa: BLE001  覆盖度是质量诊断，失败只降级
        coverage_degraded = True
        _set_stage(lesson_id, 307, "failed", error=f"覆盖度核查失败: {e}"[:300])

    _save_report(lesson_id, {
        "brief_sections": brief["sections"] if brief else {},
        "refs_verified": [{"title": v["title"], "url": v["url"], "origin": "zhida_verified"} for v in verified],
        "refs_unverified": [{"title": r.get("title", ""), "url": r.get("url", "")} for r in unverified],
        "coverage": coverage,
        "supplement_log": [],
        "auto_pruned": 0,
        "degraded": not brief,
        "coverage_degraded": coverage_degraded,
        "dims_basic_missing": any(c.get("id") == "dims_basic" and c.get("verdict") == "missing" for c in coverage),
        "global_supplement": global_supplement,
    })


class NoSourcesError(Exception):
    """重新核查无可用水素材（全部被剔除或未采集）"""


def recheck_coverage(lesson_id: str) -> dict:
    """重新核查（spec 7.2）：对未剔除素材重跑覆盖度检查（1 次 LLM 调用），仅更新报告 coverage 与 dims_basic_missing"""
    with SessionLocal() as s:
        lesson = s.get(Lesson, lesson_id)
        if not lesson:
            raise LookupError("lesson 不存在")
        topic = lesson.topic
    srcs = _load_sources(lesson_id)
    if not srcs:
        raise NoSourcesError("无可用水素材，请先采集或恢复被剔除素材")
    coverage = roles.coverage_check(NEEDS, srcs, topic)
    _pin_evidence(coverage, srcs)
    with SessionLocal() as s:
        lesson = s.get(Lesson, lesson_id)
        report = dict(lesson.acquisition_json or {})
        report["coverage"] = coverage
        report["coverage_degraded"] = False  # 手动重新核查成功即恢复
        report["dims_basic_missing"] = any(c["id"] == "dims_basic" and c["verdict"] == "missing" for c in coverage)
        lesson.acquisition_json = report
        lesson.updated_at = _now()
        s.commit()
    return get_acquisition(lesson_id)


def get_acquisition(lesson_id: str) -> dict | None:
    """前端轮询组装（仿 sandbox GET）：采集态由 stages 推断 + acquisition_json 报告"""
    with SessionLocal() as s:
        lesson = s.get(Lesson, lesson_id)
        if not lesson:
            return None
        tasks = s.scalars(
            select(GenerationTask)
            .where(GenerationTask.lesson_id == lesson_id, GenerationTask.stage.between(300, 399))
            .order_by(GenerationTask.stage)
        ).all()
        count = s.scalar(select(func.count()).select_from(Source).where(Source.lesson_id == lesson_id)) or 0
        report = lesson.acquisition_json or {}
        return {
            "stages": [{"stage": t.stage, "status": t.status, "error": t.error,
                        "output": t.output_json} for t in tasks],
            "brief": report.get("brief_sections") or {},
            "coverage": report.get("coverage") or [],
            "refs_verified": report.get("refs_verified") or [],  # 前端来源徽标用（refs_verified url 集合比对）
            "refs_unverified": report.get("refs_unverified") or [],
            "degraded": bool(report.get("degraded")),
            "coverage_degraded": bool(report.get("coverage_degraded")),
            "dims_basic_missing": bool(report.get("dims_basic_missing")),
            "auto_pruned": int(report.get("auto_pruned") or 0),
            "global_supplement": report.get("global_supplement"),
            "candidates_count": count,
        }
