"""API：沙盘演练生成与查询（文档 12.1）"""
from fastapi import APIRouter, BackgroundTasks, HTTPException
from sqlalchemy import func, update

from ..config import settings
from ..constants import ESTIMATED_SECONDS_SANDBOX
from ..db import SessionLocal
from ..models import Lesson

router = APIRouter(prefix="/api/lessons", tags=["sandbox"])


@router.post("/{lesson_id}/sandbox", status_code=202)
def generate_sandbox(lesson_id: str, background_tasks: BackgroundTasks):
    """触发生成沙盘演练（从课件已审核素材派生；约 1-2 分钟，前端轮询）"""
    from ..pipeline import store
    from ..pipeline.materials import MIN_SOURCES, collecting, count_sources
    from ..pipeline.runner import reset_stages
    from ..pipeline.sandbox_runner import run_sandbox_pipeline

    lesson = store.get_lesson(lesson_id)
    if not lesson:
        raise HTTPException(404, "lesson 不存在")
    # 四产物平级：生成只看素材底座就绪，不看导读状态
    if collecting(lesson_id):
        raise HTTPException(409, "素材采集中，请稍后再生成沙盘")
    n = count_sources(lesson_id)
    if n < MIN_SOURCES:
        raise HTTPException(400, f"素材不足（当前 {n} 条，至少需要 {MIN_SOURCES} 条），请先在素材底座补采")
    # 原子抢占（P1 竞态修复）：并发双触发只有一个能置 generating
    if settings.db_driver == "cloudbase":
        from ..storage_cb import client
        # coalesce(sandbox_status,'') != 'generating' 的 REST 等价：NULL 行也要命中
        claimed = bool(client.update(
            "lessons",
            filters={"id": f"eq.{lesson_id}",
                     "or": "(sandbox_status.neq.generating,sandbox_status.is.null)"},
            payload={"sandbox_status": "generating"}))
    else:
        with SessionLocal() as s:
            claimed = s.execute(
                update(Lesson)
                .where(Lesson.id == lesson_id,
                       func.coalesce(Lesson.sandbox_status, "") != "generating")
                .values(sandbox_status="generating"))
            s.commit()
            claimed = claimed.rowcount > 0
    if not claimed:
        raise HTTPException(409, "沙盘正在生成中")
    reset_stages(lesson_id, 100, 199)  # 清沙盘工序行（防进度条重放上一轮 done）

    def job():
        try:
            run_sandbox_pipeline(lesson_id)
        except Exception as e:  # noqa: BLE001  后台线程异常兜底：标记失败，绝不静默挂死
            from ..pipeline.sandbox_runner import fail_sandbox
            fail_sandbox(lesson_id, str(e))

    background_tasks.add_task(job)
    return {"accepted": True, "estimated_seconds": ESTIMATED_SECONDS_SANDBOX}


@router.get("/{lesson_id}/sandbox")
def get_sandbox(lesson_id: str):
    """沙盘状态 + 数据（前端 2s 轮询进度用）"""
    from ..pipeline import store

    lesson = store.get_lesson(lesson_id)
    if not lesson:
        raise HTTPException(404, "lesson 不存在")
    tasks = store.stages_between(lesson_id, 100, 199)
    return {
        "lesson_id": lesson_id,
        "status": lesson.get("sandbox_status") or "draft",
        "sandbox": lesson.get("sandbox_json"),
        "stages": [{"stage": t["stage"], "status": t["status"],
                    "error": t.get("error") or ""} for t in tasks],
    }
