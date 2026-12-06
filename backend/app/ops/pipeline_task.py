"""采纳后的后台重生成任务（ops-mvp1，design D7）：BackgroundTasks 入口，自带会话与重试。

run_script_pipeline 自带 fail-closed（异常吞掉并写 GenerationTask.error + script_status=failed），
本模块以「产物状态」为成败依据：pending_review → reviewing；failed → 自动重试 1 次后置 failed。
管线本体经 pipeline.store 驱动无关层可用；任务/课件状态读写按 db_driver 分发
（spec: add-ops-cloudbase-track）。
"""
from sqlalchemy.orm import Session

from ..config import settings
from ..db import SessionLocal
from ..models import GenerationTask, Lesson, OpsAction
from .actions import mark_failed, mark_reviewing

_SCRIPT_STAGES = (400, 401, 402, 403, 404)  # script_runner.fail_stage 使用的工序号段

_FEEDBACK_SUFFIX = ("\n（硬约束：本次为运营洞察触发的整本重生成，只修改目标角色的内容；"
                    "其余角色、结局走向与史实结论必须保持不变）")


def _stage_error(s: Session, lesson_id: str) -> str:
    row = (s.query(GenerationTask)
           .filter(GenerationTask.lesson_id == lesson_id,
                   GenerationTask.stage.in_(_SCRIPT_STAGES),
                   GenerationTask.status == "failed")
           .order_by(GenerationTask.finished_at.desc())
           .first())
    return (row.error if row is not None and row.error else "") or "剧本管线失败（未知原因）"


def _stage404_status(s: Session, lesson_id: str) -> str:
    row = (s.query(GenerationTask.status)
           .filter(GenerationTask.lesson_id == lesson_id, GenerationTask.stage == 404)
           .one_or_none())
    return row[0] if row else ""


def run_action_pipeline(action_id: int) -> None:
    """独立会话跑管线：成功落草稿 → reviewing；失败重试 1 次 → failed + error（design D7）"""
    if settings.db_driver == "cloudbase":
        _run_action_pipeline_cb(action_id)
        return
    with SessionLocal() as s:
        action = s.get(OpsAction, action_id)
        if action is None or action.status != "generating":
            return  # 已被放弃/重试/自愈处理
        lesson_id = action.lesson_id
        brief = action.revision_brief
        feedback = f"{brief}{_FEEDBACK_SUFFIX}"
    ok, err = False, ""
    for attempt in range(2):  # 自动重试 1 次
        try:
            from ..pipeline.script_runner import run_script_pipeline
            # patch 模式：以当前正式剧本为基底局部调整（与工作台 review_regenerate patch 一致），
            # 避免 rewrite 整篇重写导致其他角色内容漂移；无基底时 script_runner 自动降级 rewrite
            run_script_pipeline(lesson_id, feedback=feedback, reuse_candidates=True, mode="patch")
        except Exception as e:  # noqa: BLE001  管线抛异常也按失败计
            err = f"管线异常: {e}"
            continue
        with SessionLocal() as s:
            lesson = s.get(Lesson, lesson_id)
            status = (lesson.script_status or "") if lesson is not None else ""
            if status == "pending_review":
                ok = True
            elif status == "approved":
                # approved 正式版保持可见（decide_submit_draft：状态列不动、新草稿入审核队列）——
                # 404 done 即整本重生成成功。此前漏判此分支把成功重生成误标
                # 「剧本管线失败（未知原因）」（2026-12-06 赤壁之战实测）
                if _stage404_status(s, lesson_id) == "done":
                    ok = True
                else:
                    err = _stage_error(s, lesson_id)
            elif status == "failed":
                err = _stage_error(s, lesson_id)
            else:
                err = err or "管线未产出草稿（素材或状态不满足）"
        if ok:
            break
    with SessionLocal() as s:
        action = s.get(OpsAction, action_id)
        if action is None:
            return
        if ok and action.status == "generating":
            mark_reviewing(s, action)
        elif action.status == "generating":
            mark_failed(s, action, err)


def _run_action_pipeline_cb(action_id: int) -> None:
    """cloudbase 轨：任务/课件状态走 REST，管线本体复用（pipeline.store 已驱动无关）。"""
    from ..storage_cb import ops as cb_ops
    action = cb_ops.get_action(action_id)
    if action is None or action["status"] != "generating":
        return  # 已被放弃/重试/自愈处理
    lesson_id = action["lesson_id"]
    feedback = f"{action['revision_brief']}{_FEEDBACK_SUFFIX}"
    ok, err = False, ""
    for attempt in range(2):  # 自动重试 1 次
        try:
            from ..pipeline.script_runner import run_script_pipeline
            # patch 模式：以当前正式剧本为基底局部调整（与工作台 review_regenerate patch 一致），
            # 避免 rewrite 整篇重写导致其他角色内容漂移；无基底时 script_runner 自动降级 rewrite
            run_script_pipeline(lesson_id, feedback=feedback, reuse_candidates=True, mode="patch")
        except Exception as e:  # noqa: BLE001  管线抛异常也按失败计
            err = f"管线异常: {e}"
            continue
        status = cb_ops.lesson_script_status(lesson_id)
        if status == "pending_review":
            ok = True
        elif status == "approved":
            # 同 SQLA 轨：approved 正式版状态列不动、草稿入审核队列，404 done 即成功
            if cb_ops.stage404_status(lesson_id) == "done":
                ok = True
            else:
                err = cb_ops.stage_error(lesson_id)
        elif status == "failed":
            err = cb_ops.stage_error(lesson_id)
        else:
            err = err or "管线未产出草稿（素材或状态不满足）"
        if ok:
            break
    # mark_* 内部条件更新（status=eq.generating），天然幂等且防放弃后误转
    if ok:
        cb_ops.mark_reviewing(action_id)
    else:
        cb_ops.mark_failed(action_id, err)
