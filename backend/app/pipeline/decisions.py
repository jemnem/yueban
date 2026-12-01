"""双轨共用的纯决策/派生函数：SQLAlchemy 轨与 CloudBase REST 轨的唯一语义来源。

规则（防口径漂移）：
- 这里只做判断与派生计算，绝不触碰 IO（SessionLocal / storage_cb.client）；
- 两轨适配层负责「取数 → 调这里的函数 → 按返回的动作执行写入」；
- 两轨语义出现分叉时，先修这里，再由 schema parity 测试兜底。
"""
import hashlib

from ..constants import FACT_DIMS

# submit_draft 决策动作
ACTION_FULFILL = "fulfill"  # 预约草稿履约：填充已有空草稿（draft_json=NULL）
ACTION_REJECT = "reject"    # 互斥放弃：已有带内容的 pending_review 草稿
ACTION_INSERT = "insert"    # 无在途草稿 → 新建


def decide_submit_draft(cur_status: str, has_draft: bool, draft_is_empty: bool) -> tuple[str, bool]:
    """草稿闸门决策（管线完成收尾）。返回 (动作, 是否需把产物状态列置为 pending_review)。

    - 预约草稿（"approved 产物发起重生成"预先创建的空草稿）→ 履约填充，正式列不动；
    - 已有完整在途草稿 → 互斥放弃（但产物状态须落回 pending_review，防抢占后卡死 generating）；
    - 无在途草稿 → 新建；
    - approved 的正式版保持对用户可见，状态列一律不动。
    """
    if has_draft and draft_is_empty:
        return ACTION_FULFILL, cur_status != "approved"
    if has_draft:
        return ACTION_REJECT, cur_status not in ("approved", "pending_review")
    return ACTION_INSERT, cur_status != "approved"


def material_rev_of(ids, facts_rev: str) -> str:
    """素材底座版本号：未剔除素材 id 集合 + 事实基座哈希（素材或事实变化都会变）。

    无事实基座时保持旧口径（兼容迁移前的已通过产物，避免一次性全员误判失配）。
    """
    payload = ",".join(map(str, ids)) + (f"|{facts_rev}" if facts_rev else "")
    return "v" + hashlib.sha1(payload.encode()).hexdigest()[:6]


def build_facts_summary(facts_dims_raw: list, live_ids: set, facts_rev: str) -> dict:
    """工作台事实摘要（纯函数）：7 维计数、核对数、缺口维度 + 可溯源事实清单。

    facts_dims_raw: lesson.facts_json["dims"]；live_ids: 未剔除素材 id 集合。
    不可溯源（文本为空或 refs 全失效）的事实不对外展示、不计入维度——
    它们仍保留在 facts_json 里供重抽/修复，但不能让老师误以为该维已有可用事实。
    """
    by_dim = {d.get("dim"): d for d in facts_dims_raw or [] if isinstance(d, dict)}
    dims, gaps = [], []
    total = checked = 0
    for dim in FACT_DIMS:
        rows = []
        raw_facts = (by_dim.get(dim) or {}).get("facts") or []
        for f in raw_facts:
            text = str(f.get("text") or "").strip()
            refs = [r for r in (f.get("refs") or []) if r in live_ids]
            if not text or not refs:
                continue
            rows.append({"text": text, "track": f.get("track") or "", "refs": refs, "checked": True})
        total += len(rows)
        checked += len(rows)
        if not rows:
            gaps.append(dim)
        dims.append({"dim": dim, "count": len(rows), "status": "ok" if rows else "missing",
                     "facts": rows})
    return {"dims": dims, "total": total, "checked": checked, "gaps": gaps,
            "rev": facts_rev or "", "has_facts": total > 0, "degraded": False}
