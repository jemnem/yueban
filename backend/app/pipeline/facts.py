"""事实基座：从课题素材同步抽取 7 维事实并独立存储。

设计约束：
- 事实是素材的派生数据，不作为第二层可见结构；工作台只在底座卡显示摘要行。
- 抽取失败必须降级（保留旧事实、不抛异常），采集本身仍算成功，产物生成回退旧逻辑。
- 每条事实记录引用素材的 Source 行 id（refs），「核对」= 引用仍指向未剔除素材。

数据访问统一走 pipeline.store / pipeline.materials（驱动无关）。
"""
import hashlib
import json

from ..agents import roles
from ..constants import FACT_DIMS
from . import store
from .decisions import build_facts_summary
from .materials import unexcluded_ids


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


def extract_and_store(lesson_id: str) -> dict:
    """抽取 7 维事实并写回 lesson；失败降级不抛（保留旧事实）。"""
    lesson = store.get_lesson(lesson_id)
    sources = store.load_sources(lesson_id)
    if not sources:
        store.update_lesson(lesson_id, {"facts_json": None, "facts_rev": ""})
        return facts_summary(lesson_id)
    try:
        raw = roles.extract_facts({"name": lesson["topic"], "outline": [], "era": None}, sources)
        dims = _normalize(raw.get("dims") or [], sources)
    except Exception as e:  # noqa: BLE001  事实抽取失败不阻塞采集
        return {**facts_summary(lesson_id), "degraded": True, "error": str(e)[:200]}
    store.update_lesson(lesson_id, {"facts_json": {"dims": dims}, "facts_rev": _rev(dims)})
    return facts_summary(lesson_id)


def mark_failed(lesson_id: str, err: str) -> None:
    """顶层兜底：事实抽取异常只落工序状态，素材与采集结果不受影响。"""
    store.stage_upsert(lesson_id, 305, "failed", error=f"事实抽取异常: {err[:300]}")
    store.stage_upsert(lesson_id, 306, "failed", error="事实未抽取，跳过核对")


def run_extraction(lesson_id: str) -> dict:
    """独立的事实抽取工序（采集完成后自动调用，也可由工作台单独重试）。

    与素材采集解耦：失败只写 305/306 工序状态，不抛异常、不影响采集成功；
    产物生成在无事实时回退旧逻辑（自行从素材抽取）。
    """
    store.stage_upsert(lesson_id, 305, "running")
    try:
        summary = extract_and_store(lesson_id) if store.get_lesson(lesson_id) \
            else {"degraded": True, "error": "课件不存在"}
    except Exception as e:  # noqa: BLE001
        summary = {"degraded": True, "error": str(e)[:200]}
    if summary.get("degraded"):
        store.stage_upsert(lesson_id, 305, "failed",
                           error=str(summary.get("error") or "事实抽取失败")[:400])
        store.stage_upsert(lesson_id, 306, "failed", error="事实未抽取，跳过核对")
    else:
        store.stage_upsert(lesson_id, 305, "done", output={
            "total": summary.get("total", 0),
            "dims": sum(1 for d in summary.get("dims") or [] if d.get("count")),
        })
        store.stage_upsert(lesson_id, 306, "done", output={
            "checked": summary.get("checked", 0),
            "total": summary.get("total", 0),
            "gaps": summary.get("gaps") or [],
        })
    return summary


def facts_summary(lesson_id: str) -> dict:
    """工作台摘要：7 维计数、核对数、缺口维度 + 完整事实（抽屉事实清单用）。
    聚合语义在 decisions.build_facts_summary（双轨共用），这里只负责取数。"""
    lesson = store.get_lesson(lesson_id)
    if lesson is None:
        return {"dims": [], "total": 0, "checked": 0, "gaps": list(FACT_DIMS),
                "rev": "", "has_facts": False, "degraded": True, "error": "课件不存在"}
    live = set(unexcluded_ids(lesson_id))
    return build_facts_summary((lesson.get("facts_json") or {}).get("dims") or [],
                               live, lesson.get("facts_rev") or "")
