"""产物级审核闸门（spec: product-review-gate，design D1-D4）：
四类产物（content/sandbox/script/inquiry）统一"生成→待审核→通过/驳回"状态机。

核心不变式：
- 生成管线完成 → 落 ContentDraft(pending_review)，不写正式列——正式内容列只被 approve 原子切换。
- 正式内容永不被"驳回"：驳回对象是草稿，意见作为下一版重生成的 feedback。
- 课题上架 = is_published 单一开关，≥1 个产物 approved 才可上架；用户侧仅见 approved 产物。

status 值域（正式列）：draft / generating / pending_review / approved / failed
（pending_review 仅表示"有在途草稿"，正式 JSON 列保持旧 approved 版本或为空）。
"""
from sqlalchemy import select

from ..db import SessionLocal
from ..models import ContentDraft, Lesson, utcnow

# 产物 → (status 列名, JSON 列名)
PRODUCT_FIELDS: dict[str, tuple[str, str]] = {
    "content": ("status", "content_json"),
    "sandbox": ("sandbox_status", "sandbox_json"),
    "script": ("script_status", "script_json"),
    "inquiry": ("inquiry_status", "inquiry_json"),
}
PRODUCTS = tuple(PRODUCT_FIELDS)

# 产物 → 素材版本列（审核通过时盖章；与当前 material_rev 不一致即失配）
REV_FIELDS: dict[str, str] = {
    "content": "content_rev",
    "sandbox": "sandbox_rev",
    "script": "script_rev",
    "inquiry": "inquiry_rev",
}


def stamp_material_rev(lesson_id: str, product: str) -> str:
    """记录本次通过所依据的素材池版本（调用方 commit）。驱动无关（materials 内部分发）。"""
    from .materials import material_rev

    rev = material_rev(lesson_id)
    return rev


def _field(lesson: Lesson, product: str, kind: str):
    name = PRODUCT_FIELDS[product][0 if kind == "status" else 1]
    return getattr(lesson, name)


def is_approved(lesson: Lesson, product: str) -> bool:
    return (_field(lesson, product, "status") or "") == "approved"


def any_approved(lesson: Lesson) -> bool:
    """课题上架前置：至少一个产物 approved（design D4）。"""
    return any(is_approved(lesson, p) for p in PRODUCTS)


def count_approved(lesson: Lesson) -> int:
    return sum(1 for p in PRODUCTS if is_approved(lesson, p))


def pending_draft(s, lesson_id: str, product: str) -> ContentDraft | None:
    """在途草稿（同产物同时只允许一个 pending_review，design Open Question）。"""
    return s.scalar(select(ContentDraft).where(
        ContentDraft.lesson_id == lesson_id,
        ContentDraft.product == product,
        ContentDraft.status == "pending_review",
    ).order_by(ContentDraft.id.desc()).limit(1))


def latest_draft(s, lesson_id: str, product: str) -> ContentDraft | None:
    return s.scalar(select(ContentDraft).where(
        ContentDraft.lesson_id == lesson_id,
        ContentDraft.product == product,
    ).order_by(ContentDraft.id.desc()).limit(1))


def submit_draft(s, lesson: Lesson, product: str, draft_json: dict) -> ContentDraft | None:
    """管线完成收尾：产物落草稿（pending_review），正式列不动。
    在途互斥：已有带内容的 pending_review 草稿时放弃写入（返回 None）。
    **预约草稿履约**：由"approved 产物发起重生成"预先创建的空草稿（draft_json=None），
    此处直接填充——正式列与 approved 状态均不动（旧版保持对用户可见，spec 重生成②）。
    会话 autoflush=False，先 flush 再查。调用方 commit。"""
    s.flush()
    existing = pending_draft(s, lesson.id, product)
    if existing is not None:
        if existing.draft_json is None:  # 预约草稿 → 履约填充
            existing.draft_json = draft_json
            existing.created_at = utcnow()
            if (_field(lesson, product, "status") or "") != "approved":
                setattr(lesson, PRODUCT_FIELDS[product][0], "pending_review")
            lesson.updated_at = utcnow()
            return existing
        # 已有完整在途草稿 → 互斥；但状态必须落回 pending_review（防抢占后卡死 generating）
        if (_field(lesson, product, "status") or "") not in ("approved", "pending_review"):
            setattr(lesson, PRODUCT_FIELDS[product][0], "pending_review")
            lesson.updated_at = utcnow()
        return None
    draft = ContentDraft(lesson_id=lesson.id, product=product, draft_json=draft_json,
                         status="pending_review")
    s.add(draft)
    if (_field(lesson, product, "status") or "") != "approved":
        setattr(lesson, PRODUCT_FIELDS[product][0], "pending_review")
    lesson.updated_at = utcnow()
    return draft


def approve_draft(s, lesson: Lesson, product: str) -> ContentDraft:
    """人工通过：草稿原子切换为正式内容（正式列唯一写入口）。调用方 commit。"""
    draft = pending_draft(s, lesson.id, product)
    if draft is None:
        raise ValueError(f"{product} 无在途草稿，无法通过")
    if draft.draft_json is None:
        raise ValueError(f"{product} 新版本仍在生成中，请稍后再试")
    setattr(lesson, PRODUCT_FIELDS[product][1], draft.draft_json)
    setattr(lesson, PRODUCT_FIELDS[product][0], "approved")
    setattr(lesson, REV_FIELDS[product], stamp_material_rev(lesson.id, product))
    draft.status = "approved"
    draft.decided_at = utcnow()
    lesson.updated_at = utcnow()
    return draft


def fail_pending_reservation(s, lesson_id: str, product: str, err: str) -> None:
    """生成失败收尾：结束预约草稿占位（避免「生成中」卡到 15 分钟自愈）。调用方 commit。"""
    d = pending_draft(s, lesson_id, product)
    if d is not None and d.draft_json is None:
        d.status = "rejected"
        d.feedback_note = f"{d.feedback_note} | 生成失败: {err[:200]}" if d.feedback_note else f"生成失败: {err[:200]}"
        d.decided_at = utcnow()


def withdraw_product(s, lesson: Lesson, product: str) -> None:
    """人工撤回：approved → pending_review（回到待审核）。
    正式内容保留在列（作为待审核状态的当前内容），闸门即时对用户隐藏。调用方 commit。"""
    if not is_approved(lesson, product):
        raise ValueError(f"{product} 非 approved 状态，无法撤回")
    setattr(lesson, PRODUCT_FIELDS[product][0], "pending_review")
    lesson.updated_at = utcnow()


def reject_draft(s, lesson: Lesson, product: str, note: str) -> ContentDraft:
    """人工驳回：仅作用于草稿（留档意见），正式内容不动。重生成分发由 API 层调度。调用方 commit。"""
    draft = pending_draft(s, lesson.id, product)
    if draft is None:
        raise ValueError(f"{product} 无在途草稿，无法驳回")
    draft.status = "rejected"
    draft.feedback_note = note
    draft.decided_at = utcnow()
    lesson.updated_at = utcnow()
    return draft
