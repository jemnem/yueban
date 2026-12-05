"""「我的」页聚合端点（spec: add-account-profile-progress，design D4/D5；
进度口径改版见 portal-progress-stats）：
- GET /api/me/summary：完局印记 + 继续游玩（匿名可达，user_key 走 resolve_user_key；
  登录态自动落派生键档案，匿名保持本机口径）
- GET/PUT /api/me/profile：昵称资料（portal_user_key 派生键，fail closed）
- record_last_lesson：进入课件数据接口（play_data / inquiry）成功返回时由 play.py 调用，
  服务端自记「上次玩的课件」——客户端零触发、不依赖浏览器内存。

口径（spec: portal-progress-stats）：
- 课件=历史主题，产物 ∈ {script 剧本杀, content 案卷导读, sandbox 沙盘演练, inquiry 深度探究}
- 课件完局 = 该课件全部已上架产物读完；单产物判定：
  script=verified 完局 / sandbox=走完全部关口（abandon_node 空）/ guide·inquiry=进入且内容加载成功
- 进行中 = 玩过的课件 − 已完局课件
- recent 读 user_profiles.last_lesson_*（进入课件即覆盖写，只记最近一次）
"""
import logging
import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, field_validator
from sqlalchemy import func, or_, select

from ..config import settings
from ..db import SessionLocal
from ..models import InquiryCard, Lesson, PlaySession, UserProfile, utcnow
from ..pipeline.product_gate import is_approved
from .deps import portal_user_key, resolve_user_key

logger = logging.getLogger("me.profile")

router = APIRouter(prefix="/api/me", tags=["me"])

_PRODUCTS = ("script", "content", "sandbox", "inquiry")


def record_last_lesson(user_key: str, lesson_id: str) -> None:
    """进入课件数据接口成功返回即覆盖写「上次玩的课件」（design D1）。
    仅登录用户（派生键 cb:*）落档案——匿名进度不进服务端统计；写失败静默不反噬公开数据接口。"""
    if not user_key or not user_key.startswith("cb:"):
        return
    now = utcnow()
    try:
        if settings.db_driver == "cloudbase":
            from ..storage_cb import profile as cb_profile
            cb_profile.record_last_lesson(user_key, lesson_id, now)
            return
        from sqlalchemy.dialects.postgresql import insert as pg_insert
        with SessionLocal() as s:
            s.execute(pg_insert(UserProfile)
                      .values(user_key=user_key, last_lesson_id=lesson_id,
                              last_played_at=now, updated_at=now)
                      .on_conflict_do_update(index_elements=["user_key"],
                                             set_={"last_lesson_id": lesson_id,
                                                   "last_played_at": now, "updated_at": now}))
            s.commit()
    except Exception:  # noqa: BLE001 统计增强，不阻断数据下发
        logger.exception("record_last_lesson 失败 user=%s lesson=%s", user_key[:12], lesson_id)


def _act_no(decision_seq: list | None) -> int:
    """最近一局抵达的幕号：decision_seq 末项 act_no（script）；无决策返回 0。"""
    if decision_seq:
        for item in reversed(decision_seq):
            no = item.get("act_no") if isinstance(item, dict) else None
            if isinstance(no, int):
                return no
    return 0


def _lesson_products(flags: dict[str, bool], has_json: dict[str, bool], ai_n: int) -> set[str]:
    """课件已上架产物集合（与 play_data folds_available 同口径）：
    approved 且内容存在；深度探究还需 ≥1 篇审核通过的 AI 观点。"""
    return {p for p in _PRODUCTS
            if flags.get(p) and has_json.get(p) and (p != "inquiry" or ai_n > 0)}


def _covered_products(touched: set[str], script_done: bool, sandbox_done: bool) -> set[str]:
    """该用户已读完的产物集合（spec 口径）：script=verified 完局 / sandbox=关口走完 /
    guide·inquiry=进入且内容加载成功（导读会话 session_type=guide 对应 content 产物）。"""
    c = {("content" if p == "guide" else p) for p in touched if p in ("guide", "inquiry")}
    if script_done:
        c.add("script")
    if sandbox_done:
        c.add("sandbox")
    return c


def _tally(touched: dict[str, set[str]], script_done: set[str], sandbox_done: set[str],
           lesson_set: dict[str, set[str]]) -> tuple[int, int]:
    """完局/玩过计数：玩过=有任意会话行；完局=已上架产物全覆盖。"""
    finished = started = 0
    for lid, prods in lesson_set.items():
        if lid not in touched:
            continue
        started += 1
        covered = _covered_products(touched[lid], lid in script_done, lid in sandbox_done)
        if prods <= covered:
            finished += 1
    return finished, started - finished


def _summary_sqla(user_key: str) -> dict:
    with SessionLocal() as s:
        # 分母口径与卷宗架目录一致：上架且 ≥1 产物 approved（无产物的上架行不进目录也不进分母）
        _approved_ors = [getattr(Lesson, f) == "approved"
                         for f in ("status", "sandbox_status", "script_status", "inquiry_status")]
        lessons = s.scalars(select(Lesson).where(Lesson.is_published == True,  # noqa: E712
                                                 or_(*_approved_ors))).all()
        lids = [l.id for l in lessons]
        flags_of = lambda l: {p: is_approved(l, p) for p in _PRODUCTS}  # noqa: E731
        json_of = lambda l: {"script": bool(l.script_json), "content": bool(l.content_json),  # noqa: E731
                             "sandbox": bool(l.sandbox_json), "inquiry": True}
        ai_counts: dict[str, int] = {}
        if lids:
            ai_counts = {lid: n for lid, n in s.execute(
                select(InquiryCard.lesson_id, func.count())
                .where(InquiryCard.origin == "ai", InquiryCard.status == "approved",
                       InquiryCard.lesson_id.in_(lids))
                .group_by(InquiryCard.lesson_id)).all()}
        lesson_set = {l.id: _lesson_products(flags_of(l), json_of(l), ai_counts.get(l.id, 0))
                      for l in lessons}
        # 该用户全部会话行 → 产物覆盖（会话行量级小，整拉后内存判定）
        touched: dict[str, set[str]] = {}
        script_done: set[str] = set()
        sandbox_done: set[str] = set()
        for lid, st, ab, ver in s.execute(
                select(PlaySession.lesson_id, PlaySession.session_type,
                       PlaySession.abandon_node, PlaySession.verified)
                .where(PlaySession.user_id == user_key)).all():
            touched.setdefault(lid, set()).add(st)
            if st == "script" and ab == "" and ver:
                script_done.add(lid)
            elif st == "sandbox" and ab == "":
                sandbox_done.add(lid)
        finished_count, active_count = _tally(touched, script_done, sandbox_done, lesson_set)
        # recent 读档案（上次玩的课件）；char_id/act_no 取该课件最近一局剧本杀会话（续读直达）
        recent = None
        prof = s.get(UserProfile, user_key)
        if prof and prof.last_lesson_id and prof.last_lesson_id in lesson_set:
            row = s.execute(
                select(PlaySession.decision_seq, PlaySession.character_id)
                .where(PlaySession.user_id == user_key,
                       PlaySession.lesson_id == prof.last_lesson_id,
                       PlaySession.session_type == "script",
                       PlaySession.character_id != "")
                .order_by(PlaySession.created_at.desc()).limit(1)).first()
            recent = {"lesson_id": prof.last_lesson_id,
                      "title": s.scalar(select(Lesson.topic).where(Lesson.id == prof.last_lesson_id)) or "",
                      "act_no": _act_no(row.decision_seq) if row else 0,
                      "char_id": (row.character_id or "")[:32] if row else "",
                      "last_at": prof.last_played_at.isoformat() if prof.last_played_at else None}
        return {"finished_count": finished_count, "active_count": active_count,
                "total_count": len(lesson_set), "recent": recent}


def _summary_cb(user_key: str) -> dict:
    from ..storage_cb import profile as cb_profile
    from ..storage_cb import play as cb_play
    lesson_set: dict[str, set[str]] = {}
    topics: dict[str, str] = {}
    published_ids = cb_play.published_lesson_ids()
    for lid in published_ids:
        row = cb_play.select_lesson(lid) or {}
        flags = {p: (row.get(f) or "") == "approved"
                 for p, f in (("script", "script_status"), ("content", "status"),
                              ("sandbox", "sandbox_status"), ("inquiry", "inquiry_status"))}
        has_json = {"script": bool(row.get("script_json")), "content": bool(row.get("content_json")),
                    "sandbox": bool(row.get("sandbox_json")), "inquiry": True}
        topics[lid] = row.get("topic") or ""
        lesson_set[lid] = _lesson_products(flags, has_json, cb_play.approved_ai_count(lid))
    # 该用户会话行（REST 一次拉最近 50，时间倒序）→ 产物覆盖
    rows = cb_play.user_recent(user_key)
    touched: dict[str, set[str]] = {}
    script_done: set[str] = set()
    sandbox_done: set[str] = set()
    for r in rows:
        lid = r["lesson_id"]
        st = r.get("session_type") or ""
        touched.setdefault(lid, set()).add(st)
        if st == "script" and not (r.get("abandon_node") or "") and r.get("verified"):
            script_done.add(lid)
        elif st == "sandbox" and not (r.get("abandon_node") or ""):
            sandbox_done.add(lid)
    finished_count, active_count = _tally(touched, script_done, sandbox_done, lesson_set)
    # recent 读档案；char_id/act_no 取该课件最近一局剧本杀会话（rows 已时间倒序）
    last_id, last_at = cb_profile.get_last_lesson(user_key)
    recent = None
    if last_id in lesson_set:
        char_id, act = "", 0
        for r in rows:
            if (r["lesson_id"] == last_id and (r.get("session_type") or "") == "script"
                    and (r.get("character_id") or "")):
                char_id = (r.get("character_id") or "")[:32]
                act = _act_no(r.get("decision_seq"))
                break
        recent = {"lesson_id": last_id, "title": topics.get(last_id, ""), "act_no": act,
                  "char_id": char_id, "last_at": last_at}
    return {"finished_count": finished_count, "active_count": active_count,
            "total_count": len(lesson_set), "recent": recent}


@router.get("/summary")
def me_summary(user_key: str = Depends(resolve_user_key)) -> dict:
    if not user_key:
        return {"finished_count": 0, "active_count": 0, "total_count": 0, "recent": None}
    if settings.db_driver == "cloudbase":
        return _summary_cb(user_key)
    return _summary_sqla(user_key)


class ProfileBody(BaseModel):
    nickname: str

    @field_validator("nickname")
    @classmethod
    def _clean(cls, v: str) -> str:
        v = v.strip()
        if not 1 <= len(v) <= 12:
            raise ValueError("昵称须为 1–12 字")
        if re.search(r"[\x00-\x1f\x7f]", v):
            raise ValueError("昵称含非法字符")
        return v


@router.get("/profile")
def get_profile(user_key: str = Depends(portal_user_key)) -> dict:
    if settings.db_driver == "cloudbase":
        from ..storage_cb import profile as cb_profile
        return {"nickname": cb_profile.get_nickname(user_key)}
    with SessionLocal() as s:
        row = s.get(UserProfile, user_key)
        return {"nickname": (row.nickname or None) if row else None}


@router.put("/profile")
def put_profile(body: ProfileBody, user_key: str = Depends(portal_user_key)) -> dict:
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    if settings.db_driver == "cloudbase":
        from ..storage_cb import profile as cb_profile
        cb_profile.upsert(user_key, body.nickname, utcnow())
        return {"nickname": body.nickname}
    with SessionLocal() as s:
        s.execute(pg_insert(UserProfile)
                  .values(user_key=user_key, nickname=body.nickname, updated_at=utcnow())
                  .on_conflict_do_update(index_elements=["user_key"],
                                         set_={"nickname": body.nickname, "updated_at": utcnow()}))
        s.commit()
        return {"nickname": body.nickname}
