"""API：沙盘演练生成与查询（文档 12.1）"""
from fastapi import APIRouter, BackgroundTasks, HTTPException
from sqlalchemy import func, select, update

from ..db import SessionLocal
from ..models import GenerationTask, Lesson

router = APIRouter(prefix="/api/lessons", tags=["sandbox"])


@router.post("/{lesson_id}/sandbox", status_code=202)
def generate_sandbox(lesson_id: str, background_tasks: BackgroundTasks):
    """触发生成沙盘演练（从课件已审核素材派生；约 1-2 分钟，前端轮询）"""
    from ..pipeline.runner import reset_stages
    from ..pipeline.sandbox_runner import run_sandbox_pipeline

    with SessionLocal() as s:
        lesson = s.get(Lesson, lesson_id)
        if not lesson:
            raise HTTPException(404, "lesson 不存在")
        # 四产物平级：生成只看素材底座就绪，不看导读状态
        from ..pipeline.materials import MIN_SOURCES, collecting, count_sources
        if collecting(s, lesson_id):
            raise HTTPException(409, "素材采集中，请稍后再生成沙盘")
        n = count_sources(s, lesson_id)
        if n < MIN_SOURCES:
            raise HTTPException(400, f"素材不足（当前 {n} 条，至少需要 {MIN_SOURCES} 条），请先在素材底座补采")
        # 原子抢占（P1 竞态修复）：并发双触发只有一个能置 generating
        claimed = s.execute(
            update(Lesson)
            .where(Lesson.id == lesson_id,
                   func.coalesce(Lesson.sandbox_status, "") != "generating")
            .values(sandbox_status="generating"))
        s.commit()
        if claimed.rowcount == 0:
            raise HTTPException(409, "沙盘正在生成中")
    reset_stages(lesson_id, 100, 199)  # 清沙盘工序行（防进度条重放上一轮 done）

    def job():
        try:
            run_sandbox_pipeline(lesson_id)
        except Exception as e:  # noqa: BLE001  后台线程异常兜底：标记失败，绝不静默挂死
            from ..pipeline.sandbox_runner import fail_sandbox
            fail_sandbox(lesson_id, str(e))

    background_tasks.add_task(job)
    return {"accepted": True, "estimated_seconds": 90}


@router.get("/{lesson_id}/sandbox")
def get_sandbox(lesson_id: str):
    """沙盘状态 + 数据（前端 2s 轮询进度用）"""
    with SessionLocal() as s:
        lesson = s.get(Lesson, lesson_id)
        if not lesson:
            raise HTTPException(404, "lesson 不存在")
        tasks = s.scalars(
            select(GenerationTask)
            .where(GenerationTask.lesson_id == lesson_id, GenerationTask.stage.between(100, 199))
            .order_by(GenerationTask.stage)
        ).all()
        return {
            "lesson_id": lesson_id,
            "status": lesson.sandbox_status or "draft",
            "sandbox": lesson.sandbox_json,
            "stages": [{"stage": t.stage, "status": t.status, "error": t.error} for t in tasks],
        }
