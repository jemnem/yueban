"""GenerationPipeline：编号阶段（v1.5：导读去图形、去三问屏）
0 课题锚点 → 1 素材采集 → 2 素材审核 → 3 事实抽取(+era过滤) → 4 KG抽取 → 5 史实核对(剔除)
→ 6 观点聚类 → 8 主题选择 → 9 适宜性审核 → 10 结构校验落库（7 问题生成已移除）
BackgroundTasks 执行；阶段 3/4/6 失败重试 1 次；审核闸门 fail closed；
任一阶段失败保留已完成产物（选项 A：不续跑）。

数据访问统一走 pipeline.store（驱动无关：SQLA / CloudBase REST）。
"""
from threading import Semaphore, Lock

from ..agents import roles
from . import store
from .checks import DIM_ORDER, audit_kg, build_lesson, check_authority, filter_by_era, is_low_authority_ext, language_check

# 与 frontend/src/design-system/themes/ 的主题文件一一对应；新增主题时同步
THEME_IDS = ["default", "late-qing", "republic", "song", "tang"]

_running = Semaphore(3)
_running_count = {"n": 0}
_lock = Lock()


def try_acquire(max_concurrent: int) -> bool:
    with _lock:
        if _running_count["n"] >= max_concurrent:
            return False
        _running_count["n"] += 1
        return True


def release() -> None:
    with _lock:
        _running_count["n"] -= 1


# reset_stages 供 API 层触发端点使用（sandbox/script/inquiry/采集共用）
reset_stages = store.reset_stages


def run_pipeline(lesson_id: str, source_filter: list[int] | None = None, feedback: str = "",
                 audit_sources: bool = True) -> None:
    """audit_sources=False：复用现有素材、不重跑素材审核（导读重新生成用，避免删素材牵连其他产物）。"""
    stages_out: dict[int, dict] = {}

    def _run_llm_stage(stage: int, fn, retry: bool):
        store.stage_upsert(lesson_id, stage, "running")
        attempts = 2 if retry else 1
        err = ""
        for attempt in range(attempts):
            try:
                out = fn()
                store.stage_upsert(lesson_id, stage, "done", output=out, retried=attempt)
                stages_out[stage] = out
                return
            except Exception as e:  # noqa: BLE001
                err = str(e)
        store.fail_stage(lesson_id, stage, "content", f"Stage {stage} 失败: {err}")
        raise RuntimeError(f"Stage {stage} 失败: {err}")

    # Stage 0 课题解析（教材锚点功能暂缓，后期以结构化目录配置回归）
    lesson = store.get_lesson(lesson_id)
    if lesson is None:
        return
    course = {"name": lesson["topic"], "outline": [], "era": None, "id": "open"}
    store.stage_upsert(lesson_id, 0, "running")
    store.stage_upsert(lesson_id, 0, "done", output=course)
    stages_out[0] = course

    # Stage 1 素材采集（老师勾选素材：勾了什么用什么，无自动检索路径；source_filter=None 缺省=全部未剔除素材）
    store.stage_upsert(lesson_id, 1, "running")
    saved = store.load_sources(lesson_id, excluded=False,
                               ids=None if source_filter is None else source_filter)
    if not saved:
        store.fail_stage(lesson_id, 1, "content",
                         "无可用水素材" if source_filter is None else "请至少勾选 1 条素材")
        return
    picked = [r["id"] for r in saved]
    stages_out[1] = {"count": len(saved)}
    store.stage_upsert(lesson_id, 1, "done",
                       output={"count": len(saved),
                               "mode": "teacher_picked" if source_filter is not None else "all_unexcluded"})

    # Stage 2 素材审核：不通过的素材直接从库中删除
    store.stage_upsert(lesson_id, 2, "running")
    rows = store.load_sources(lesson_id, excluded=None, ids=picked)
    src_list = [
        {"db_id": r["id"], "title": r["title"], "author": r["author"], "excerpt": r["excerpt"],
         "voteup": r["voteup"], "authority_level": r["authority_level"], "url": r["url"]}
        for r in rows
    ]
    bad_idx, reasons = roles.source_audit(stages_out[0], src_list) if audit_sources else ([], [])
    bad_db_ids = {src_list[i]["db_id"] for i in bad_idx}
    if bad_db_ids:
        store.delete_sources(list(bad_db_ids))
    store.stage_upsert(lesson_id, 2, "done",
                       output={"removed": len(bad_db_ids), "kept": len(src_list) - len(bad_db_ids),
                               "reasons": reasons[:5], "skipped": not audit_sources})

    # 素材快照（审核后重取；权威优先排序，仅限老师勾选的素材）
    def _snapshot() -> list[dict]:
        rows = store.load_sources(lesson_id, excluded=None, ids=picked)
        return sorted(
            [
                {"db_id": r["id"], "title": r["title"], "author": r["author"], "excerpt": r["excerpt"],
                 "voteup": r["voteup"], "authority_level": r["authority_level"], "url": r["url"]}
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
        store.stage_patch_output(lesson_id, 3, {**stages_out[3], "dropped_era": dropped_era})
    stages_out[3]["dims"] = dims

    # Stage 4 KG 抽取（重试 1，fail closed）：LLM 抽取 + 代码回验，产出有效三元组
    _run_llm_stage(4, lambda: roles.extract_kg(stages_out[0], sources), retry=True)
    valid_triples, kg_degraded = audit_kg(stages_out[4].get("triples") or [], sources)
    kg = {"entities": stages_out[4].get("entities") or [], "triples": valid_triples, "degraded": kg_degraded}
    stages_out[4] = kg

    # Stage 5 史实核对：坏事实定向剔除（spec 6.1 降级或丢弃；全空才 fail closed）
    store.stage_upsert(lesson_id, 5, "running")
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
        store.fail_stage(lesson_id, 5, "content",
                         f"史实核对后维度不足（缺 {missing or '多项'}），无法成屏")
        return
    store.stage_upsert(lesson_id, 5, "done", output={"dropped_facts": frags})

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
    store.stage_upsert(lesson_id, 9, "running")
    try:
        roles.suitability_check(dims)
    except roles.ReviewRejected as e:
        store.fail_stage(lesson_id, 9, "content", f"{e.gate}: {e.issues}")
        return
    except Exception as ee:  # noqa: BLE001
        store.fail_stage(lesson_id, 9, "content", f"适宜性审核执行失败: {ee}")
        return
    store.stage_upsert(lesson_id, 9, "done", output={"verdict": "pass"})

    # Stage 10 结构校验 + 落库
    store.stage_upsert(lesson_id, 10, "running")
    try:
        lesson = store.get_lesson(lesson_id)  # 会话内重取，避免写旧快照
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
        content = build_lesson(lesson["topic"], stages_out[0], dims, theme, sources,
                               kg=kg, mode=lesson["mode"])
        marks = language_check(content["sections"])
        content["review_marks"] = marks
        # 主题描述改为按需生成（POST /description/generate），不再占用每次生成的一次 LLM 调用
        # spec: product-review-gate——产物落草稿（pending_review），正式列由审核 approve 写入
        submitted = store.submit_draft(lesson_id, "content", content)
        if not submitted:
            content["review_marks"].append("已有在途待审草稿，本次产物未入队")
        store.update_lesson(lesson_id, {"updated_at": store.now_iso()})
        store.stage_upsert(lesson_id, 10, "done",
                           output={"marks": marks, "dropped_authority": dropped_auth})
    except Exception as e:  # noqa: BLE001
        store.fail_stage(lesson_id, 10, "content", str(e))
        return

    # 主题描述：首次生成且为空时自动补一次（失败不影响课件本身，可在课件库手动重试）
    try:
        facts_text = "；".join(
            f.get("text", "") for sec in content.get("sections") or []
            for f in sec.get("fact") or [] if f.get("text")
        )
        lesson = store.get_lesson(lesson_id)
        need = bool(lesson and facts_text and not (lesson.get("description") or "").strip())
        topic = lesson["topic"] if lesson else ""
        if need:
            desc = roles.lesson_description(topic, facts_text)[:300]
            lesson = store.get_lesson(lesson_id)
            if lesson is not None and not (lesson.get("description") or "").strip():
                store.update_lesson(lesson_id, {"description": desc,
                                                "updated_at": store.now_iso()})
    except Exception:  # noqa: BLE001
        pass
