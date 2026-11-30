"""公开目录（spec: public-catalog）：GET /api/catalog 无登录墙，仅返回已上架包的卡片墙字段。
玩家可见 = is_published 且至少一个产物 approved（spec: product-review-gate）。响应白名单构造，不含内部字段。"""
from fastapi import APIRouter, Response
from sqlalchemy import func, or_, select

from ..db import SessionLocal
from ..models import Lesson

router = APIRouter(prefix="/api/catalog", tags=["catalog"])


def _inquiry_card_counts(lesson_ids: list[str]) -> dict[str, int]:
    """各课件已审核通过的 AI 观点数（门户「探究」标签/折卡的显示依据：≥1 篇才显示）；一次聚合避免 N+1"""
    from ..models import InquiryCard
    if not lesson_ids:
        return {}
    with SessionLocal() as s:
        rows = s.execute(
            select(InquiryCard.lesson_id, func.count(InquiryCard.id))
            .where(InquiryCard.lesson_id.in_(lesson_ids),
                   InquiryCard.origin == "ai", InquiryCard.status == "approved")
            .group_by(InquiryCard.lesson_id)
        ).all()
        return {lid: int(c) for lid, c in rows}

# 每幕约 45 秒（含选后反馈阅读），折一总时长派生值
_SECONDS_PER_ACT = 45


def _hook(desc: str, limit: int = 100) -> str:
    """卡片 hook 按句子边界截断：整句收录直到超出限制，绝不切断句子"""
    desc = desc.strip()
    if len(desc) <= limit:
        return desc
    out = ""
    for part in desc.split("。"):
        if not part:
            continue
        cand = out + part + "。"
        if len(cand) > limit:
            break
        out = cand
    return out or desc[:limit]


def _pkg_card(lesson: Lesson, analyses_count: dict[str, int]) -> dict:
    """卡片墙字段白名单：题名/时代/钩子/标签（题材占位·时长·抉择数·推演密度）/四折可用性"""
    script = lesson.script_json or {}
    meta = script.get("meta") or {}
    acts = script.get("acts") or []
    # 抉择数与时长按单角色剧情线（每角色一条专属线，取最长线）
    lines: dict[str, int] = {}
    total_choices = 0
    infer = 0
    all_choices = 0
    for a in acts:
        cid = a.get("character_id") or ""
        lines[cid] = lines.get(cid, 0) + 1
        for c in a.get("choices") or []:
            all_choices += 1
            if c.get("plausible"):
                infer += 1
    n_acts = max(lines.values()) if lines else 0
    return {
        "lesson_id": lesson.id,
        "title": lesson.topic,
        "era": meta.get("era_note") or "",
        "hook": _hook(lesson.description or ""),  # 主题级描述（不取剧本杀 intro，避免产物叙事混入主题卡片）
        "tags": {
            "subject": "",  # 题材轴：V0.1 无结构化字段，留空由前端按时代展示
            "minutes": max(1, round(n_acts * _SECONDS_PER_ACT / 60)),
            "choices_total": n_acts,
            "infer_density": round(infer / all_choices, 2) if all_choices else 0,
        },
        "folds": {  # 四折可用性：折一必备，折二三四按各产物 ready
            "script": (lesson.script_status or "") == "approved",
            "sandbox": (lesson.sandbox_status or "") == "approved",
            "content": (lesson.status or "") == "approved" and bool(lesson.content_json),
            "inquiry": (lesson.inquiry_status or "") == "approved" and analyses_count.get(lesson.id, 0) > 0,
        },
        "price": "free",  # 数据期隐式免费（spec: player-entitlements）
    }


@router.get("")
def catalog(response: Response) -> dict:
    response.headers["Cache-Control"] = "no-store"  # 上架状态/折可用性/描述随时变化
    with SessionLocal() as s:
        rows = s.scalars(
            select(Lesson)
            .where(Lesson.is_published.is_(True),
            or_(Lesson.status == "approved", Lesson.sandbox_status == "approved",
                Lesson.script_status == "approved", Lesson.inquiry_status == "approved"))
            .order_by(Lesson.published_at.desc())
        ).all()
        counts = _inquiry_card_counts([r.id for r in rows])
        return {"packages": [_pkg_card(r, counts) for r in rows]}
