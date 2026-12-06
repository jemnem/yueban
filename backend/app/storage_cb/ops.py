"""运营中心（ops-mvp1）的 CloudBase PG REST 实现（spec: add-ops-cloudbase-track）。

- 聚合复用 ops/metrics.aggregate 纯函数（REST 拉行 → Python，先例 stats P2-B5a）；
- 跨语句原子写下沉 RPC（ops_emit_insight / ops_adopt_insight / ops_abandon_action /
  ops_bump_review_round，迁移 20261202160000），先例 pipeline_stage_upsert；
- 单行状态转移走条件更新（status 前置态过滤）乐观并发，0 行回传 → 409 语义；
- LLM 起草（draft_cards）与规则求值（evaluate_rule）为纯逻辑，经 SimpleNamespace
  复用 SQLA 实现；llm_usage 落库经 tools/llm_client 既有驱动分发。
"""
from datetime import datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from . import client
from .lessons import LESSONS

OPS_RULES = "ops_rules"
OPS_RUNS = "ops_runs"
OPS_INSIGHTS = "ops_insights"
OPS_ACTIONS = "ops_actions"
SESSIONS = "play_sessions"

_GENERATING_TIMEOUT_MIN = 15
SCRIPT_STAGES = (400, 401, 402, 403, 404)  # script_runner.fail_stage 工序号段
_TZ_SH = ZoneInfo("Asia/Shanghai")


def _now():
    from ..models import utcnow
    return utcnow()


def _dt(v) -> "datetime":
    """REST ISO 串 → aware datetime（aggregate 需 datetime 比较）。"""
    if isinstance(v, datetime):
        return v
    return datetime.fromisoformat(str(v).replace("Z", "+00:00"))


def _iso(v) -> str:
    return v.isoformat() if hasattr(v, "isoformat") else v


def _range(ws, we) -> dict:
    """时间窗 [ws, we) 过滤（同键区间走 and 组合，先例 storage_cb/stats.py）。"""
    return {"and": f"(created_at.gte.{_iso(ws)},created_at.lt.{_iso(we)})"}


def _sh_today() -> str:
    return _now().astimezone(_TZ_SH).date().isoformat()


def _raise_409(msg: str) -> None:
    raise HTTPException(409, msg)


# ---------- 元数据：规则 / 课件 ----------

def current_rules() -> list[dict]:
    return client.select(OPS_RULES,
                         filters={"enabled": "eq.true", "is_current": "eq.true"})


def lessons_needed(ids: set[str]) -> dict[str, dict]:
    """看板/运行所需课件列（topic/上架态/剧本 JSON）。"""
    if not ids:
        return {}
    rows = client.select(LESSONS,
                         columns="id,topic,mode,is_published,script_status,script_json",
                         filters={"id": "in.(" + ",".join(sorted(ids)) + ")"})
    return {r["id"]: r for r in rows}


def _char_names(lesson: dict | None) -> dict[str, str]:
    chars = ((lesson.get("script_json") or {}).get("characters") or []) if lesson else []
    return {c.get("id", ""): c.get("name", "") for c in chars if isinstance(c, dict)}


# ---------- 聚合（拉行复用纯 Python，先例 stats P2-B5a） ----------

def lesson_stats(ws, we) -> dict:
    """窗口内剧本杀会话聚合：REST 拉行（过滤下推与 SQLA 轨一致）→ metrics.aggregate。"""
    from ..ops.metrics import aggregate
    rows = client.select(
        SESSIONS,
        columns="lesson_id,session_type,channel,user_id,character_id,abandon_node,verified,created_at",
        filters={"session_type": "eq.script", "channel": "neq.admin",
                 "user_id": "neq.", **_range(ws, we)})
    for r in rows:
        r["created_at"] = _dt(r["created_at"])
    return aggregate(rows, ws, we)


def product_counts(ws, we) -> dict[str, dict[str, int]]:
    """导读/沙盘/探究开局计数（与 dashboard 全量同口径：含 admin/匿名）。"""
    rows = client.select(
        SESSIONS, columns="lesson_id,session_type",
        filters={"session_type": "in.(guide,sandbox,inquiry)", **_range(ws, we)})
    counts: dict[str, dict[str, int]] = {}
    for r in rows:
        per = counts.setdefault(r["lesson_id"], {})
        per[r["session_type"]] = per.get(r["session_type"], 0) + 1
    return counts


# ---------- board / overview（只读域） ----------

def board(ws, we, ndays) -> dict:
    stats = lesson_stats(ws, we)
    counts = product_counts(ws, we)
    rules = current_rules()
    min_sample = int(rules[0]["min_sample"]) if rules else 10
    lessons = lessons_needed(set(stats) | set(counts))
    out = []
    for lid in sorted(set(stats) | set(counts)):
        lesson = lessons.get(lid)
        if lesson is None:
            continue
        st = stats.get(lid)
        if st is None and not (lesson.get("is_published")
                               and (lesson.get("script_status") or "") == "approved"):
            continue  # 无剧本数据且未上架的课题不上看板
        c = counts.get(lid, {})
        chars = []
        if st is not None:
            names = _char_names(lesson)
            for cs in sorted(st.chars.values(), key=lambda x: -x.n):
                chars.append({
                    "id": cs.character_id, "name": names.get(cs.character_id, cs.character_id),
                    "n": cs.n, "finished": cs.finished, "rate": cs.rate,
                    "low_sample": cs.n < min_sample,
                })
        out.append({
            "lesson_id": lid, "topic": lesson.get("topic", ""),
            "script_opens": st.n if st else 0,
            "script_finished": st.finished if st else 0,
            "script_rate": st.rate if st else 0.0,
            "chars": chars,
            "guide_opens": c.get("guide", 0),
            "sandbox_opens": c.get("sandbox", 0),
            "inquiry_opens": c.get("inquiry", 0),
        })
    out.sort(key=lambda r: (-r["script_opens"], r["topic"]))
    return {"window": {"start": _iso(ws), "end": _iso(we), "days": ndays},
            "min_sample": min_sample, "lessons": out}


def auto_ran_today() -> bool:
    rows = client.select(OPS_RUNS, columns="started_at", filters={"trigger": "eq.auto"},
                         order="started_at.desc", limit=1)
    if not rows:
        return False
    return _dt(rows[0]["started_at"]).astimezone(_TZ_SH).date().isoformat() == _sh_today()


def overview() -> dict:
    last = (client.select(OPS_RUNS, order="started_at.desc", limit=1) or [None])[0]
    statuses = [r["status"] for r in
                client.select(OPS_INSIGHTS, columns="status")]
    counts: dict[str, int] = {}
    for st in statuses:
        counts[st] = counts.get(st, 0) + 1
    active = client.select(OPS_ACTIONS, columns="id",
                           filters={"status": "in.(generating,reviewing,published)"})
    return {
        "last_run": None if last is None else {
            "id": last["id"], "trigger": last["trigger"], "status": last["status"],
            "window_days": last["window_days"],
            "started_at": last["started_at"], "finished_at": last.get("finished_at"),
            "insights_created": last.get("insights_created"),
            "llm_calls": last.get("llm_calls"),
        },
        "auto_due": not auto_ran_today(),
        "counts": {k: counts.get(k, 0) for k in ("pending", "adopted", "rejected", "archived")},
        "active_actions": len(active),
    }


# ---------- run（运行洞察） ----------

def run_insights(trigger: str, window_start, window_end, window_days: int,
                 llm_budget: int = 2) -> dict:
    """与 SQLA 轨 run_insights 同流程：聚合 → 规则 → 起草 → RPC 落卡（归档让位原子）。"""
    from ..ops.draft import draft_cards
    from ..ops.rules import _char_names as _orm_names, evaluate_rule

    now = _iso(_now())
    run = client.insert(OPS_RUNS, [{
        "trigger": trigger, "window_start": _iso(window_start),
        "window_end": _iso(window_end), "window_days": window_days,
        "status": "running", "started_at": now}])[0]
    run_id = run["id"]
    try:
        stats = lesson_stats(window_start, window_end)
        lessons = {k: SimpleNamespace(**v) for k, v in
                   lessons_needed(set(stats)).items()}
        specs: list[dict] = []
        for rule in current_rules():  # dict 行包属性视图（evaluate_rule 取 rule.params 等）
            specs.extend(evaluate_rule(SimpleNamespace(**rule), stats, lessons,
                                       window_start, window_end, window_days))
        # 跨课题全局 LLM 预算：按课题内最大差距排序逐课题起草（与 SQLA 轨一致）
        by_lesson: dict[str, list[dict]] = {}
        for sp in specs:
            by_lesson.setdefault(sp["lesson_id"], []).append(sp)
        lesson_groups = sorted(
            by_lesson.items(),
            key=lambda kv: -max(sp["evidence"].get("gap_pp", 0) for sp in kv[1]
                                if sp["insight_type"] == "action") if any(
                                    sp["insight_type"] == "action" for sp in kv[1]) else 0)
        llm_calls = 0
        notes: list[str] = []
        created = 0
        for lid, group in lesson_groups:
            lesson = lessons.get(lid)
            action_specs = [sp for sp in group if sp["insight_type"] == "action"]
            action_specs.sort(key=lambda sp: -sp["evidence"].get("gap_pp", 0))
            if lesson is None:
                for sp in action_specs:
                    sp["llm_card"], sp["llm_used"], sp["_called"] = None, False, False
            else:
                _, calls = draft_cards(lesson, action_specs, _orm_names(lesson),
                                       max_calls=max(0, llm_budget - llm_calls))
                llm_calls += calls
            for sp in group:
                sp.pop("_called", None)  # 内部对账字段不落库
                res = client.rpc("ops_emit_insight", {
                    "p_rule_key": sp["rule_key"], "p_rule_version": sp["rule_version"],
                    "p_lesson_id": sp["lesson_id"], "p_character_id": sp["character_id"],
                    "p_insight_type": sp["insight_type"],
                    "p_window_start": _iso(window_start), "p_window_end": _iso(window_end),
                    "p_window_days": window_days, "p_evidence": sp["evidence"],
                    "p_llm_card": sp.get("llm_card"), "p_llm_used": bool(sp.get("llm_used")),
                    "p_run_id": run_id}) or {}
                if res.get("archived"):
                    notes.append(f"{lid}/{sp['character_id'] or '课题'}: 旧卡已归档，出新卡")
                created += 1
        client.update(OPS_RUNS, filters={"id": f"eq.{run_id}"}, payload={
            "status": "done", "finished_at": _iso(_now()),
            "insights_created": created, "llm_calls": llm_calls,
            "summary": {"lessons_scanned": len(stats), "notes": notes}})
        return {"run_id": run_id, "status": "done", "insights_created": created,
                "llm_calls": llm_calls, "window_days": window_days,
                "lessons_scanned": len(stats), "notes": notes}
    except Exception as e:  # noqa: BLE001  与 SQLA 轨 except 分支对齐：失败留痕
        client.update(OPS_RUNS, filters={"id": f"eq.{run_id}"}, payload={
            "status": "failed", "finished_at": _iso(_now()),
            "summary": {"error": str(e)[:500]}})
        raise


# ---------- insights（读 + 状态转移） ----------

def _topics(lesson_ids: set[str]) -> dict[str, str]:
    return {lid: r.get("topic", "")
            for lid, r in lessons_needed(lesson_ids).items()}


def _insight_out(row: dict, topics: dict[str, str]) -> dict:
    return {
        "id": row["id"], "rule_key": row["rule_key"], "rule_version": row["rule_version"],
        "lesson_id": row["lesson_id"], "lesson_topic": topics.get(row["lesson_id"], ""),
        "character_id": row["character_id"], "insight_type": row["insight_type"],
        "window_start": row["window_start"], "window_end": row["window_end"],
        "window_days": row["window_days"],
        "evidence": row.get("evidence") or {}, "llm_card": row.get("llm_card"),
        "llm_used": bool(row.get("llm_used")),
        "status": row["status"], "rejected_reason": row.get("rejected_reason") or "",
        "created_at": row["created_at"], "updated_at": row["updated_at"],
    }


def get_insight(insight_id: int) -> dict | None:
    rows = client.select(OPS_INSIGHTS, filters={"id": f"eq.{insight_id}"}, limit=1)
    return rows[0] if rows else None


def list_insights(status: str) -> list[dict]:
    rows = client.select(OPS_INSIGHTS, filters={"status": f"eq.{status}"},
                         order="updated_at.desc")
    topics = _topics({r["lesson_id"] for r in rows})
    return [_insight_out(r, topics) for r in rows]


def adopt(insight_id: int) -> int:
    """采纳（RPC 原子）：python 侧先校验给友好 409，RPC 侧兜底并发占位。"""
    row = get_insight(insight_id)
    if row is None:
        raise HTTPException(404, "洞察不存在")
    if row["status"] == "adopted":
        _raise_409("该洞察已被采纳，勿重复操作")
    if row["status"] != "pending":
        _raise_409(f"洞察当前状态 {row['status']}，不可采纳")
    if row["insight_type"] != "action":
        _raise_409("观察卡不含修订指令，不可采纳")
    brief = ((row.get("llm_card") or {}).get("revision_brief") or "").strip()
    if not brief:
        _raise_409("该卡无 AI 修订指令（纯数据卡），不可采纳")
    try:
        action_id = client.rpc("ops_adopt_insight", {
            "p_insight_id": insight_id, "p_revision_brief": brief,
            "p_baseline_rate": float((row.get("evidence") or {}).get("char_rate") or 0.0),
            "p_now": _iso(_now())})
    except client.CloudbasePgError as e:  # 并发占位/状态竞争 → 409
        raise HTTPException(409, str(e)) from e
    return int(action_id)


def reject_insight(insight_id: int, reason: str) -> dict:
    row = get_insight(insight_id)
    if row is None:
        raise HTTPException(404, "洞察不存在")
    if row["status"] not in ("pending", "adopted"):
        _raise_409(f"洞察当前状态 {row['status']}，不可驳回")
    now = _iso(_now())
    rows = client.update(OPS_INSIGHTS,
                         filters={"id": f"eq.{insight_id}",
                                  "status": "in.(pending,adopted)"},
                         payload={"status": "rejected", "rejected_reason": reason,
                                  "rejected_at": now, "updated_at": now})
    if not rows:  # 并发竞争：状态已被改
        _raise_409("洞察当前状态已变化，不可驳回")
    return {"ok": True, "status": "rejected"}


def dismiss_insight(insight_id: int) -> dict:
    """观察卡「知道了」：pending → archived（条件更新防并发）。"""
    row = get_insight(insight_id)
    if row is None:
        raise HTTPException(404, "洞察不存在")
    if row["status"] != "pending":
        _raise_409(f"洞察当前状态 {row['status']}，不可标记已读")
    now = _iso(_now())
    rows = client.update(OPS_INSIGHTS,
                         filters={"id": f"eq.{insight_id}", "status": "eq.pending"},
                         payload={"status": "archived", "archived_at": now,
                                  "updated_at": now})
    if not rows:
        _raise_409("洞察当前状态已变化，不可标记已读")
    return {"ok": True, "status": "archived"}


def delete_insight(insight_id: int) -> dict:
    """删除洞察卡（用户决策 2026-12-06：任何状态的卡均可删——采纳/放弃过的也删）。
    关联的未终态任务（generating/reviewing）先置 abandoned 防孤儿任务卡；
    published/done_*/abandoned 任务保留留档（口径与 SQLA 轨一致）。"""
    row = get_insight(insight_id)
    if row is None:
        raise HTTPException(404, "洞察不存在")
    client.update(OPS_ACTIONS, filters={
        "insight_id": f"eq.{insight_id}",
        "status": "in.(generating,reviewing)"},
        payload={"status": "abandoned", "updated_at": _now()})
    client.delete(OPS_INSIGHTS, filters={"id": f"eq.{insight_id}"})
    return {"ok": True, "deleted": insight_id}


# ---------- 动作链（状态机 + 惰性自愈 + 回执） ----------

def get_action(action_id: int) -> dict | None:
    rows = client.select(OPS_ACTIONS, filters={"id": f"eq.{action_id}"}, limit=1)
    return rows[0] if rows else None


def _action_out(row: dict, lessons: dict[str, dict]) -> dict:
    lesson = lessons.get(row["lesson_id"])
    names = _char_names(lesson)
    return {
        "id": row["id"], "insight_id": row["insight_id"],
        "lesson_id": row["lesson_id"], "lesson_topic": (lesson or {}).get("topic", ""),
        "character_id": row["character_id"],
        "character_name": names.get(row["character_id"], row["character_id"]),
        "product": row["product"], "revision_brief": row["revision_brief"],
        "status": row["status"], "review_round": row["review_round"],
        "published_at": row.get("published_at"), "verify_at": row.get("verify_at"),
        "baseline_rate": row.get("baseline_rate"), "receipt": row.get("receipt"),
        "error": row.get("error") or "",
        "created_at": row["created_at"], "updated_at": row["updated_at"],
    }


def mark_reviewing(action_id: int) -> None:
    """generating → reviewing（条件更新幂等）。"""
    client.update(OPS_ACTIONS,
                  filters={"id": f"eq.{action_id}", "status": "eq.generating"},
                  payload={"status": "reviewing", "error": "", "updated_at": _iso(_now())})


def mark_failed(action_id: int, error: str) -> None:
    client.update(OPS_ACTIONS,
                  filters={"id": f"eq.{action_id}", "status": "eq.generating"},
                  payload={"status": "failed", "error": error[:2000],
                           "updated_at": _iso(_now())})


def selfheal() -> None:
    """惰性自愈：generating 超 15 分钟且无在途草稿 → failed（已落草稿 → reviewing）。"""
    deadline = _iso(_now() - timedelta(minutes=_GENERATING_TIMEOUT_MIN))
    stuck = client.select(OPS_ACTIONS,
                          filters={"status": "eq.generating",
                                   "updated_at": f"lt.{deadline}"})
    for a in stuck:
        from .lessons import get as lesson_get
        lesson = lesson_get(a["lesson_id"])
        status = (lesson.get("script_status") or "") if lesson else ""
        if status == "generating":
            continue  # 管线仍在跑，不动
        if status == "pending_review":
            mark_reviewing(a["id"])  # 草稿已落，只是回调丢失
        else:
            mark_failed(a["id"], "生成超时（后台任务丢失），可重试或去产物页人工生成")


def settle_due() -> int:
    """回执（design D8）：published 到期任务惰性重算，口径与 SQLA 轨一致。"""
    from ..ops.receipt import VALID_DELTA_PP
    due = client.select(OPS_ACTIONS,
                        filters={"status": "eq.published",
                                 "and": "(verify_at.not.is.null,"
                                        f"verify_at.lte.{_iso(_now())})"})
    settled = 0
    for a in due:
        insight = get_insight(a["insight_id"])
        window_days = (insight or {}).get("window_days") or 14
        now = _now()
        stats = lesson_stats(now - timedelta(days=window_days), now)
        st = stats.get(a["lesson_id"])
        cs = st.chars.get(a["character_id"]) if st is not None else None
        current_rate = cs.rate if cs is not None else 0.0
        n = cs.n if cs is not None else 0
        baseline = a.get("baseline_rate") or 0.0
        delta_pp = round(current_rate - baseline, 1)
        verdict = "valid" if delta_pp >= VALID_DELTA_PP else "invalid"
        receipt = {
            "baseline_rate": baseline, "current_rate": current_rate,
            "delta_pp": delta_pp, "n": n, "window_days": window_days,
            "verdict": verdict, "computed_at": _iso(now),
        }
        client.update(OPS_ACTIONS,
                      filters={"id": f"eq.{a['id']}", "status": "eq.published"},
                      payload={"receipt": receipt, "status": f"done_{verdict}",
                               "updated_at": _iso(now)})
        if insight is not None and insight["status"] == "adopted":
            client.update(OPS_INSIGHTS,
                          filters={"id": f"eq.{insight['id']}", "status": "eq.adopted"},
                          payload={"status": "archived", "archived_at": _iso(now),
                                   "updated_at": _iso(now)})
        settled += 1
    return settled


def list_actions() -> list[dict]:
    """已采纳任务列表：惰性超时自愈 + 回执校验（与 SQLA 轨同序）。"""
    selfheal()
    settle_due()
    rows = client.select(OPS_ACTIONS, order="created_at.desc")
    lessons = lessons_needed({r["lesson_id"] for r in rows})
    return [_action_out(r, lessons) for r in rows]


def retry(action_id: int) -> None:
    """failed → generating（条件更新乐观并发）。"""
    rows = client.update(OPS_ACTIONS,
                         filters={"id": f"eq.{action_id}", "status": "eq.failed"},
                         payload={"status": "generating", "error": "",
                                  "updated_at": _iso(_now())})
    if not rows:
        action = get_action(action_id)
        if action is None:
            raise HTTPException(404, "任务不存在")
        _raise_409(f"任务当前状态 {action['status']}，仅失败可重试")


def abandon(action_id: int) -> None:
    """放弃（RPC 原子）：任务置 abandoned；洞察无活跃占位时回 pending。"""
    action = get_action(action_id)
    if action is None:
        raise HTTPException(404, "任务不存在")
    if action["status"] not in ("generating", "failed"):
        _raise_409(f"任务当前状态 {action['status']}，不可放弃")
    try:
        client.rpc("ops_abandon_action", {"p_action_id": action_id,
                                          "p_now": _iso(_now())})
    except client.CloudbasePgError as e:  # RPC 侧状态竞争兜底
        raise HTTPException(409, str(e)) from e


# ---------- 上架/打回钩子（script.py / review.py cloudbase 分支调用） ----------

def on_script_approved(lesson_id: str) -> None:
    """剧本过审 → 最新在途任务置 published（+14 天回看窗口）；无对应任务静默。"""
    rows = client.select(OPS_ACTIONS,
                         filters={"lesson_id": f"eq.{lesson_id}", "product": "eq.script",
                                  "status": "in.(generating,reviewing,failed)"},
                         order="created_at.desc", limit=1)
    if not rows:
        return
    now = _now()
    client.update(OPS_ACTIONS,
                  filters={"id": f"eq.{rows[0]['id']}",
                           "status": "in.(generating,reviewing,failed)"},
                  payload={"status": "published", "published_at": _iso(now),
                           "verify_at": _iso(now + timedelta(days=14)),
                           "error": "", "updated_at": _iso(now)})


def on_script_rejected(lesson_id: str) -> None:
    """剧本打回 → review_round+1（>2 → failed，RPC 原子）；无对应任务静默。"""
    client.rpc("ops_bump_review_round", {"p_lesson_id": lesson_id,
                                         "p_now": _iso(_now())})


# ---------- 管线回调辅助（ops/pipeline_task cloudbase 路径） ----------

def lesson_script_status(lesson_id: str) -> str:
    from .lessons import get as lesson_get
    lesson = lesson_get(lesson_id)
    return (lesson.get("script_status") or "") if lesson else ""


def stage_error(lesson_id: str) -> str:
    """最近一次剧本管线失败工序的 error（口径与 SQLA 轨 _stage_error 一致）。"""
    rows = client.select("generation_tasks", columns="error",
                         filters={"lesson_id": f"eq.{lesson_id}",
                                  "stage": "in.(400,401,402,403,404)",
                                  "status": "eq.failed"},
                         order="finished_at.desc", limit=1)
    return (rows[0].get("error") if rows else "") or "剧本管线失败（未知原因）"


def stage404_status(lesson_id: str) -> str:
    """落库工序状态（pipeline_task 判定 approved 正式版重生成是否成功用）。"""
    rows = client.select("generation_tasks", columns="status",
                         filters={"lesson_id": f"eq.{lesson_id}", "stage": "eq.404"},
                         limit=1)
    return (rows[0].get("status") if rows else "") or ""
