"""lessons / sources 的 CloudBase PG REST 实现（P2-B2）。

对应 SQLAlchemy 路径：api/catalog.py、api/lessons.py（CRUD 与素材读写端点；
生成/采集编排端点仍走 SQLA，B4/B5 迁移后统一）。返回 dict（= REST JSON 行），
字段名与 ORM 列名一致，JSONB 列直接是嵌套对象。
"""
from datetime import datetime

from . import client

LESSONS = "lessons"
SOURCES = "sources"
TASKS = "generation_tasks"

# 生成/采集编排端点依赖 pipeline（SessionLocal），cloudbase 分支统一明确拒绝，
# 待 B4/B5 迁移完成后移除本守卫
_NOT_MIGRATED = "该端点依赖生成流水线，CloudBase 驱动尚未迁移（B4/B5）"


def assert_pipeline_ready() -> None:
    from fastapi import HTTPException
    raise HTTPException(503, _NOT_MIGRATED)


def get(lesson_id: str) -> dict | None:
    rows = client.select(LESSONS, filters={"id": f"eq.{lesson_id}"}, limit=1)
    return rows[0] if rows else None


def exists(lesson_id: str) -> bool:
    return bool(client.select(LESSONS, filters={"id": f"eq.{lesson_id}"},
                              columns="id", limit=1))


def insert(*, topic: str, now: datetime) -> dict:
    """新建课件：id 由应用侧 uid() 生成（对齐 SQLA default=uid）。"""
    from ..models import uid
    row = {"id": uid(), "topic": topic, "status": "draft", "mode": "textbook",
           "created_at": now.isoformat(), "updated_at": now.isoformat()}
    return client.insert(LESSONS, [row])[0]


def list_recent(limit: int = 50) -> tuple[list[dict], int]:
    """created_at 倒序快照 + 总数（truncated 判定走 RPC 聚合）。"""
    rows = client.select(LESSONS, order="created_at.desc", limit=limit)
    return rows, int(client.rpc("lesson_count") or 0)


def update_fields(lesson_id: str, payload: dict) -> None:
    client.update(LESSONS, filters={"id": f"eq.{lesson_id}"}, payload=payload)


def published_cards() -> list[dict]:
    """目录卡片墙行：is_published 且 ≥1 产物 approved，上架时间倒序（公开目录）。"""
    or_filter = ("(status.eq.approved,sandbox_status.eq.approved,"
                 "script_status.eq.approved,inquiry_status.eq.approved)")
    return client.select(LESSONS,
                         filters={"is_published": "eq.true", "or": or_filter},
                         order="published_at.desc")


def approved_ai_counts(lesson_ids: list[str]) -> dict[str, int]:
    """已审核 AI 观点数聚合（RPC，一次查询避免 N+1）。"""
    if not lesson_ids:
        return {}
    rows = client.rpc("approved_ai_inquiry_counts", {"p_lesson_ids": lesson_ids}) or []
    return {r["lesson_id"]: int(r["cnt"]) for r in rows}


def stages(lesson_id: str) -> list[dict]:
    """主流程工序行（stage<100，进度条渲染）。"""
    return client.select(TASKS,
                         filters={"lesson_id": f"eq.{lesson_id}", "stage": "lt.100"},
                         order="stage")


def delete_cascade(lesson_id: str) -> None:
    """级联删除课件及关联记录（对齐 LESSON_CHILDREN；DB 层 FK 亦为 CASCADE，双保险）。"""
    for table in ("sources", "generation_tasks", "artifacts", "llm_usage",
                  "play_sessions", "inquiry_cards", "content_drafts"):
        client.delete(table, filters={"lesson_id": f"eq.{lesson_id}"})
    client.delete(LESSONS, filters={"id": f"eq.{lesson_id}"})


# ---------- sources ----------

def list_sources(lesson_id: str, *, excluded: bool) -> list[dict]:
    return client.select(SOURCES,
                         filters={"lesson_id": f"eq.{lesson_id}",
                                  "excluded": f"eq.{str(excluded).lower()}"},
                         order="id")


def get_source(source_id: int) -> dict | None:
    rows = client.select(SOURCES, filters={"id": f"eq.{source_id}"}, limit=1)
    return rows[0] if rows else None


def insert_source(payload: dict) -> dict:
    return client.insert(SOURCES, [payload])[0]


def update_source(source_id: int, payload: dict) -> None:
    client.update(SOURCES, filters={"id": f"eq.{source_id}"}, payload=payload)
