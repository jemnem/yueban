"""审核闸门 / 剧本画布的 CloudBase PG REST 实现（P2-B4）。

对应 SQLAlchemy 路径：api/review.py、api/script.py。
跨表原子操作（approve / reject）下沉 PG RPC（迁移 20261130111735）；
读路径（草稿/工序/素材统计/事实摘要）走 REST + Python 派生计算。
"""
import hashlib

from . import client
from .lessons import LESSONS, SOURCES, TASKS

DRAFTS = "content_drafts"
INQUIRY = "inquiry_cards"

# 产物 → (status 列, json 列, rev 列)——与 pipeline/product_gate.py 对齐
PRODUCT_COLS = {
    "content": ("status", "content_json", "content_rev"),
    "sandbox": ("sandbox_status", "sandbox_json", "sandbox_rev"),
    "script": ("script_status", "script_json", "script_rev"),
    "inquiry": ("inquiry_status", "inquiry_json", "inquiry_rev"),
}


def _gate_error(e: Exception):
    """RPC 业务错误 → HTTP 400（no_pending_draft / still_generating）。"""
    from fastapi import HTTPException
    msg = str(e)
    if "no_pending_draft" in msg:
        return HTTPException(400, "该产物无在途待审草稿")
    if "still_generating" in msg:
        return HTTPException(400, "新版本仍在生成中，请稍后再试")
    return HTTPException(502, f"审核操作失败: {msg[:200]}")


# ---------- 草稿 ----------

def pending_draft(lesson_id: str, product: str) -> dict | None:
    rows = client.select(DRAFTS,
                         filters={"lesson_id": f"eq.{lesson_id}",
                                  "product": f"eq.{product}",
                                  "status": "eq.pending_review"},
                         order="id.desc", limit=1)
    return rows[0] if rows else None


def latest_draft(lesson_id: str, product: str) -> dict | None:
    rows = client.select(DRAFTS,
                         filters={"lesson_id": f"eq.{lesson_id}",
                                  "product": f"eq.{product}"},
                         order="id.desc", limit=1)
    return rows[0] if rows else None


def heal_stale(lesson_id: str, cutoff_iso: str, now_iso: str) -> int:
    """预约草稿超时自愈（对齐 _heal_stale_reservations）：
    重生成预约（draft_json=NULL）超 15 分钟未履约 → rejected。返回自愈行数。"""
    stale = client.select(DRAFTS,
                          filters={"lesson_id": f"eq.{lesson_id}",
                                   "status": "eq.pending_review",
                                   "draft_json": "is.null",
                                   "created_at": "lt.%s" % cutoff_iso},
                          columns="id,feedback_note")
    n = 0
    for r in stale:
        client.update(DRAFTS, filters={"id": "eq.%s" % r["id"]}, payload={
            "status": "rejected",
            "feedback_note": r.get("feedback_note") or "生成超时失败",
            "decided_at": now_iso,
        })
        n += 1
    return n


def insert_reservation(lesson_id: str, product: str, note: str, now_iso: str) -> None:
    """预约草稿（draft_json=NULL）：新版在途占位。"""
    client.insert(DRAFTS, [{"lesson_id": lesson_id, "product": product,
                            "draft_json": None, "status": "pending_review",
                            "feedback_note": note, "created_at": now_iso}])


# ---------- 审核写路径（RPC 原子） ----------

def approve(lesson_id: str, product: str, rev: str, now_iso: str) -> None:
    """草稿原子切换为正式内容（approve_product RPC）。业务错误映射 400。"""
    from fastapi import HTTPException
    try:
        client.rpc("approve_product", {
            "p_lesson_id": lesson_id, "p_product": product,
            "p_rev": rev, "p_now": now_iso})
    except client.CloudbasePgError as e:
        raise _gate_error(e) from e


def reject(lesson_id: str, product: str, note: str, now_iso: str) -> str:
    """草稿留档驳回（reject_product RPC）。返回 'generating'（未过审，置 generating）
    或 'reserved'（已过审，预约新草稿，旧版保持可见）。业务错误映射 400。"""
    from fastapi import HTTPException
    try:
        return client.rpc("reject_product", {
            "p_lesson_id": lesson_id, "p_product": product,
            "p_note": note, "p_now": now_iso}) or "generating"
    except client.CloudbasePgError as e:
        raise _gate_error(e) from e


def withdraw(lesson_id: str, product: str, now_iso: str) -> None:
    """撤回：approved → pending_review（条件更新防并发竞态）。"""
    from fastapi import HTTPException
    status_col = PRODUCT_COLS[product][0]
    rows = client.update(LESSONS,
                         filters={"id": f"eq.{lesson_id}",
                                  status_col: "eq.approved"},
                         payload={status_col: "pending_review",
                                  "updated_at": now_iso})
    if not rows:
        raise HTTPException(400, f"{product} 非 approved 状态，无法撤回")


# ---------- 素材统计（workbench/事实摘要共用） ----------

def unexcluded_ids(lesson_id: str) -> list[int]:
    rows = client.select(SOURCES, filters={"lesson_id": f"eq.{lesson_id}",
                                           "excluded": "eq.false"},
                         columns="id", order="id")
    return [int(r["id"]) for r in rows]


def material_stats(lesson_id: str) -> tuple[int, int]:
    rows = client.select(SOURCES, filters={"lesson_id": f"eq.{lesson_id}",
                                           "excluded": "eq.false"},
                         columns="excerpt")
    return len(rows), sum(len(r.get("excerpt") or "") for r in rows)


def material_rev(lesson: dict) -> str:
    """素材版本号（对齐 pipeline/materials.material_rev 的 SHA1 前缀口径）。"""
    ids = unexcluded_ids(lesson["id"])
    facts = lesson.get("facts_rev") or ""
    payload = ",".join(map(str, ids)) + (f"|{facts}" if facts else "")
    return "v" + hashlib.sha1(payload.encode()).hexdigest()[:6]


def collecting(lesson_id: str) -> bool:
    return bool(client.select(TASKS, filters={"lesson_id": f"eq.{lesson_id}",
                                              "stage": "eq.299"},
                              columns="id", limit=1))


def latest_fetched_at(lesson_id: str) -> str | None:
    rows = client.select(SOURCES, filters={"lesson_id": f"eq.{lesson_id}",
                                           "excluded": "eq.false"},
                         columns="fetched_at", order="fetched_at.desc", limit=1)
    return rows[0]["fetched_at"] if rows else None


def acq_stages(lesson_id: str) -> list[dict]:
    """采集工序行（stage 300-399，采集报告/重试判定用）。"""
    return client.select(TASKS,
                         filters={"lesson_id": f"eq.{lesson_id}",
                                  "and": "(stage.gte.300,stage.lte.399)"},
                         order="stage")


def script_stages(lesson_id: str) -> list[dict]:
    return client.select(TASKS, filters={"lesson_id": f"eq.{lesson_id}",
                                         "stage": "gte.400"},
                         order="stage")


def tasks_in(lesson_id: str, stages: list[int]) -> list[dict]:
    return client.select(TASKS,
                         filters={"lesson_id": f"eq.{lesson_id}",
                                  "stage": f"in.({','.join(map(str, stages))})"},
                         order="stage")


# ---------- 事实摘要（对齐 pipeline/facts.facts_summary） ----------

def facts_summary(lesson: dict) -> dict:
    from ..pipeline.facts import FACT_DIMS

    live = set(unexcluded_ids(lesson["id"]))
    by_dim = {d.get("dim"): d for d in (lesson.get("facts_json") or {}).get("dims") or []
              if isinstance(d, dict)}
    dims, gaps = [], []
    total = checked = 0
    for dim in FACT_DIMS:
        rows = []
        raw_facts = (by_dim.get(dim) or {}).get("facts") or []
        for f in raw_facts:
            text = str(f.get("text") or "").strip()
            refs = [r for r in (f.get("refs") or []) if r in live]
            if not text or not refs:  # 不可溯源的事实不对外展示（同 SQLA 口径）
                continue
            rows.append({"text": text, "track": f.get("track") or "",
                         "refs": refs, "checked": True})
        total += len(rows)
        checked += len(rows)
        if not rows:
            gaps.append(dim)
        dims.append({"dim": dim, "count": len(rows),
                     "status": "ok" if rows else "missing", "facts": rows})
    return {"dims": dims, "total": total, "checked": checked, "gaps": gaps,
            "rev": lesson.get("facts_rev") or "", "has_facts": total > 0,
            "degraded": False}


# ---------- 深度探究玩家视图 ----------

def approved_ai_cards(lesson_id: str) -> list[dict]:
    return client.select(INQUIRY,
                         filters={"lesson_id": f"eq.{lesson_id}",
                                  "origin": "eq.ai", "status": "eq.approved"},
                         order="created_at.desc")
