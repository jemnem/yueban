"""事实基座：从课题素材同步抽取 7 维事实并独立存储。

设计约束：
- 事实是素材的派生数据，不作为第二层可见结构；工作台只在底座卡显示摘要行。
- 抽取失败必须降级（保留旧事实、不抛异常），采集本身仍算成功，产物生成回退旧逻辑。
- 每条事实记录引用素材的 Source 行 id（refs），「核对」= 引用仍指向未剔除素材。
"""
import hashlib
import json

from sqlalchemy import select

from ..agents import roles
from ..db import SessionLocal
from ..models import GenerationTask, Lesson, Source, utcnow
from .materials import unexcluded_ids

FACT_DIMS = ("时间", "地点", "人物", "事件", "起因", "经过", "结果")


def _sources(s, lesson_id: str) -> list[dict]:
    rows = s.scalars(
        select(Source)
        .where(Source.lesson_id == lesson_id, Source.excluded.is_(False))
        .order_by(Source.id)).all()
    return [{"id": r.id, "title": r.title, "author": r.author, "excerpt": r.excerpt,
             "voteup": r.voteup, "authority_level": r.authority_level, "url": r.url} for r in rows]


def _normalize(raw_dims: list, sources: list[dict]) -> list[dict]:
    """固定 7 维顺序；source_idx（0-based，与抽取提示词的素材序号一致）解析为稳定 Source id。"""
    by_dim = {d.get("dim"): d for d in raw_dims if isinstance(d, dict)}
    out = []
    for dim in FACT_DIMS:
        facts = []
        for f in (by_dim.get(dim) or {}).get("facts") or []:
            if not isinstance(f, dict):
                continue
            text = str(f.get("text") or "").strip()
            if not text:
                continue
            idx = [i for i in (f.get("source_idx") or []) if isinstance(i, int)]
            refs = [sources[i]["id"] for i in idx if 0 <= i < len(sources)]
            facts.append({"text": text[:200], "track": f.get("track") or "",
                          "source_idx": idx, "refs": refs})
        out.append({"dim": dim, "facts": facts})
    return out


def _rev(dims: list[dict]) -> str:
    payload = json.dumps(dims, ensure_ascii=False, sort_keys=True)
    return "f" + hashlib.sha1(payload.encode()).hexdigest()[:6]


def extract_and_store(s, lesson: Lesson) -> dict:
    """抽取 7 维事实并写回 lesson；失败降级不抛（保留旧事实）。"""
    sources = _sources(s, lesson.id)
    if not sources:
        lesson.facts_json = None
        lesson.facts_rev = ""
        s.commit()
        return facts_summary(s, lesson)
    try:
        raw = roles.extract_facts({"name": lesson.topic, "outline": [], "era": None}, sources)
        dims = _normalize(raw.get("dims") or [], sources)
    except Exception as e:  # noqa: BLE001  事实抽取失败不阻塞采集
        return {**facts_summary(s, lesson), "degraded": True, "error": str(e)[:200]}
    lesson.facts_json = {"dims": dims}
    lesson.facts_rev = _rev(dims)
    s.commit()
    return facts_summary(s, lesson)


def _stage(lesson_id: str, stage: int, status: str, output=None, error: str = "") -> None:
    with SessionLocal() as s:
        t = s.scalar(select(GenerationTask).where(
            GenerationTask.lesson_id == lesson_id, GenerationTask.stage == stage))
        if not t:
            t = GenerationTask(lesson_id=lesson_id, stage=stage)
            s.add(t)
        t.status = status
        if output is not None:
            t.output_json = output
        t.error = error[:500]
        if status == "running":
            t.started_at = utcnow()
            t.finished_at = None
        else:
            t.finished_at = utcnow()
        s.commit()


def mark_failed(lesson_id: str, err: str) -> None:
    """顶层兜底：事实抽取异常只落工序状态，素材与采集结果不受影响。"""
    _stage(lesson_id, 305, "failed", error=f"事实抽取异常: {err[:300]}")
    _stage(lesson_id, 306, "failed", error="事实未抽取，跳过核对")


def run_extraction(lesson_id: str) -> dict:
    """独立的事实抽取工序（采集完成后自动调用，也可由工作台单独重试）。

    与素材采集解耦：失败只写 305/306 工序状态，不抛异常、不影响采集成功；
    产物生成在无事实时回退旧逻辑（自行从素材抽取）。
    """
    _stage(lesson_id, 305, "running")
    try:
        with SessionLocal() as s:
            lesson = s.get(Lesson, lesson_id)
            summary = extract_and_store(s, lesson) if lesson else {"degraded": True, "error": "课件不存在"}
    except Exception as e:  # noqa: BLE001
        summary = {"degraded": True, "error": str(e)[:200]}
    if summary.get("degraded"):
        _stage(lesson_id, 305, "failed", error=str(summary.get("error") or "事实抽取失败")[:400])
        _stage(lesson_id, 306, "failed", error="事实未抽取，跳过核对")
    else:
        _stage(lesson_id, 305, "done", output={
            "total": summary.get("total", 0),
            "dims": sum(1 for d in summary.get("dims") or [] if d.get("count")),
        })
        _stage(lesson_id, 306, "done", output={
            "checked": summary.get("checked", 0),
            "total": summary.get("total", 0),
            "gaps": summary.get("gaps") or [],
        })
    return summary


def facts_summary(s, lesson: Lesson) -> dict:
    """工作台摘要：7 维计数、核对数、缺口维度 + 完整事实（抽屉事实清单用）。"""
    live = set(unexcluded_ids(s, lesson.id))
    by_dim = {d.get("dim"): d for d in (lesson.facts_json or {}).get("dims") or [] if isinstance(d, dict)}
    dims, gaps = [], []
    total = checked = 0
    for dim in FACT_DIMS:
        rows = []
        raw_facts = (by_dim.get(dim) or {}).get("facts") or []
        for f in raw_facts:
            text = str(f.get("text") or "").strip()
            refs = [r for r in (f.get("refs") or []) if r in live]
            # 不可溯源的事实不对外展示、不计入维度：它们仍保留在 facts_json 里供重抽/修复，
            # 但不能让老师误以为这一维已有可用事实。
            if not text or not refs:
                continue
            rows.append({"text": text, "track": f.get("track") or "", "refs": refs, "checked": True})
        total += len(rows)
        checked += len(rows)
        if not rows:
            gaps.append(dim)
        dims.append({"dim": dim, "count": len(rows), "status": "ok" if rows else "missing",
                     "facts": rows})
    return {"dims": dims, "total": total, "checked": checked, "gaps": gaps,
            "rev": lesson.facts_rev or "", "has_facts": total > 0, "degraded": False}
