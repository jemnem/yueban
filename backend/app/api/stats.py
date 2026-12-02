"""统计埋点（任务 2）：session 公开上报（信任边界校验，静默丢弃）+ dashboard 管理端聚合"""
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import and_, case, func, select, text

from .deps import require_admin
from .nonces import verify_nonce_once
from ..config import settings
from ..constants import STATS_MIN_DWELL_MS
from ..db import SessionLocal
from ..models import Lesson, PlaySession, uid, utcnow

router = APIRouter()

# 上报渠道白名单（与 beacon.ts getChannel 约定一致）
_CHANNELS = ("admin", "web", "micro", "aiworks")


def _cb_stats():
    if settings.db_driver == "cloudbase":
        from ..storage_cb import stats as cb_stats
        return cb_stats
    return None


class SessionPayload(BaseModel):
    lesson_id: str = Field(max_length=32)
    session_type: str = Field(max_length=20)
    channel: str = Field(max_length=20)
    user_id: str = Field(default="", max_length=32)
    character_id: str = Field(default="", max_length=32)  # 剧本杀选角（ops-mvp1 角色完局率维度；旧客户端缺省为空，仅影响角色级统计）
    decision_seq: list[dict] = Field(default_factory=list, max_length=100)  # 长度上限 100（spec）
    abandon_node: str = Field(default="", max_length=64)
    ending_id: str = Field(default="", max_length=32)
    share_clicked: bool = False
    share_event: bool = False  # 轻量分享事件（beacon.reportShare）：只更新最近一局，不插新行（防完局率虚高）
    nonce: str = Field(default="", max_length=512)  # play_data 签发的完局凭据（script 完局行 verified 判定依据）
    dwell_total_ms: int = Field(default=0, ge=0, le=10**9)

    model_config = ConfigDict(extra="forbid")  # 多余字段直接拒 → 202 丢弃，不给探测信息


def _clean_decision(seq: list[dict], session_type: str) -> list[dict]:
    """白名单字段逐项过滤（script 用 act_no，sandbox 用 node_id），类型不符丢弃该项"""
    keys = ("act_no", "choice_idx", "dwell_ms") if session_type == "script" else ("node_id", "opt_idx", "dwell_ms")
    out = []
    for d in seq[:100]:
        item = {}
        for k in keys:
            v = d.get(k)
            if k == "node_id":
                if not isinstance(v, str) or len(v) > 64:
                    break
            elif not isinstance(v, (int, float)) or isinstance(v, bool):
                break
            item[k] = v
        if len(item) == len(keys):
            out.append(item)
    return out


@router.post("/session")
def post_session(p: SessionPayload):
    """公开上报：任何校验失败/lesson 不存在都静默返回 202（防探测，不落库）"""
    if p.session_type not in ("script", "sandbox", "inquiry", "guide") or p.channel not in _CHANNELS:
        return {"ok": True}
    cb = _cb_stats()
    if cb is not None:
        if not cb.lesson_exists(p.lesson_id):
            return {"ok": True}  # 202：lesson 不存在，丢弃
        if p.share_event:
            row = cb.latest_verified_session(p.lesson_id, p.session_type, p.user_id[:32])
            if row:
                cb.mark_shared(row["id"])
            return {"ok": True}
        # 完局可信判定（P0-1，design D4）：同 SQLA 口径（nonce 一次性消费已是 RPC）
        verified = False
        if p.session_type == "script" and not p.abandon_node:
            seq_acts = {str(d.get("act_no")) for d in p.decision_seq or []}
            verified = (
                verify_nonce_once(p.nonce, p.lesson_id, p.user_id[:32])
                and len(seq_acts) >= 3
                and p.dwell_total_ms >= STATS_MIN_DWELL_MS
            )
        cb.insert_session({
            "id": uid(),
            "lesson_id": p.lesson_id,
            "session_type": p.session_type,
            "channel": p.channel,
            "user_id": p.user_id[:32],
            "character_id": p.character_id[:32],
            "decision_seq": ([] if p.session_type in ("inquiry", "guide")
                             else _clean_decision(p.decision_seq, p.session_type)),
            "abandon_node": p.abandon_node[:64],
            "ending_id": p.ending_id[:32],
            "share_clicked": bool(p.share_clicked),
            "dwell_total_ms": p.dwell_total_ms,
            "verified": verified,
            "created_at": utcnow().isoformat(),
        })
        return {"ok": True}
    with SessionLocal() as s:
        if not s.get(Lesson, p.lesson_id):
            return {"ok": True}  # 202：lesson 不存在，丢弃
        if p.share_event:
            # 轻量分享事件：归到该用户同包同类型**已 verified** 的最近一局（防伪造：未过 nonce 校验的行不认分享）
            row = (
                s.query(PlaySession)
                .filter(
                    PlaySession.lesson_id == p.lesson_id,
                    PlaySession.session_type == p.session_type,
                    PlaySession.user_id == p.user_id[:32],
                    PlaySession.abandon_node == "",
                    PlaySession.verified == True,  # noqa: E712
                )
                .order_by(PlaySession.created_at.desc())
                .first()
            )
            if row:
                row.share_clicked = True
                s.commit()
            return {"ok": True}
        # 完局可信判定（P0-1，design D4）：script 完局需 nonce 签名/归属/服务端时长窗/**一次性消费** +
        # 决策覆盖 ≥3 幕（规格下限）+ 总时长下限；否则 verified=False，解锁不认
        verified = False
        if p.session_type == "script" and not p.abandon_node:
            seq_acts = {str(d.get("act_no")) for d in p.decision_seq or []}
            verified = (
                verify_nonce_once(p.nonce, p.lesson_id, p.user_id[:32])
                and len(seq_acts) >= 3
                and p.dwell_total_ms >= STATS_MIN_DWELL_MS
            )
        s.add(PlaySession(
            id=uid(),
            lesson_id=p.lesson_id,
            session_type=p.session_type,
            channel=p.channel,
            user_id=p.user_id[:32],
            character_id=p.character_id[:32],
            decision_seq=[] if p.session_type in ("inquiry", "guide") else _clean_decision(p.decision_seq, p.session_type),  # 探究/导读无决策序列
            abandon_node=p.abandon_node[:64],
            ending_id=p.ending_id[:32],
            share_clicked=bool(p.share_clicked),
            dwell_total_ms=p.dwell_total_ms,
            verified=verified,
            created_at=utcnow(),
        ))
        s.commit()
    return {"ok": True}


def _session_row(r) -> dict:
    """ORM / REST 行统一为 dict 形态（聚合共用）；created_at 统一 datetime。"""
    if isinstance(r, dict):
        ca = r.get("created_at")
        if isinstance(ca, str):
            from datetime import datetime as _dt, timezone as _tz
            try:
                ca = _dt.fromisoformat(ca)
                # 网关返回无偏移时区的时间戳按 UTC 解释（与上报写入口径一致）
                ca = ca.replace(tzinfo=_tz.utc) if ca.tzinfo is None else ca
            except ValueError:
                ca = None
        return {**r, "created_at": ca}
    return {"lesson_id": r.lesson_id, "session_type": r.session_type,
            "channel": r.channel, "user_id": r.user_id,
            "character_id": getattr(r, "character_id", "") or "",
            "abandon_node": r.abandon_node or "", "ending_id": r.ending_id or "",
            "share_clicked": bool(r.share_clicked),
            "dwell_total_ms": r.dwell_total_ms or 0,
            "verified": bool(r.verified), "decision_seq": r.decision_seq or [],
            "created_at": r.created_at}


def _aggregate(rows: list[dict], topic_map: dict[str, str], day_start, n_days: int) -> dict:
    """看板聚合（纯函数，两驱动共用）：主题热度/率值/趋势/弃坑分布。"""
    # 主题热度（第一层）：各主题 × 四折访问数，按合计降序；导读/探究只计访问
    agg: dict[str, dict[str, int]] = {}
    for r in rows:
        a = agg.setdefault(r["lesson_id"], {"script": 0, "guide": 0, "sandbox": 0, "inquiry": 0})
        a[r["session_type"]] += 1
    by_lesson = [
        {
            "lesson_id": lid,
            "topic": topic_map.get(lid, "（已删除）"),
            "script_opening": a["script"],
            "guide_opening": a["guide"],
            "sandbox_opening": a["sandbox"],
            "inquiry_opening": a["inquiry"],
            "opening": a["script"] + a["guide"] + a["sandbox"] + a["inquiry"],
        }
        for lid, a in agg.items() if lid in topic_map  # 孤儿访问（课件已删）不进排行
    ]
    by_lesson.sort(key=lambda x: -x["opening"])

    # 率值口径：排除导读/探究 session（无完局/弃坑概念，混入会稀释率值）
    playable = [r for r in rows if r["session_type"] not in ("inquiry", "guide")]
    opening = len(playable)
    finished_rows = [r for r in playable if not r["abandon_node"]]
    finished = len(finished_rows)
    shared = sum(1 for r in finished_rows if r["share_clicked"])
    avg_dwell_ms = round(sum(r["dwell_total_ms"] for r in playable) / opening) if opening else 0

    # 日粒度趋势
    buckets: dict[str, dict[str, int]] = {}
    for i in range(n_days):
        d = day_start + timedelta(days=i)
        buckets[d.isoformat()] = {"opening": 0, "finished": 0}
    for r in rows:
        ca = r["created_at"]
        key = ca.date().isoformat() if ca else ""
        if key in buckets:
            buckets[key]["opening"] += 1
            if not r["abandon_node"] and r["session_type"] not in ("inquiry", "guide"):
                buckets[key]["finished"] += 1
    daily = [{"date": k, **v} for k, v in buckets.items()]

    # 弃坑分布：decision_seq 出现过的 node/act 即到达；abandon_node 非空即弃坑
    reached: dict[str, int] = {}
    abandoned: dict[str, int] = {}
    for r in rows:
        for d in r["decision_seq"] or []:
            node = str(d.get("act_no", d.get("node_id", "")))
            if node:
                reached[node] = reached.get(node, 0) + 1
        if r["abandon_node"]:
            abandoned[r["abandon_node"]] = abandoned.get(r["abandon_node"], 0) + 1
    abandon_by_node = [
        {
            "node": node,
            "reached": reached.get(node, 0) + abandoned.get(node, 0),  # 弃坑者也到达过该节点
            "abandoned": abandoned.get(node, 0),
            "rate": round(abandoned.get(node, 0) / max(reached.get(node, 0) + abandoned.get(node, 0), 1), 4),
        }
        for node in sorted(set(reached) | set(abandoned))
    ]
    abandon_by_node.sort(key=lambda n: (-n["abandoned"], n["node"]))  # 弃坑人数降序

    return {
        "by_lesson": by_lesson,
        "opening": opening,
        "finished": finished,
        "completion_rate": round(finished / opening, 4) if opening else 0,
        "share_rate": round(shared / finished, 4) if finished else 0,
        "shared_count": shared,
        "avg_dwell_ms": avg_dwell_ms,
        "abandon_by_node": abandon_by_node,
        "daily": daily,
    }


def _dashboard_sqla(s, lesson_id: str, session_type: str, channel: str,
                    cutoff, cutoff_end, topic_map: dict[str, str],
                    day_start, n_days: int) -> dict:
    """看板聚合 SQL 下推（SQLA 轨）：聚合在 PG 内完成，返回行数与
    「课件数×类型 / 天数 / 弃坑节点数」同阶，不再整表拉行。
    口径与内存版 _aggregate（CloudBase 轨共用）逐项一致，由 parity 测试锁定：
    - 完局 = 可玩类型（非 inquiry/guide）且 abandon_node 为空；率值/时长均排除导读与探究
    - 日桶按 UTC 日期（timezone('UTC', created_at)，与 Python ca.date() 同口径）
    - 弃坑到达节点 = decision_seq 展开后 coalesce(act_no, node_id)
    """
    playable = PlaySession.session_type.not_in(("inquiry", "guide"))
    finished_c = and_(playable, PlaySession.abandon_node == "")

    # 1) 主题热度：lesson × type 计数
    agg: dict[str, dict[str, int]] = {}
    for lid, st, n in s.execute(
        select(PlaySession.lesson_id, PlaySession.session_type, func.count())
        .where(*_conds(lesson_id, session_type, channel, cutoff, cutoff_end))
        .group_by(PlaySession.lesson_id, PlaySession.session_type)
    ).all():
        agg.setdefault(lid, {"script": 0, "guide": 0, "sandbox": 0, "inquiry": 0})[st] = n
    by_lesson = [
        {
            "lesson_id": lid,
            "topic": topic_map.get(lid, "（已删除）"),
            "script_opening": a["script"],
            "guide_opening": a["guide"],
            "sandbox_opening": a["sandbox"],
            "inquiry_opening": a["inquiry"],
            "opening": a["script"] + a["guide"] + a["sandbox"] + a["inquiry"],
        }
        for lid, a in agg.items() if lid in topic_map  # 孤儿访问（课件已删）不进排行
    ]
    by_lesson.sort(key=lambda x: -x["opening"])

    # 2) 率值：单行 FILTER 聚合（AVG 忽略 NULL → case 把可玩外行置 NULL）
    opening, finished, shared, avg_dwell = s.execute(
        select(
            func.count().filter(playable),
            func.count().filter(finished_c),
            func.count().filter(and_(finished_c, PlaySession.share_clicked.is_(True))),
            func.coalesce(func.avg(case((playable, PlaySession.dwell_total_ms), else_=None)), 0.0),
        ).where(*_conds(lesson_id, session_type, channel, cutoff, cutoff_end))
    ).one()
    opening, finished, shared = int(opening), int(finished), int(shared)
    avg_dwell_ms = round(avg_dwell) if opening else 0

    # 3) 日趋势（UTC 日期对齐 Python .date()；空桶补零与内存版一致）
    day_key = func.to_char(func.timezone("UTC", PlaySession.created_at), "YYYY-MM-DD")
    buckets: dict[str, dict[str, int]] = {
        (day_start + timedelta(days=i)).isoformat(): {"opening": 0, "finished": 0}
        for i in range(n_days)
    }
    for d, op, fin in s.execute(
        select(day_key, func.count(), func.count().filter(finished_c))
        .where(*_conds(lesson_id, session_type, channel, cutoff, cutoff_end))
        .group_by(day_key)
    ).all():
        if d in buckets:
            buckets[d] = {"opening": int(op), "finished": int(fin)}
    daily = [{"date": k, **v} for k, v in buckets.items()]

    # 4) 弃坑分布：jsonb_array_elements 展开到达节点；abandon_node 分组弃坑数
    #    （表值函数展开 ORM 难表达，走 text SQL；过滤条件用绑定参数防注入）
    tw, params = [], {}
    if lesson_id:
        tw.append("p.lesson_id = :lid")
        params["lid"] = lesson_id
    if session_type:
        tw.append("p.session_type = :st")
        params["st"] = session_type
    if channel:
        tw.append("p.channel = :ch")
        params["ch"] = channel
    if cutoff:
        tw.append("p.created_at >= :c0")
        params["c0"] = cutoff
    if cutoff_end:
        tw.append("p.created_at < :c1")
        params["c1"] = cutoff_end
    where_sql = " WHERE " + (" AND ".join(tw) if tw else "TRUE")
    reached: dict[str, int] = {}
    abandoned: dict[str, int] = {}
    for node, rch, ab in s.execute(text(
        f"""WITH reached AS (
                SELECT COALESCE(e.d->>'act_no', e.d->>'node_id', '') AS node, COUNT(*) AS n
                FROM play_sessions p
                CROSS JOIN LATERAL jsonb_array_elements(p.decision_seq) AS e(d)
                {where_sql} AND COALESCE(e.d->>'act_no', e.d->>'node_id', '') <> ''
                GROUP BY 1
            ), abandoned AS (
                SELECT p.abandon_node AS node, COUNT(*) AS n
                FROM play_sessions p
                {where_sql} AND p.abandon_node <> ''
                GROUP BY 1
            )
            SELECT COALESCE(r.node, a.node),
                   COALESCE(r.n, 0),
                   COALESCE(a.n, 0)
            FROM reached r FULL JOIN abandoned a ON r.node = a.node"""
    ), params):
        reached[node], abandoned[node] = rch, ab
    abandon_by_node = [
        {
            "node": node,
            "reached": reached.get(node, 0) + abandoned.get(node, 0),  # 弃坑者也到达过该节点
            "abandoned": abandoned.get(node, 0),
            "rate": round(abandoned.get(node, 0) / max(reached.get(node, 0) + abandoned.get(node, 0), 1), 4),
        }
        for node in sorted(set(reached) | set(abandoned))
    ]
    abandon_by_node.sort(key=lambda n: (-n["abandoned"], n["node"]))  # 弃坑人数降序

    return {
        "by_lesson": by_lesson,
        "opening": opening,
        "finished": finished,
        "completion_rate": round(finished / opening, 4) if opening else 0,
        "share_rate": round(shared / finished, 4) if finished else 0,
        "shared_count": shared,
        "avg_dwell_ms": avg_dwell_ms,
        "abandon_by_node": abandon_by_node,
        "daily": daily,
    }


def _conds(lesson_id: str, session_type: str, channel: str, cutoff, cutoff_end) -> list:
    """dashboard 各聚合查询共用的过滤条件（SQLA 表达式）。"""
    out = []
    if lesson_id:
        out.append(PlaySession.lesson_id == lesson_id)
    if session_type:
        out.append(PlaySession.session_type == session_type)
    if channel:
        out.append(PlaySession.channel == channel)
    if cutoff:
        out.append(PlaySession.created_at >= cutoff)  # timestamptz 真实时间比较
    if cutoff_end:
        out.append(PlaySession.created_at < cutoff_end)
    return out


@router.get("/dashboard")
def dashboard(
    _: None = Depends(require_admin),
    lesson_id: str = Query(default=""),
    session_type: str = Query(default=""),
    channel: str = Query(default=""),
    days: int = Query(default=30, ge=0, le=3650),  # 0 = 全部历史；start/end 给出时优先
    start: str = Query(default="", max_length=32),  # 自定义起（ISO，含时刻）
    end: str = Query(default="", max_length=32),    # 自定义止（ISO，开区间）
):
    """管理端看板聚合：完局率/分享率/平均时长/弃坑节点分布/近 14 天趋势"""
    if start or end:
        # 自定义区间：前端传 ISO 时间戳（已按本地时区换算为 UTC），psycopg 解析为 aware datetime
        from datetime import datetime as _dt, timezone as _tz
        try:
            cutoff = _dt.fromisoformat(start) if start else None
            cutoff_end = _dt.fromisoformat(end) if end else None
        except ValueError:
            raise HTTPException(422, "start/end 需为 ISO 时间戳")  # 旧实现直接 500
        # 无时区的 naive 串按 UTC 解释（psycopg3 naive 参数会被会话时区解释，容器非 UTC 即漂移）
        cutoff = cutoff.replace(tzinfo=_tz.utc) if cutoff and cutoff.tzinfo is None else cutoff
        cutoff_end = cutoff_end.replace(tzinfo=_tz.utc) if cutoff_end and cutoff_end.tzinfo is None else cutoff_end
    else:
        cutoff = None if days == 0 else utcnow() - timedelta(days=days)
        cutoff_end = None
    # 日粒度趋势窗口：自定义区间（≤31 天）按区间出桶，否则近 14 天（开局数含探究访问）
    day_start = (utcnow() - timedelta(days=13)).date()
    n_days = 14
    if start and end:
        try:
            s_day, e_day = date.fromisoformat(start[:10]), date.fromisoformat(end[:10])
            if 0 <= (e_day - s_day).days <= 31:
                day_start, n_days = s_day, (e_day - s_day).days + 1
        except ValueError:
            pass  # 非法日期串忽略，回落近 14 天
    cb = _cb_stats()
    if cb is not None:
        # CloudBase 轨无聚合端点：拉原始行走内存版 _aggregate。
        # _session_row 必须经：REST 行 created_at 是 ISO 字符串，_aggregate 调 .date() 会崩。
        rows = [_session_row(r) for r in
                cb.dashboard_rows(lesson_id, session_type, channel,
                                  cutoff.isoformat() if cutoff else None,
                                  cutoff_end.isoformat() if cutoff_end else None)]
        topic_map = cb.lesson_topics({r["lesson_id"] for r in rows})
        return _aggregate(rows, topic_map, day_start, n_days)
    with SessionLocal() as s:
        topic_map = {ls.id: ls.topic for ls in s.query(Lesson).filter(
            Lesson.id.in_(select(PlaySession.lesson_id)
                          .where(*_conds(lesson_id, session_type, channel, cutoff, cutoff_end))
                          .distinct()))}
        return _dashboard_sqla(s, lesson_id, session_type, channel, cutoff, cutoff_end,
                               topic_map, day_start, n_days)
