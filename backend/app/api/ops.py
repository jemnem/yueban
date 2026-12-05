"""运营中心 API（ops-mvp1，design D4/D5/D6/D7）：运行洞察 → 归档让位 → AI 起草 → 洞察管理 → 采纳动作。

双轨分发（spec: add-ops-cloudbase-track）：db_driver=sqlalchemy 走 SessionLocal 直连；
cloudbase 走 storage_cb.ops REST 网关（聚合拉行复用纯 Python，跨语句原子写下沉 RPC）。
全部 require_admin（main.py 挂路由时统一注入）。
自动运行限频以 Asia/Shanghai 自然日判断（与产品语义一致）。
"""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from ..config import settings
from ..db import SessionLocal
from ..models import Lesson, OpsAction, OpsInsight, OpsRun, PlaySession, utcnow
from ..ops import actions as ops_actions
from ..ops.draft import draft_cards
from ..ops.metrics import lesson_stats
from ..ops.rules import _char_names, current_rules, evaluate_rule

router = APIRouter()

_TZ_SH = ZoneInfo("Asia/Shanghai")
_ALLOWED_WINDOW_DAYS = (7, 14, 30)
_MAX_WINDOW_DAYS = 60  # 自定义窗口上限，防全表聚合
_LLM_BUDGET = 2        # 单轮洞察 LLM 调用上限（design D6）


def _cb_ops():
    """cloudbase 轨存储层（延迟导入：SQLA 轨零开销）；None = 直连轨。"""
    if settings.db_driver == "cloudbase":
        from ..storage_cb import ops as cb_ops
        return cb_ops
    return None


def _sh_today(now: datetime | None = None) -> str:
    return (now or utcnow()).astimezone(_TZ_SH).date().isoformat()


def _auto_ran_today(s) -> bool:
    today = _sh_today()
    row = s.execute(
        select(OpsRun.started_at).where(OpsRun.trigger == "auto")
        .order_by(OpsRun.started_at.desc()).limit(1)).first()
    return row is not None and _sh_today(row[0]) == today


class RunBody(BaseModel):
    trigger: str = Field(default="manual")
    window_days: int | None = Field(default=None, ge=1, le=365)
    window_start: str = Field(default="", max_length=32)
    window_end: str = Field(default="", max_length=32)

    model_config = ConfigDict(extra="forbid")


def _parse_window(body: RunBody) -> tuple[datetime, datetime, int]:
    """窗口解析：window_days ∈ {7,14,30} 或自定义 window_start/window_end（ISO，开区间终点）"""
    if body.window_start or body.window_end:
        try:
            ws = datetime.fromisoformat(body.window_start)
            we = datetime.fromisoformat(body.window_end)
        except ValueError:
            raise HTTPException(422, "window_start/window_end 需为 ISO 时间戳")
        ws = ws.replace(tzinfo=timezone.utc) if ws.tzinfo is None else ws
        we = we.replace(tzinfo=timezone.utc) if we.tzinfo is None else we
        if we <= ws:
            raise HTTPException(422, "window_end 必须晚于 window_start")
        days = (we - ws).days or 1
        if days > _MAX_WINDOW_DAYS:
            raise HTTPException(422, f"窗口最长 {_MAX_WINDOW_DAYS} 天")
        return ws, we, days
    days = body.window_days or 14
    if days not in _ALLOWED_WINDOW_DAYS:
        raise HTTPException(422, "window_days 仅支持 7/14/30，或改用自定义窗口")
    we = utcnow()
    return we - timedelta(days=days), we, days


def _insight_out(s, row: OpsInsight) -> dict:
    lesson = s.get(Lesson, row.lesson_id)
    topic = lesson.topic if lesson else ""
    return {
        "id": row.id, "rule_key": row.rule_key, "rule_version": row.rule_version,
        "lesson_id": row.lesson_id, "lesson_topic": topic,
        "character_id": row.character_id, "insight_type": row.insight_type,
        "window_start": row.window_start.isoformat(), "window_end": row.window_end.isoformat(),
        "window_days": row.window_days,
        "evidence": row.evidence, "llm_card": row.llm_card, "llm_used": row.llm_used,
        "status": row.status, "rejected_reason": row.rejected_reason,
        "created_at": row.created_at.isoformat(), "updated_at": row.updated_at.isoformat(),
    }


def run_insights(s, trigger: str, window_start: datetime, window_end: datetime,
                 window_days: int) -> dict:
    """运行主流程（design D4/D5）：聚合 → 规则 → 归档让位 → 观察卡 → AI 起草 → 落 ops_insights。"""
    run = OpsRun(trigger=trigger, window_start=window_start, window_end=window_end,
                 window_days=window_days, status="running", started_at=utcnow())
    s.add(run)
    s.commit()
    try:
        stats = lesson_stats(s, window_start, window_end)
        lessons = {les.id: les for les in s.query(Lesson).filter(
            Lesson.id.in_(set(stats) or {"__none__"}))}
        specs: list[dict] = []
        for rule in current_rules(s):
            specs.extend(evaluate_rule(rule, stats, lessons,
                                       window_start, window_end, window_days))
        # 跨课题全局 LLM 预算：按课题内最大差距排序逐课题起草，超出预算只出数据卡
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
                _, calls = draft_cards(lesson, action_specs, _char_names(lesson),
                                       max_calls=max(0, _LLM_BUDGET - llm_calls))
                llm_calls += calls
            for sp in group:
                sp.pop("_called", None)  # 内部对账字段不落库
                # 无自动去重（用户决策 2026-12-02）：命中已有活跃卡 → 旧卡归档让位，
                # 每次运行必出最新证据 + AI 卡；重复卡由用户手动删除
                active = (s.query(OpsInsight)
                          .filter(OpsInsight.rule_key == sp["rule_key"],
                                  OpsInsight.lesson_id == lid,
                                  OpsInsight.character_id == sp["character_id"],
                                  OpsInsight.status.in_(("pending", "adopted")))
                          .first())
                if active is not None:
                    active.status = "archived"
                    active.archived_at = utcnow()
                    active.updated_at = utcnow()
                    notes.append(f"{lid}/{sp['character_id'] or '课题'}: 旧卡已归档，出新卡")
                    # 部分唯一索引 ux_ops_insights_active 只放行一张活跃卡：
                    # 先 flush 归档 UPDATE 再插新卡，否则 INSERT 先行会撞唯一索引
                    s.flush()
                s.add(OpsInsight(
                    rule_key=sp["rule_key"], rule_version=sp["rule_version"],
                    lesson_id=lid, character_id=sp["character_id"],
                    insight_type=sp["insight_type"],
                    window_start=window_start, window_end=window_end,
                    window_days=window_days,
                    evidence=sp["evidence"], llm_card=sp.get("llm_card"),
                    llm_used=bool(sp.get("llm_used")),
                    status="pending", run_id=run.id, created_at=utcnow(), updated_at=utcnow()))
                created += 1
        s.commit()
        run.status = "done"
        run.finished_at = utcnow()
        run.insights_created = created
        run.llm_calls = llm_calls
        run.summary = {"lessons_scanned": len(stats), "notes": notes}
        s.commit()
        return {"run_id": run.id, "status": "done", "insights_created": created,
                "llm_calls": llm_calls, "window_days": window_days,
                "lessons_scanned": len(stats), "notes": notes}
    except Exception as e:
        run.status = "failed"
        run.finished_at = utcnow()
        run.summary = {"error": str(e)[:500]}
        s.commit()
        raise


@router.get("/overview")
def overview():
    cb = _cb_ops()
    if cb is not None:
        return cb.overview()
    with SessionLocal() as s:
        last = (s.query(OpsRun).order_by(OpsRun.started_at.desc()).first())
        counts = dict(s.execute(
            select(OpsInsight.status, func.count())
            .group_by(OpsInsight.status)).all())
        active_actions = s.query(OpsAction).filter(
            OpsAction.status.in_(("generating", "reviewing", "published"))).count()
        return {
            "last_run": None if last is None else {
                "id": last.id, "trigger": last.trigger, "status": last.status,
                "window_days": last.window_days,
                "started_at": last.started_at.isoformat(),
                "finished_at": last.finished_at.isoformat() if last.finished_at else None,
                "insights_created": last.insights_created, "llm_calls": last.llm_calls,
            },
            "auto_due": not _auto_ran_today(s),
            "counts": {k: int(counts.get(k, 0)) for k in
                       ("pending", "adopted", "rejected", "archived")},
            "active_actions": active_actions,
        }


@router.post("/run")
def run(body: RunBody):
    if body.trigger not in ("auto", "manual"):
        raise HTTPException(422, "trigger 仅支持 auto/manual")
    ws, we, days = _parse_window(body)
    if _cb_ops() is not None:  # 云轨与 trigger 解耦：manual 也必须走云轨，否则云端
        from ..storage_cb import ops as cb_ops  # SessionLocal 无 PG 可连（2026-12-05 运行洞察 500 根因）
        if body.trigger == "auto" and cb_ops.auto_ran_today():
            raise HTTPException(409, "当日已执行过自动运行（Asia/Shanghai 自然日限 1 次）")
        return cb_ops.run_insights(body.trigger, ws, we, days, llm_budget=_LLM_BUDGET)
    with SessionLocal() as s:
        if body.trigger == "auto" and _auto_ran_today(s):
            raise HTTPException(409, "当日已执行过自动运行（Asia/Shanghai 自然日限 1 次）")
        return run_insights(s, body.trigger, ws, we, days)


@router.get("/board")
def board(days: int = 7, window_start: str = "", window_end: str = ""):
    """数据看板（原型 pane-board）：只呈现原始数据，不做任何判断——判断由 AI 洞察给结论。

    剧本杀开局/完局/完局率与 AI 洞察同口径（首次尝试、admin/匿名排除、样本门槛灰显）；
    导读/沙盘/探究列与既有数据看板 dashboard 完全同口径（全量计数，不排除 admin/匿名）——
    两处同名数字必须一致，口径差异只存在于剧本杀列（卡面已标注「首次尝试口径」）。
    """
    if window_start or window_end:  # 自定义窗口
        ws, we, ndays = _parse_window(RunBody(window_start=window_start, window_end=window_end))
    else:
        if days not in (1, 7, 30):
            raise HTTPException(422, "days 仅支持 1/7/30，或改用自定义窗口")
        we = utcnow()
        ws = we - timedelta(days=days)
        ndays = days
    if _cb_ops() is not None:  # 聚合拉行复用纯 Python，口径与 SQLA 轨一致
        from ..storage_cb import ops as cb_ops
        return cb_ops.board(ws, we, ndays)
    with SessionLocal() as s:
        stats = lesson_stats(s, ws, we)
        counts: dict[str, dict[str, int]] = {}
        rs = s.execute(
            select(PlaySession.lesson_id, PlaySession.session_type, func.count())
            .where(PlaySession.created_at >= ws, PlaySession.created_at < we,
                   PlaySession.session_type.in_(("guide", "sandbox", "inquiry")))
            .group_by(PlaySession.lesson_id, PlaySession.session_type)).all()
        for lid, st, n in rs:
            counts.setdefault(lid, {})[st] = int(n)
        min_sample = 10
        rules = current_rules(s)
        rule = rules[0] if rules else None  # 当前仅一条 current 规则；多条时按种子顺序取首条
        if rule is not None:
            min_sample = int(rule.min_sample)
        lessons = {les.id: les for les in s.query(Lesson).filter(
            Lesson.id.in_(set(stats) | set(counts)))}
        out = []
        for lid in sorted(set(stats) | set(counts)):
            lesson = lessons.get(lid)
            if lesson is None:
                continue
            st = stats.get(lid)
            if st is None and not (lesson.is_published and lesson.script_status == "approved"):
                continue  # 无剧本数据且未上架的课题不上看板
            c = counts.get(lid, {})
            chars = []
            if st is not None:
                names = _char_names(lesson)
                for cs in sorted(st.chars.values(), key=lambda x: -x.n):
                    chars.append({
                        "id": cs.character_id, "name": names.get(cs.character_id, cs.character_id),
                        "n": cs.n, "finished": cs.finished, "rate": cs.rate,
                        "low_sample": cs.n < min_sample,  # 样本不足 10 局灰显（原型 * 标注）
                    })
            out.append({
                "lesson_id": lid, "topic": lesson.topic,
                "script_opens": st.n if st else 0,
                "script_finished": st.finished if st else 0,
                "script_rate": st.rate if st else 0.0,
                "chars": chars,
                "guide_opens": c.get("guide", 0),
                "sandbox_opens": c.get("sandbox", 0),
                "inquiry_opens": c.get("inquiry", 0),
            })
        out.sort(key=lambda r: (-r["script_opens"], r["topic"]))
        return {"window": {"start": ws.isoformat(), "end": we.isoformat(), "days": ndays},
                "min_sample": min_sample, "lessons": out}


@router.get("/insights")
def list_insights(status: str = "pending"):
    if status not in ("pending", "adopted", "rejected", "archived"):
        raise HTTPException(422, "status 仅支持 pending/adopted/rejected/archived")
    if _cb_ops() is not None:
        from ..storage_cb import ops as cb_ops
        return cb_ops.list_insights(status)
    with SessionLocal() as s:
        rows = (s.query(OpsInsight).filter(OpsInsight.status == status)
                .order_by(OpsInsight.updated_at.desc()).all())
        return [_insight_out(s, r) for r in rows]


class RejectBody(BaseModel):
    reason: str = Field(min_length=1, max_length=500)

    model_config = ConfigDict(extra="forbid")


def _get_insight(s, insight_id: int) -> OpsInsight:
    row = s.get(OpsInsight, insight_id)
    if row is None:
        raise HTTPException(404, "洞察不存在")
    return row


@router.post("/insights/{insight_id}/adopt")
def adopt(insight_id: int, background: BackgroundTasks):
    """采纳（design D7）：本地秒回——落 generating 任务并置 adopted，重生成后台跑"""
    cb = _cb_ops()
    if cb is not None:  # RPC 原子：校验 + 落任务 + 置 adopted
        action_id = cb.adopt(insight_id)
    else:
        with SessionLocal() as s:
            row = _get_insight(s, insight_id)
            if row.status == "adopted":
                raise HTTPException(409, "该洞察已被采纳，勿重复操作")
            if row.status != "pending":
                raise HTTPException(409, f"洞察当前状态 {row.status}，不可采纳")
            if row.insight_type != "action":
                raise HTTPException(409, "观察卡不含修订指令，不可采纳")
            if not ((row.llm_card or {}).get("revision_brief") or "").strip():
                raise HTTPException(409, "该卡无 AI 修订指令（纯数据卡），不可采纳")
            action = ops_actions.start_action(s, row)
            action_id = action.id
    from ..ops.pipeline_task import run_action_pipeline  # 延迟导入避免循环依赖
    background.add_task(run_action_pipeline, action_id)
    return {"ok": True, "action_id": action_id, "status": "generating"}


@router.post("/insights/{insight_id}/reject")
def reject(insight_id: int, body: RejectBody):
    if _cb_ops() is not None:
        from ..storage_cb import ops as cb_ops
        return cb_ops.reject_insight(insight_id, body.reason.strip())
    with SessionLocal() as s:
        row = _get_insight(s, insight_id)
        if row.status not in ("pending", "adopted"):
            raise HTTPException(409, f"洞察当前状态 {row.status}，不可驳回")
        row.status = "rejected"
        row.rejected_reason = body.reason.strip()
        row.rejected_at = utcnow()
        row.updated_at = utcnow()
        s.commit()
        return {"ok": True, "status": "rejected"}


@router.post("/insights/{insight_id}/dismiss")
def dismiss(insight_id: int):
    """观察卡「知道了」：归档为已读持久态（design Open Question 采用 archived）"""
    if _cb_ops() is not None:
        from ..storage_cb import ops as cb_ops
        return cb_ops.dismiss_insight(insight_id)
    with SessionLocal() as s:
        row = _get_insight(s, insight_id)
        if row.status != "pending":
            raise HTTPException(409, f"洞察当前状态 {row.status}，不可标记已读")
        row.status = "archived"
        row.archived_at = utcnow()
        row.updated_at = utcnow()
        s.commit()
        return {"ok": True, "status": "archived"}


@router.delete("/insights/{insight_id}")
def delete_insight(insight_id: int):
    """删除洞察卡（用户决策 2026-12-02：去重由用户决定，重复卡手动删）。
    adopted 卡挂有动作链（一对一），删除会孤儿化任务 → 409；pending/rejected/archived 可删。"""
    if _cb_ops() is not None:
        from ..storage_cb import ops as cb_ops
        return cb_ops.delete_insight(insight_id)
    with SessionLocal() as s:
        row = _get_insight(s, insight_id)
        if row.status == "adopted":
            raise HTTPException(409, "已采纳洞察挂有任务卡，请先在「已采纳」中放弃任务")
        linked = (s.query(OpsAction)
                  .filter(OpsAction.insight_id == insight_id,
                          OpsAction.status != "abandoned")  # 已放弃的任务不阻止删除
                  .first())
        if linked is not None:
            raise HTTPException(409, "该洞察关联了采纳任务，不可删除")
        s.delete(row)
        s.commit()
        return {"ok": True, "deleted": insight_id}


# ---------- 已采纳任务（design D7 状态机跟踪） ----------

_GENERATING_TIMEOUT_MIN = 15  # 超时自愈阈值（进程重启后台任务丢失）


def _selfheal(s) -> None:
    """惰性自愈：generating 超 15 分钟且无在途草稿 → failed（已落草稿则直接进审核中）"""
    deadline = utcnow() - timedelta(minutes=_GENERATING_TIMEOUT_MIN)
    stuck = (s.query(OpsAction)
             .filter(OpsAction.status == "generating", OpsAction.updated_at < deadline)
             .all())
    for a in stuck:
        lesson = s.get(Lesson, a.lesson_id)
        status = (lesson.script_status or "") if lesson is not None else ""
        if status == "generating":
            continue  # 管线仍在跑，不动
        if status == "pending_review":
            ops_actions.mark_reviewing(s, a)  # 草稿已落，只是回调丢失
        else:
            ops_actions.mark_failed(s, a, "生成超时（后台任务丢失），可重试或去产物页人工生成")


def _action_out(s, r: OpsAction) -> dict:
    lesson = s.get(Lesson, r.lesson_id)
    names = _char_names(lesson) if lesson else {}
    return {
        "id": r.id, "insight_id": r.insight_id,
        "lesson_id": r.lesson_id, "lesson_topic": lesson.topic if lesson else "",
        "character_id": r.character_id,
        "character_name": names.get(r.character_id, r.character_id), "product": r.product,
        "revision_brief": r.revision_brief, "status": r.status,
        "review_round": r.review_round,
        "published_at": r.published_at.isoformat() if r.published_at else None,
        "verify_at": r.verify_at.isoformat() if r.verify_at else None,
        "baseline_rate": r.baseline_rate, "receipt": r.receipt, "error": r.error,
        "created_at": r.created_at.isoformat(), "updated_at": r.updated_at.isoformat(),
    }


@router.get("/actions")
def list_actions():
    """已采纳任务列表：惰性超时自愈 + 回执校验（design D7/D8）"""
    if _cb_ops() is not None:
        from ..storage_cb import ops as cb_ops
        return cb_ops.list_actions()
    with SessionLocal() as s:
        _selfheal(s)
        from ..ops.receipt import settle_due_actions
        settle_due_actions(s)
        rows = (s.query(OpsAction).order_by(OpsAction.created_at.desc()).all())
        return [_action_out(s, r) for r in rows]


@router.post("/actions/{action_id}/retry")
def retry_action(action_id: int, background: BackgroundTasks):
    if _cb_ops() is not None:  # 条件更新乐观并发：仅 failed 可转 generating
        from ..storage_cb import ops as cb_ops
        cb_ops.retry(action_id)
    else:
        with SessionLocal() as s:
            action = s.get(OpsAction, action_id)
            if action is None:
                raise HTTPException(404, "任务不存在")
            if action.status != "failed":
                raise HTTPException(409, f"任务当前状态 {action.status}，仅失败可重试")
            action.status = "generating"
            action.error = ""
            action.updated_at = utcnow()
            s.commit()
    from ..ops.pipeline_task import run_action_pipeline
    background.add_task(run_action_pipeline, action_id)
    return {"ok": True, "status": "generating"}


@router.post("/actions/{action_id}/abandon")
def abandon_action(action_id: int):
    """放弃：任务置 abandoned，洞察回到 pending（可再次采纳）"""
    if _cb_ops() is not None:  # RPC 原子：放弃 + 洞察回 pending（无占位时）
        from ..storage_cb import ops as cb_ops
        cb_ops.abandon(action_id)
        return {"ok": True, "status": "abandoned"}
    with SessionLocal() as s:
        action = s.get(OpsAction, action_id)
        if action is None:
            raise HTTPException(404, "任务不存在")
        if action.status not in ("generating", "failed"):
            raise HTTPException(409, f"任务当前状态 {action.status}，不可放弃")
        ops_actions.abandon(s, action)
        return {"ok": True, "status": "abandoned"}
