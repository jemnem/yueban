"""公开游玩投影（spec: public-catalog，design D3/D4）：GET /api/play/{lesson_id} 无登录墙。
当前全折开锁（运营决策：先不加锁）：折一剧本杀玩家视角白名单投影（剔除 plausible/outcome_hint/
real_choice/review_marks 等内部字段防剧透——但揭底 reveal 直发）；折二/三/四（content/sandbox/inquiry）
仅受「产物审核闸门」约束（approved 才下发），不再要求完局。未上架或不存在 → 404。
完局（finished）仍照常统计上报，仅保留为运营看板口径，不做内容门禁；如需重新加锁，
恢复各端点的 _user_finished 判定即可（git 历史见 770795a 之前版本）。
权益校验（spec: player-entitlements）：数据期上架包隐式免费，entitlements 行存在则按行放行。"""
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from ..config import settings
from ..db import SessionLocal
from ..models import Entitlement, Lesson, PlaySession, QuotaCounter, utcnow
from ..pipeline.product_gate import any_approved, is_approved
from .deps import resolve_auth_state, resolve_user_key
from .me import record_last_lesson
from .nonces import sign_nonce

router = APIRouter(prefix="/api/play", tags=["play"])


def _cb_play():
    """cloudbase 驱动的门户存储层（延迟导入，SQLA 路径零开销）"""
    from ..storage_cb import play as cb_play
    return cb_play


def _approved_flags(row: dict) -> dict[str, bool]:
    """REST dict 版产物 approved 判定（content 产物=lessons.status 列）"""
    return {p: (row.get(f) or "") == "approved"
            for p, f in (("content", "status"), ("sandbox", "sandbox_status"),
                         ("script", "script_status"), ("inquiry", "inquiry_status"))}

# 深度分析生成配额（P0-2）：公开 SSE 无鉴权，按 user_key 每日限额防 LLM 费用攻击
_ANALYZE_DAILY_LIMIT = 30

# ---------- 折一白名单投影（白名单构造，不是剔除——漏字段的字段根本进不来） ----------


def _project_script(script: dict) -> dict:
    """玩家视角折一投影：只保留游玩所需字段。choices 只留 seal/label/deltas；
    characters 剔除 real_choice（史实选择=复盘揭示）；endings 保留 rule/real 供客户端 evalRule 终局判定。"""
    meta = script.get("meta") or {}
    return {
        "meta": {"title": meta.get("title") or "", "era_note": meta.get("era_note") or "",
                 "intro": meta.get("intro") or ""},
        "timeline": [
            {"no": t.get("no"), "year": t.get("year"), "event": t.get("event")}
            for t in script.get("timeline") or []
        ],
        "characters": [
            {"id": c.get("id"), "name": c.get("name"), "identity": c.get("identity"),
             "status": c.get("status"), "situation": c.get("situation"), "knows": c.get("knows")}
            for c in script.get("characters") or []
        ],
        "acts": [
            {"id": a.get("id"), "character_id": a.get("character_id"), "no": a.get("no"),
             "anchor_year": a.get("anchor_year"), "title": a.get("title"), "scene": a.get("scene"),
             "choices": [
                 {"seal": c.get("seal"), "label": c.get("label"), "deltas": c.get("deltas") or {},
                  "goto": c.get("goto")}  # 分支跳转（spec: add-script-branch-canvas）：引擎据此跳幕/提前终局
                 for c in a.get("choices") or []
             ]}
            for a in script.get("acts") or []
        ],
        "branches": script.get("branches") or {},
        "endings": script.get("endings") or [],
    }


def _project_reveal(script: dict) -> dict:
    """折二揭底投影（完局后才下发）：史实标记/后果提示/真实选择在此揭示（D9 复盘全揭）"""
    return {
        "characters": [
            {"id": c.get("id"), "name": c.get("name"), "identity": c.get("identity"),
             "real_choice": c.get("real_choice") or "", "source_idx": c.get("source_idx") or []}
            for c in script.get("characters") or []
        ],
        "acts": [
            {"character_id": a.get("character_id"), "no": a.get("no"), "title": a.get("title"),
             "choices": [
                 {"seal": c.get("seal"), "label": c.get("label"), "plausible": bool(c.get("plausible")),
                  "outcome_hint": c.get("outcome_hint") or ""}
                 for c in a.get("choices") or []
             ]}
            for a in script.get("acts") or []
        ],
    }


def _user_finished(lesson_id: str, user_key: str) -> bool:
    """完局判定（统计口径，非内容门禁——全折开锁后仅用于 finished 字段与 Me 页进度）。
    verified 由 stats.py 落库时判定（nonce 签名 + 服务端时长窗 + 决策覆盖），防伪造完局数据。"""
    if not user_key:
        return False
    if settings.db_driver == "cloudbase":
        return _cb_play().user_finished(lesson_id, user_key)
    with SessionLocal() as s:
        row = s.scalar(select(PlaySession).where(
            PlaySession.lesson_id == lesson_id,
            PlaySession.session_type == "script",
            PlaySession.user_id == user_key,
            PlaySession.abandon_node == "",
            PlaySession.verified == True,  # noqa: E712  SQLAlchemy 需要 == 比较
        ).limit(1))
        return row is not None


def _check_analyze_quota(user_key: str) -> None:
    """深度分析每日配额（P0-2）：公开 SSE 无鉴权，按 user_key 每日限额防 LLM 费用攻击。
    无 user_key 直接拒绝（连伪造完局的匿名流量也进不来）；计数原子 upsert（先扣后查，多 worker 一致）。"""
    if not user_key:
        raise HTTPException(429, "缺少匿名身份，无法使用深度分析")
    key = f"analyze:{user_key}:{utcnow().date().isoformat()}"
    if settings.db_driver == "cloudbase":
        from ..storage_cb import quota as cb_quota
        # 复用 quota_increment RPC：单语句自增+回读，多 worker 一致
        count = cb_quota.quota_increment(key)
    else:
        with SessionLocal() as s:
            s.execute(
                pg_insert(QuotaCounter)
                .values(key=key, count=1)
                .on_conflict_do_update(index_elements=["key"], set_={"count": QuotaCounter.count + 1})
            )
            count = s.scalar(select(QuotaCounter.count).where(QuotaCounter.key == key))
            s.commit()
    if (count or 0) > _ANALYZE_DAILY_LIMIT:
        raise HTTPException(429, "今日深度分析次数已用完，明天再来吧")


def _check_entitlement(lesson_id: str, user_key: str) -> None:
    """权益放行（D6）：数据期上架包隐式免费；存在权益行则按行（source ∈ free/redeem/... 均为授权）。
    V0.2 支付接入时只改此处判定（无行且非免费包 → 403），门户与端点无需重构。"""
    if not user_key:
        return  # 无 user_key：数据期同样放行（匿名可达，spec: player-entitlements）
    if settings.db_driver == "cloudbase":
        _cb_play().has_entitlement(lesson_id, user_key)  # 有行/无行：数据期均放行（V0.2 在此改判）
        return
    with SessionLocal() as s:
        row = s.scalar(select(Entitlement).where(
            Entitlement.lesson_id == lesson_id, Entitlement.user_key == user_key).limit(1))
        if row is not None:
            return  # 行存在 → 按行放行
        return  # 无行 → 隐式免费（数据期；V0.2 付费包在此改判）


def _trial_locked() -> HTTPException:
    """体验卷拦截（spec: add-anon-trial-entitlement D2）：结构化 detail 供前端识别并引导登录"""
    return HTTPException(403, detail={"code": "TRIAL_LOCKED", "message": "登录后解锁更多卷宗"})


@router.get("/progress")
def play_progress(x_user_key: str = Depends(resolve_user_key)) -> dict:
    """各上架包完局进度（Me 页轻量探测，P1 修复）：{lesson_id: true}——替代逐包拉全量 play 数据"""
    finished: dict[str, bool] = {}
    if x_user_key:
        if settings.db_driver == "cloudbase":
            cb = _cb_play()
            lids = cb.published_lesson_ids()
            finished = cb.finished_lessons(x_user_key, lids)
        else:
            with SessionLocal() as s:
                _ors = [getattr(Lesson, f) == "approved"
                        for f in ("status", "sandbox_status", "script_status", "inquiry_status")]
                lids = [r[0] for r in s.execute(
                    select(Lesson.id).where(Lesson.is_published == True,  # noqa: E712
                                            or_(*_ors))).all()]
                if lids:
                    done = s.execute(
                        select(PlaySession.lesson_id).where(
                            PlaySession.user_id == x_user_key,
                            PlaySession.session_type == "script",
                            PlaySession.abandon_node == "",
                            PlaySession.verified == True,  # noqa: E712
                            PlaySession.lesson_id.in_(lids)).distinct()).all()
                    finished = {r[0]: True for r in done}
    return {"progress": finished}


@router.get("/{lesson_id}")
def play_data(lesson_id: str, auth_state: tuple[str, bool] = Depends(resolve_auth_state), response: Response = None) -> dict:
    response.headers["Cache-Control"] = "no-store"  # 同 URL 不同匿名身份数据不同，严禁缓存
    """x-user-key：门户匿名 uuid（localStorage）；登录用户传派生键。
    体验卷校验（spec: add-anon-trial-entitlement D2）：匿名仅可达 is_trial=true 的上架课件，
    其余 403 TRIAL_LOCKED（前端引导登录）；校验不追溯已开始的游玩会话（进度读取端点不拦）。"""
    x_user_key, is_member = auth_state
    _check_entitlement(lesson_id, x_user_key)
    if settings.db_driver == "cloudbase":
        cb = _cb_play()
        row = cb.select_lesson(lesson_id)  # 见 storage_cb.play
        if not row or not row.get("is_published") or not any(_approved_flags(row).values()):
            raise HTTPException(404, "包不存在或未上架")
        if not is_member and not row.get("is_trial"):
            raise _trial_locked()
        flags = _approved_flags(row)
        finished = cb.user_finished(lesson_id, x_user_key)
        analyses_count = cb.approved_ai_count(lesson_id)
        resp: dict = {
            "lesson_id": row["id"],
            "title": row["topic"],
            "description": row.get("description") or "",
            "finished": finished,
            "folds_available": {
                "script": flags["script"] and bool(row.get("script_json")),
                "content": flags["content"] and bool(row.get("content_json")),
                "sandbox": flags["sandbox"] and bool(row.get("sandbox_json")),
                "inquiry": flags["inquiry"] and analyses_count > 0,
            },
            "folds": {
                **({"script": _project_script(row.get("script_json") or {})}
                   if flags["script"] else {}),
            },
        }
        if x_user_key:
            resp["session_nonce"] = sign_nonce(row["id"], x_user_key)
        # 全折开锁：产物 approved 即直发，不再要求完局
        if flags["script"]:
            resp["folds"]["reveal"] = _project_reveal(row.get("script_json") or {})
        if flags["content"]:
            resp["folds"]["content"] = row.get("content_json") or {}
        if flags["sandbox"]:
            resp["folds"]["sandbox"] = row.get("sandbox_json") or {}
        if flags["inquiry"]:
            inquiry = _project_inquiry(row.get("inquiry_json") or {})
            inquiry["analyses_count"] = analyses_count
            resp["folds"]["inquiry"] = inquiry
        record_last_lesson(x_user_key, lesson_id)  # 进入课件成功 → 覆盖写「上次玩的课件」
        return resp
    with SessionLocal() as s:
        lesson = s.get(Lesson, lesson_id)
        if not lesson or not lesson.is_published or not any_approved(lesson):
            raise HTTPException(404, "包不存在或未上架")
        if not is_member and not lesson.is_trial:
            raise _trial_locked()

        finished = _user_finished(lesson_id, x_user_key)
        # 各折产物可用性（与完局解耦）：未完局用户也据此渲染锁卡或隐藏折卡
        from ..models import InquiryCard as _IC
        analyses_count = int(s.scalar(select(func.count(_IC.id)).where(
            _IC.lesson_id == lesson.id, _IC.origin == "ai", _IC.status == "approved")) or 0)
        resp: dict = {
            "lesson_id": lesson.id,
            "title": lesson.topic,
            "description": lesson.description or "",
            "finished": finished,
            "folds_available": {  # spec: product-review-gate——仅 approved 产物可见
                "script": is_approved(lesson, "script") and bool(lesson.script_json),
                "content": is_approved(lesson, "content") and bool(lesson.content_json),
                "sandbox": is_approved(lesson, "sandbox") and bool(lesson.sandbox_json),
                # 深度探究：至少一篇观点审核通过才对客户端可见
                "inquiry": is_approved(lesson, "inquiry") and analyses_count > 0,
            },
            "folds": {
                **({"script": _project_script(lesson.script_json or {})}
                   if is_approved(lesson, "script") else {}),
            },
        }
        # 完局 nonce：客户端完局上报时回传，服务端据此判 verified（统计口径，非门禁）
        if x_user_key:
            resp["session_nonce"] = sign_nonce(lesson.id, x_user_key)
        # 全折开锁：产物 approved 即直发，不再要求完局
        if is_approved(lesson, "script"):
            resp["folds"]["reveal"] = _project_reveal(lesson.script_json or {})  # 揭底：史实对照/复盘揭示
        if is_approved(lesson, "content"):
            resp["folds"]["content"] = lesson.content_json or {}
        if is_approved(lesson, "sandbox"):
            resp["folds"]["sandbox"] = lesson.sandbox_json or {}
        if is_approved(lesson, "inquiry"):
            inquiry = _project_inquiry(lesson.inquiry_json or {})
            inquiry["analyses_count"] = analyses_count  # 已生成深度分析数
            resp["folds"]["inquiry"] = inquiry
        record_last_lesson(x_user_key, lesson_id)  # 进入课件成功 → 覆盖写「上次玩的课件」
        return resp


# ---------- 折四深度探究（门户公开端点，spec: add-script-branch-canvas 后的门户重组） ----------
# 全折开锁：完局门禁已删（运营决策），生成走既有 inquiry 管线（save_deep_analysis 含适宜性闸门）


def _project_inquiry(inquiry: dict) -> dict:
    """门户视角深度探究投影：立场卡 + 证据卡（title/摘要/链接本就是给学生看的素材）。"""
    return {
        "stances": inquiry.get("stances") or [],
        "cards": inquiry.get("cards") or [],
        "src": inquiry.get("src") or "",
    }


def _published_or_404(s, lesson_id: str) -> Lesson:
    """spec: product-review-gate：课题已发布且至少一个产物 approved（不再被剧本杀绑架）"""
    lesson = s.get(Lesson, lesson_id)
    if not lesson or not lesson.is_published or not any_approved(lesson):
        raise HTTPException(404, "包不存在或未上架")
    return lesson


def _published_row_or_404(lesson_id: str) -> dict:
    """REST dict 版上架校验（spec: product-review-gate）"""
    row = _cb_play().select_lesson(lesson_id)
    if not row or not row.get("is_published") or not any(_approved_flags(row).values()):
        raise HTTPException(404, "包不存在或未上架")
    return row


@router.get("/{lesson_id}/inquiry")
def play_inquiry(lesson_id: str, x_user_key: str = Depends(resolve_user_key), response: Response = None) -> dict:
    response.headers["Cache-Control"] = "no-store"
    """折四状态 + 立场卡包（全折开锁：仅审核闸门）。"""
    if settings.db_driver == "cloudbase":
        row = _published_row_or_404(lesson_id)
        record_last_lesson(x_user_key, lesson_id)
        return {"lesson_id": row["id"], "status": row.get("inquiry_status") or "draft",
                "finished": _user_finished(lesson_id, x_user_key), "inquiry": _project_inquiry(row.get("inquiry_json") or {})}
    with SessionLocal() as s:
        lesson = _published_or_404(s, lesson_id)
        record_last_lesson(x_user_key, lesson_id)
        inquiry = lesson.inquiry_json or {}
        return {"lesson_id": lesson.id, "status": lesson.inquiry_status or "draft",
                "finished": _user_finished(lesson_id, x_user_key), "inquiry": _project_inquiry(inquiry)}


@router.get("/{lesson_id}/inquiry/analyses")
def play_inquiry_analyses(lesson_id: str, x_user_key: str = Depends(resolve_user_key), response: Response = None) -> dict:
    response.headers["Cache-Control"] = "no-store"
    """已审核通过的深度观点列表（按时间倒序）；未通过/草稿不对客户端下发。"""
    from ..models import InquiryCard

    if settings.db_driver == "cloudbase":
        _published_row_or_404(lesson_id)
        record_last_lesson(x_user_key, lesson_id)
        cards = _cb_play().approved_analyses(lesson_id)
        return {"analyses": [{"card_id": c["id"], "angle": c["stance"], "title": c["claim"],
                              "created_at": c["created_at"]} for c in cards]}
    with SessionLocal() as s:
        _published_or_404(s, lesson_id)
        record_last_lesson(x_user_key, lesson_id)
        cards = s.scalars(select(InquiryCard).where(
            InquiryCard.lesson_id == lesson_id, InquiryCard.origin == "ai",
            InquiryCard.status == "approved").order_by(InquiryCard.created_at.desc())).all()
        return {"analyses": [{"card_id": c.id, "angle": c.stance, "title": c.claim,
                              "created_at": c.created_at} for c in cards]}


@router.get("/{lesson_id}/inquiry/analyze/stream")
def play_analyze_stream(lesson_id: str, angle: str, x_user_key: str = Depends(resolve_user_key)):
    """按视角流式生成深度分析（SSE）：stage → delta → done（落库走适宜性闸门）。"""
    import json as _json

    from ..agents import roles
    from ..pipeline.inquiry_runner import save_deep_analysis

    angle = (angle or "").strip()[:40]
    if not angle:
        raise HTTPException(400, "angle 不能为空")
    if settings.db_driver == "cloudbase":
        lesson = _published_row_or_404(lesson_id)
        if (lesson.get("inquiry_status") or "") != "approved" or not lesson.get("inquiry_json"):
            raise HTTPException(400, "深度探究未就绪")
        cards = lesson["inquiry_json"].get("cards", [])
        course_name = lesson["topic"]
    else:
        with SessionLocal() as s:
            lesson = _published_or_404(s, lesson_id)
            if (lesson.inquiry_status or "") != "approved" or not lesson.inquiry_json:
                raise HTTPException(400, "深度探究未就绪")
            cards = lesson.inquiry_json.get("cards", [])
            course_name = lesson.topic
    # 扣配额必须在 published/完局/就绪校验之后：否则拿任意受害者 user_key 反复请求
    # 即可在对方未解锁的课件上烧光其每日配额（配额攻击面）
    _check_analyze_quota(x_user_key)

    def gen():
        try:
            for kind, payload in roles.deep_analysis_stream(course_name, angle, cards, lesson_id):
                if kind == "stage":
                    yield f"event: stage\ndata: {_json.dumps({'label': payload}, ensure_ascii=False)}\n\n"
                elif kind == "delta":
                    yield f"event: delta\ndata: {_json.dumps({'text': payload}, ensure_ascii=False)}\n\n"
                elif kind == "save":
                    try:
                        card_id = save_deep_analysis(
                            lesson_id, angle, payload["title"], payload["content"],
                            origin="student", status="approved")
                    except roles.ReviewRejected as e:
                        yield f"event: error\ndata: {_json.dumps({'message': f'内容未通过适宜性审核: {"; ".join(e.issues)[:200]}'}, ensure_ascii=False)}\n\n"
                        return
                    yield f"event: done\ndata: {_json.dumps({'card_id': card_id, 'title': payload['title']}, ensure_ascii=False)}\n\n"
        except Exception:  # noqa: BLE001
            import logging
            logging.getLogger("play.analyze").exception("analyze stream 失败 lesson=%s angle=%s", lesson_id, angle)
            yield f"event: error\ndata: {_json.dumps({'message': '生成暂时不可用，请稍后再试'}, ensure_ascii=False)}\n\n"

    from fastapi.responses import StreamingResponse
    return StreamingResponse(gen(), media_type="text/event-stream")


@router.get("/inquiry/cards/{card_id}")
def play_inquiry_card(card_id: str, x_user_key: str = Depends(resolve_user_key), response: Response = None) -> dict:
    response.headers["Cache-Control"] = "no-store"
    """单条深度分析读取（rail 切换）：白名单投影，不泄露内部字段。"""
    from ..models import InquiryCard

    if settings.db_driver == "cloudbase":
        card = _cb_play().get_card(card_id)
        if not card or card.get("origin") != "ai" or card.get("status") != "approved":
            raise HTTPException(404, "深度观点不存在")
        row = _published_row_or_404(card["lesson_id"])
        cited = (card.get("evidence_json") or {}).get("cited_cards", [])
        return {"card_id": card["id"], "topic": row["topic"], "stance": card["stance"],
                "claim": card["claim"], "content": (card.get("evidence_json") or {}).get("content", ""),
                "cited_cards": [{"idx": c.get("idx"), "title": c.get("title"),
                                 "authority_level": c.get("authority_level")} for c in cited],
                "created_at": card["created_at"]}
    with SessionLocal() as s:
        card = s.get(InquiryCard, card_id)
        if not card or card.origin != "ai" or card.status != "approved":
            raise HTTPException(404, "深度观点不存在")
        lesson = _published_or_404(s, card.lesson_id)
        cited = (card.evidence_json or {}).get("cited_cards", [])
        return {"card_id": card.id, "topic": lesson.topic, "stance": card.stance,
                "claim": card.claim, "content": (card.evidence_json or {}).get("content", ""),
                "cited_cards": [{"idx": c.get("idx"), "title": c.get("title"),
                                 "authority_level": c.get("authority_level")} for c in cited],
                "created_at": card.created_at}
