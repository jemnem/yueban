"""采纳动作链（ops-mvp1，design D7）：状态机 generating→reviewing→published→done_* / failed / abandoned。"""
from datetime import timedelta

from sqlalchemy.orm import Session

from ..models import OpsAction, OpsInsight, utcnow


def start_action(s: Session, insight: OpsInsight) -> OpsAction:
    """采纳落库（本地秒回）：创建 generating 任务并置洞察 adopted；重生成由 BackgroundTasks 跑。"""
    brief = ((insight.llm_card or {}).get("revision_brief") or "").strip()
    ev = insight.evidence or {}
    action = OpsAction(
        insight_id=insight.id,
        lesson_id=insight.lesson_id,
        character_id=insight.character_id,
        product="script",
        revision_brief=brief,
        status="generating",
        baseline_rate=float(ev.get("char_rate") or 0.0),  # 采纳时角色完局率快照（回执基线）
    )
    s.add(action)
    insight.status = "adopted"
    insight.updated_at = utcnow()
    s.commit()
    s.refresh(action)
    return action


def on_script_approved(s: Session, lesson_id: str) -> None:
    """上架钩子（产物页 approve 落库成功后调用；找不到对应任务时静默返回）"""
    action = (s.query(OpsAction)
              .join(OpsInsight, OpsAction.insight_id == OpsInsight.id)
              .filter(OpsAction.lesson_id == lesson_id,
                      OpsAction.product == "script",
                      OpsAction.status.in_(("generating", "reviewing", "failed")))
              .order_by(OpsAction.created_at.desc())
              .first())
    if action is None:
        return
    now = utcnow()
    action.status = "published"
    action.published_at = now
    action.verify_at = now + timedelta(days=14)  # 回看窗口 14 天
    action.error = ""
    action.updated_at = now
    s.commit()


def on_script_rejected(s: Session, lesson_id: str) -> None:
    """产物页打回：累加 review_round（>2 → failed），意见回喂由产物页既有逻辑承担"""
    action = (s.query(OpsAction)
              .filter(OpsAction.lesson_id == lesson_id,
                      OpsAction.product == "script",
                      OpsAction.status == "reviewing")
              .order_by(OpsAction.created_at.desc())
              .first())
    if action is None:
        return
    action.review_round += 1
    action.updated_at = utcnow()
    if action.review_round > 2:
        action.status = "failed"
        action.error = f"审核打回 {action.review_round} 轮，超出上限，请人工处理"
    s.commit()


def mark_reviewing(s: Session, action: OpsAction) -> None:
    """管线成功落草稿后调用：进入审核中"""
    action.status = "reviewing"
    action.error = ""
    action.updated_at = utcnow()
    s.commit()


def mark_failed(s: Session, action: OpsAction, error: str) -> None:
    action.status = "failed"
    action.error = error[:2000]
    action.updated_at = utcnow()
    s.commit()


def abandon(s: Session, action: OpsAction) -> None:
    """放弃：任务置 abandoned，洞察回到 pending（可再次采纳）。
    洞察可能已被新一轮运行归档（无自动去重，adopted 卡也会被归档让位）：
    若已有更新的活跃卡占位（部分唯一索引每键仅一张活跃卡），旧卡保持 archived
    （仍可删除，不产生孤儿）；否则回 pending。"""
    action.status = "abandoned"
    action.updated_at = utcnow()
    insight = s.get(OpsInsight, action.insight_id)
    if insight is not None and insight.status in ("adopted", "archived"):
        occupied = (s.query(OpsInsight.id)
                    .filter(OpsInsight.rule_key == insight.rule_key,
                            OpsInsight.lesson_id == insight.lesson_id,
                            OpsInsight.character_id == insight.character_id,
                            OpsInsight.status.in_(("pending", "adopted")),
                            OpsInsight.id != insight.id)
                    .first())
        if occupied is None:
            insight.status = "pending"
            insight.updated_at = utcnow()
    s.commit()
