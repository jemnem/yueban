"""统计埋点（任务 2）：session 公开上报（信任边界校验，静默丢弃）+ dashboard 管理端聚合"""
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .deps import require_admin
from .nonces import verify_nonce_once
from ..config import settings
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
    decision_seq: list[dict] = Field(default_factory=list, max_length=100)  # 长度上限 100（spec）
    abandon_node: str = Field(default="", max_length=64)
    ending_id: str = Field(default="", max_length=32)
    share_clicked: bool = False
    share_event: bool = False  # 轻量分享事件（beacon.reportShare）：只更新最近一局，不插新行（防完局率虚高）
    nonce: str = Field(default="", max_length=512)  # play_data 签发的完局凭据（script 完局行 verified 判定依据）
    dwell_total_ms: int = Field(default=0, ge=0, le=10**9)

    class Config:
        extra = "forbid"  # 多余字段直接拒 → 202 丢弃，不给探测信息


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
                and p.dwell_total_ms >= 10_000
            )
        cb.insert_session({
            "id": uid(),
            "lesson_id": p.lesson_id,
            "session_type": p.session_type,
            "channel": p.channel,
            "user_id": p.user_id[:32],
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
                and p.dwell_total_ms >= 10_000
            )
        s.add(PlaySession(
            id=uid(),
            lesson_id=p.lesson_id,
            session_type=p.session_type,
            channel=p.channel,
            user_id=p.user_id[:32],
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
    cb = _cb_stats()
    if cb is not None:
        rows = cb.dashboard_rows(lesson_id, session_type, channel,
                                 cutoff.isoformat() if cutoff else None,
                                 cutoff_end.isoformat() if cutoff_end else None)
        topic_map = cb.lesson_topics({r["lesson_id"] for r in rows})
    else:
        with SessionLocal() as s:
            q = s.query(PlaySession)
            if lesson_id:
                q = q.filter(PlaySession.lesson_id == lesson_id)
            if session_type:
                q = q.filter(PlaySession.session_type == session_type)
            if channel:
                q = q.filter(PlaySession.channel == channel)
            if cutoff:
                q = q.filter(PlaySession.created_at >= cutoff)  # timestamptz 真实时间比较
            if cutoff_end:
                q = q.filter(PlaySession.created_at < cutoff_end)
            rows = [_session_row(r) for r in
                    q.order_by(PlaySession.created_at.desc()).all()]
            topic_map = {l.id: l.topic for l in
                         s.query(Lesson).filter(Lesson.id.in_({r["lesson_id"] for r in rows} or {""}))}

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
    return _aggregate([_session_row(r) for r in rows], topic_map, day_start, n_days)
