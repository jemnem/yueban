"""深度探究管理端（论证卡/AI 观点/视角包）的 CloudBase PG REST 实现（P2-B5a）。"""
from . import client
from .lessons import LESSONS, SOURCES, TASKS
from . import review as cb_review

CARDS = "inquiry_cards"


def get_card(card_id: str) -> dict | None:
    rows = client.select(CARDS, filters={"id": f"eq.{card_id}"}, limit=1)
    return rows[0] if rows else None


def list_ai_cards(lesson_id: str) -> list[dict]:
    return client.select(CARDS, filters={"lesson_id": f"eq.{lesson_id}",
                                         "origin": "eq.ai"},
                         order="created_at.desc")


def card_update(card_id: str, payload: dict) -> None:
    client.update(CARDS, filters={"id": f"eq.{card_id}"}, payload=payload)


def card_delete(card_id: str) -> None:
    client.delete(CARDS, filters={"id": f"eq.{card_id}"})


def delete_cards_by_stance(lesson_id: str, stance: str) -> int:
    return client.delete(CARDS, filters={"lesson_id": f"eq.{lesson_id}",
                                         "origin": "eq.ai",
                                         "stance": f"eq.{stance}"})


def insert_card(payload: dict) -> dict:
    return client.insert(CARDS, [payload])[0]


def tasks_200(lesson_id: str) -> list[dict]:
    """探究工序行（stage 200-298；299 是采集哨兵段）。"""
    return client.select(TASKS, filters={"lesson_id": f"eq.{lesson_id}",
                                         "and": "(stage.gte.200,stage.lte.298)"},
                         order="stage")


def package(lesson_id: str) -> dict | None:
    """当前可用视角卡包：在途草稿优先，其次正式列（对齐 api/inquiry._package）。"""
    d = cb_review.pending_draft(lesson_id, "inquiry")
    if d is not None and d.get("draft_json"):
        return d.get("draft_json")
    lesson = client.select(LESSONS, filters={"id": f"eq.{lesson_id}"},
                           columns="inquiry_json", limit=1)
    return lesson[0].get("inquiry_json") if lesson else None


def sources_for_card(lesson_id: str) -> list[dict]:
    """论证卡证据引用的素材（按 id 排序 = source_idx 语义，对齐 SQLA 路径）。"""
    return client.select(SOURCES, filters={"lesson_id": f"eq.{lesson_id}",
                                           "excluded": "eq.false"}, order="id")


def update_package(lesson_id: str, pkg: dict, now_iso: str) -> None:
    """卡包写回正式列（create/delete stance 的非草稿路径）。"""
    client.update(LESSONS, filters={"id": f"eq.{lesson_id}"},
                  payload={"inquiry_json": pkg, "updated_at": now_iso})


def update_pending_draft(draft_id: int, pkg: dict) -> None:
    """卡包写回在途草稿。"""
    client.update("content_drafts", filters={"id": f"eq.{draft_id}"},
                  payload={"draft_json": pkg})


def touch_lesson(lesson_id: str, now_iso: str) -> None:
    client.update(LESSONS, filters={"id": f"eq.{lesson_id}"},
                  payload={"updated_at": now_iso})


def promote_package(lesson_id: str, lesson: dict, now_iso: str) -> None:
    """首篇观点通过 → 深度探究产物正式可用（对齐 api/inquiry._promote_inquiry_package）：
    在途草稿有内容 → approve RPC 原子转正；否则状态直接置 approved + rev 盖章。"""
    from fastapi import HTTPException
    if (lesson.get("inquiry_status") or "") == "approved":
        return
    d = cb_review.pending_draft(lesson_id, "inquiry")
    if d is not None and d.get("draft_json") is not None:
        cb_review.approve(lesson_id, "inquiry", cb_review.material_rev(lesson), now_iso)
        return
    rows = client.update(LESSONS,
                         filters={"id": f"eq.{lesson_id}",
                                  "inquiry_status": "neq.approved"},
                         payload={"inquiry_status": "approved",
                                  "inquiry_rev": cb_review.material_rev(lesson),
                                  "updated_at": now_iso})
    if not rows:
        raise HTTPException(400, "视角包状态冲突，请刷新后重试")
