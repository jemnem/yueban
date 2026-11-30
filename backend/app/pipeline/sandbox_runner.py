"""沙盘生成流水线（spec: sandbox-content）：S1 决策点抽取 → S2 态势与分支 → S3 复盘与适宜性审核 → 落库
代码守卫贯穿（溯源剔除/正史路径回归/结局覆盖），任一 fail closed 保留已完成阶段产物。
"""
import json
from datetime import datetime, timezone
from pathlib import Path as _P

from sqlalchemy import select

from ..agents import roles
from ..db import SessionLocal
from ..models import GenerationTask, Lesson, Source
from . import sandbox_checks as sc

STAGES = {101: "决策点抽取", 102: "分支推演", 103: "复盘与审核", 104: "落库"}
_LAYOUT_X = [220, 480, 740, 1000, 1140]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _stage(s, lesson_id: str, stage: int):
    t = s.scalar(select(GenerationTask).where(GenerationTask.lesson_id == lesson_id, GenerationTask.stage == stage))
    if not t:
        t = GenerationTask(lesson_id=lesson_id, stage=stage)
        s.add(t)
    return t


def _set(s, t, status: str, output=None, error: str = "") -> None:
    t.status = status
    if output is not None:
        t.output_json = output
    t.error = error[:500]
    t.finished_at = _now()
    s.commit()


def _fail(s, lesson_id: str, stage: int, err: str):
    t = _stage(s, lesson_id, stage)
    _set(s, t, "failed", error=err)
    from .product_gate import fail_pending_reservation

    lesson = s.get(Lesson, lesson_id)
    if lesson.sandbox_status == "approved":
        # 已通过产物重生成失败：正式版继续可见，只结束预约占位
        fail_pending_reservation(s, lesson_id, "sandbox", err)
    else:
        lesson.sandbox_status = "failed"
    s.commit()


def fail_sandbox(lesson_id: str, err: str) -> None:
    """顶层兜底：流水线任何未捕获异常都标记失败（API 后台任务调用）"""
    with SessionLocal() as s:
        _fail(s, lesson_id, 0, f"流水线异常: {err[:400]}")


def run_sandbox_pipeline(lesson_id: str, feedback: str = "", mode: str = "rewrite",
                         base: dict | None = None) -> None:
    """mode=patch 时以 base（当前沙盘）为基底，只改提示词点名的部分；
    feedback 作为全局修改指令传给 S1/S2/S3。"""
    current = base if mode == "patch" and isinstance(base, dict) and base else None
    with SessionLocal() as s:
        lesson = s.get(Lesson, lesson_id)
        if not lesson:  # 四产物平级：沙盘数据只依赖素材池，不依赖导读
            return
        topic = lesson.topic
        rows = s.scalars(select(Source).where(Source.lesson_id == lesson_id, Source.excluded.is_(False))).all()
        sources = [{"id": r.id, "title": r.title, "author": r.author, "excerpt": r.excerpt,
                    "voteup": r.voteup, "authority_level": r.authority_level, "url": r.url} for r in rows]
        course = {"name": topic, "outline": [], "era": None}
        if lesson.content_json:
            course["outline"] = []  # 沙盘以素材为准，课标仅用于 theme 选择
    if len(sources) < 5:
        with SessionLocal() as s:
            _fail(s, lesson_id, 101, f"素材不足（{len(sources)} < 5），请先完善课件素材")
        return

    # S1 决策点抽取 + 溯源守卫（fail closed：不足不重试，素材本身不足）
    with SessionLocal() as s:
        t = _stage(s, lesson_id, 101)
        _set(s, t, "running")
    try:
        nodes = roles.extract_decision_points(course, sources, teacher_note=feedback,
                                              current=current)["nodes"]
    except Exception as e:  # noqa: BLE001
        with SessionLocal() as s:
            _fail(s, lesson_id, 101, f"决策点抽取失败: {e}")
        return
    nodes, drop_reasons = sc.audit_nodes(nodes, sources)
    if len(nodes) < 3 or any(len(n["opts"]) < 2 for n in nodes):
        with SessionLocal() as s:
            _fail(s, lesson_id, 101, f"合格关口不足（关口 {len(nodes)}，需 3-4 且每关 >=2 个有据选项）: {drop_reasons[:4]}")
        return
    with SessionLocal() as s:
        _set(s, _stage(s, lesson_id, 101), "done", output={"nodes": len(nodes), "dropped": drop_reasons[:6]})

    # S2 态势与分支（含正史路径回归：带数值反馈重问 2 次，仍失败则代码自动校准兜底）
    sit = None
    issues: list[str] = []
    for attempt in range(3):
        with SessionLocal() as s:
            _set(s, _stage(s, lesson_id, 102), "running")
        try:
            sit = roles.plan_situation(course, nodes, sources, feedback=issues or None,
                                       teacher_note=feedback, current=current)
        except Exception as e:  # noqa: BLE001
            with SessionLocal() as s:
                _fail(s, lesson_id, 102, f"分支推演失败: {e}")
            return
        bars = sit.get("bars") or []
        endings = sit.get("endings") or []
        issues = sc.check_endings(endings, [b["id"] for b in bars])
        # deltas 回填到选项 + 非法 delta 剔除
        deltas, scenes, ends = sit.get("deltas") or {}, sit.get("scenes") or {}, sit.get("ends") or {}
        bar_ids = {b["id"] for b in bars}
        for node in nodes:
            for i, o in enumerate(node["opts"]):
                key = f"{node['id']}:{i}"
                d = deltas.get(key) or {}
                o["deltas"] = {k: int(v) for k, v in d.items() if k in bar_ids and isinstance(v, (int, float))}
                o["scene"] = str(scenes.get(key) or "")[:20]
                if key in ends:
                    o["end"] = ends[key]
                if o.get("end") and o["end"] not in {e["id"] for e in endings}:
                    o.pop("end")
        if not issues:
            ok, why = sc.check_hist_path(nodes, bars, endings)
            if ok:
                break
            # 反馈带实测数值与目标 rule，让 Agent 有据可调
            real = next((e for e in endings if e.get("real")), None)
            vals = sc.walk_hist_path(nodes, bars)
            issues = [f"正史路径各指标合计 {json.dumps(vals, ensure_ascii=False)}；"
                      f"真实历史结局「{real.get('title')}」rule={real.get('rule')}；"
                      f"请调整各正史选项的 deltas，使合计命中该 rule（保留其余结局可达）"]
        issues = issues[:4]
    calib_notes: list[str] = []
    if issues:  # 三次尝试均未命中 → 代码自动校准兜底
        calib_notes = sc.calibrate_to_real(nodes, bars, endings)
        ok, why = sc.check_hist_path(nodes, bars, endings)
        if not ok:
            with SessionLocal() as s:
                _fail(s, lesson_id, 102, f"正史路径校验未通过（已重试+自动校准）: {why}")
            return
    with SessionLocal() as s:
        _set(s, _stage(s, lesson_id, 102), "done", output={"bars": len(bars), "endings": len(endings), "calibrated": bool(calib_notes)})

    # S3 复盘问题 + 适宜性审核（复用闸门，payload 换沙盘文本）
    with SessionLocal() as s:
        _set(s, _stage(s, lesson_id, 103), "running")
    try:
        review = roles.generate_sandbox_review(course, nodes, endings, teacher_note=feedback)
        _sandbox_suitability(nodes, endings, review)
    except roles.ReviewRejected as e:
        with SessionLocal() as s:
            _fail(s, lesson_id, 103, f"适宜性审核未通过: {e.issues}")
        return
    except Exception as e:  # noqa: BLE001
        with SessionLocal() as s:
            _fail(s, lesson_id, 103, f"复盘/审核失败: {e}")
        return
    with SessionLocal() as s:
        _set(s, _stage(s, lesson_id, 103), "done", output={"review": review})

    # S4 落库：组装 sandbox_json（theme 沿用课件 content 的主题）；全程保护，绝不静默挂死
    try:
        with SessionLocal() as s:
            _set(s, _stage(s, lesson_id, 104), "running")
            lesson = s.get(Lesson, lesson_id)
            theme = (lesson.content_json or {}).get("theme") or "default"
            real_end = sc.walk_hist_path(nodes, bars)
            real = next((e for e in endings if e.get("real")), endings[-1])
            # 节点坐标自动布局（数据可缺省）：按 stage 均分单行排布
            for i, node in enumerate(nodes):
                node.setdefault("x", _LAYOUT_X[min(i, len(_LAYOUT_X) - 1)])
                node.setdefault("y", 260)
                node.setdefault("stage", i + 1)
                node["id"] = f"N{node['stage']}"
                # 印章兜底：Agent 未产 seal 时取势力名/关口名首字
                node.setdefault("seal", (node.get("ownerName") or node.get("title") or "关")[:1])
            if "time" in real_end:
                real_end["time"] = 100
            sandbox = {
                "meta": {"title": f"{topic} · 沙盘演练", "era": str(sit.get("era") or "")},
                "palette": {f["id"]: f["color"] for f in (sit.get("factions") or [])},
                "timeLabels": (sit.get("timeLabels") or ["", "", "", ""])[:4],
                "intro": str(sit.get("intro") or "")[:60],
                "bars": [{"id": b["id"], "name": b["name"], "v": b["v"], "color": b.get("color", "#6b6257")} for b in bars],
                "realEnd": real_end,
                "realEndingId": real["id"],
                "nodes": nodes,
                "endings": [{"id": e["id"], "title": e["title"], "sub": e.get("sub", ""), "tone": e.get("tone", ""),
                             "rule": e.get("rule", "always"), "real": bool(e.get("real"))} for e in endings],
                "review": review,
                "theme": theme,
                # 审核人只看真实内容问题（选项被剔除的原因）；自动校准是内部技术细节，单独留存
                "review_marks": drop_reasons[:4],
                "calib_notes": calib_notes,
            }
            # spec: product-review-gate——产物落草稿，正式列由审核 approve 写入
            from .product_gate import submit_draft
            if submit_draft(s, lesson, "sandbox", sandbox) is None:
                drop_reasons[:4] and drop_reasons.append("已有在途待审草稿，本次产物未入队")
            lesson.updated_at = _now()
            _set(s, _stage(s, lesson_id, 104), "done", output={"marks": drop_reasons[:4] + calib_notes})
            s.commit()
    except Exception as e:  # noqa: BLE001  落库失败 fail closed，绝不留下 generating 卡死
        with SessionLocal() as s:
            _fail(s, lesson_id, 104, f"落库失败: {e}")
        return


def _sandbox_suitability(nodes: list[dict], endings: list[dict], review: list[str]) -> None:
    """沙盘文本并入适宜性闸门：复用 roles.suitability_check 的 prompt 结构，payload 换沙盘内容。"""
    payload = json.dumps({"nodes": nodes, "endings": endings, "review": review}, ensure_ascii=False)[:3500]
    r = roles._json(
        "sandbox_suitability",
        f"审核以下面向学习者的历史沙盘推演内容，只拦截**硬性**问题：美化侵略、违背公序良俗、"
        f"与公认史实或主流史学共识相悖的政治性评价、侮辱性表述。沙盘是反事实推演游戏，标注为「推演·非史实」"
        f"的内容本身不属于问题；只拦内容硬伤。\n内容：{payload}\n"
        f'只输出 JSON：{{"verdict": "pass|reject", "issues": ["..."]}}',
        spec={"verdict": str},
        system="你是历史教学审读员。你是底线闸门，不是润色编辑：只有硬性问题才 reject。",
    )
    if r.get("verdict") == "reject":
        raise roles.ReviewRejected("沙盘适宜性审核", r.get("issues") or ["未说明"])
    if r.get("verdict") not in ("pass", "reject"):
        raise roles.ReviewRejected("沙盘适宜性审核", ["审核输出不可判定（fail closed）"])
