"""剧本杀生成流水线（spec: script-content）：S1 角色挖掘 → S2 角色卡与幕次 → S3 分支与结局
→ S4 强化适宜性审核 → 落库（pending_review，人工审核闸门后才 ready）。
沿用 sandbox_runner 模式：分段单会话保护、fail closed 保留已完成阶段产物、顶层兜底。
正史路径校准复用 sandbox_checks 机制（指标 fate：个人命运值，起点 50）。
"""
import json
from datetime import datetime, timezone

from sqlalchemy import select

from ..agents import roles
from ..db import SessionLocal
from ..models import GenerationTask, Lesson, Source
from . import script_checks as kc

STAGES = {400: "角色挖掘", 401: "角色卡与幕次", 402: "分支与结局", 403: "适宜性审核", 404: "落库"}


def _content_from_dims(dims: list[dict]) -> dict:
    """把四维事实（extract_facts 输出）拼成 project_timeline 认识的 content 形状。
    用于无导读时从素材直接投影幕次锚点（四产物平级，不依赖导读）。"""
    return {"sections": [{
        "dim": d.get("dim"),
        "fact": [{"text": f.get("text", ""), "sources": f.get("source_idx") or []}
                 for f in d.get("facts") or []],
    } for d in dims]}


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
    if lesson.script_status == "approved":
        # 已通过产物重生成失败：正式版继续可见，只结束预约占位
        fail_pending_reservation(s, lesson_id, "script", err)
    else:
        lesson.script_status = "failed"
    s.commit()


def fail_script(lesson_id: str, err: str) -> None:
    """顶层兜底：流水线任何未捕获异常都标记失败（API 后台任务调用）。
    注意标 400 段（标 0 会与课件流水线 stage 0 撞唯一约束且 400 反而卡 running）。"""
    import logging
    logging.getLogger("pipeline.script").exception("script 流水线异常 lesson=%s: %s", lesson_id, err)
    with SessionLocal() as s:
        _fail(s, lesson_id, 400, f"流水线异常: {err[:400]}")


def exclude_flagged_candidates(cands: list[dict], feedback: str | None) -> tuple[list[dict], list[str]]:
    """审核意见的确定性整改（spec: product-review-gate）：驳回意见点名了角色时从候选池剔除——
    不依赖 LLM 对提示词的服从度。剔除理由随 drop_reasons 留档。
    匹配规则（双向、含核心名）：候选名可能带注记（如"张巡妾室（姓名未载）"），
    按括号前核心名做 `core in feedback` 或 `feedback 中的短名 in name` 双向匹配；
    角色 id（如 c3）意见包含该字样即命中。"""
    if not feedback:
        return cands, []
    core = lambda n: (n or "").strip().split("（")[0].split("(")[0].strip()
    kept: list[dict] = []
    dropped_names: list[str] = []
    for c in cands:
        name = (c.get("name") or "").strip()
        cid = (c.get("id") or "").strip()
        core_name = core(name)
        flagged = (
            (len(name) >= 2 and name in feedback)
            or (len(core_name) >= 2 and core_name in feedback)
            or (len(cid) >= 2 and cid in feedback)
        )
        if flagged:
            dropped_names.append(name or cid)
        else:
            kept.append(c)
    reasons = [f"审核意见要求删除角色: {n}" for n in dropped_names]
    return kept, reasons


def run_script_pipeline(lesson_id: str, feedback: str | None = None, reuse_candidates: bool = False,
                        mode: str = "rewrite", base_script: dict | None = None) -> None:
    """feedback：人工审核意见，作为全局约束传给 S1/S2/S3；
    reuse_candidates：重跑时跳过 S1（复用已核验候选）；
    mode=patch 时以 base_script 为基底做局部调整，rewrite 为整篇重写。"""
    with SessionLocal() as s:
        lesson = s.get(Lesson, lesson_id)
        if not lesson:  # 四产物平级：剧本杀只要求素材就绪；有导读时额外复用它的事实/知识图谱
            return
        if mode == "patch" and not isinstance(base_script, dict):
            base_script = lesson.script_json if isinstance(lesson.script_json, dict) else None
        if mode == "patch" and not base_script:
            mode = "rewrite"  # 无基底时降级，提示词仍全局生效
        topic = lesson.topic
        content = lesson.content_json or {}

    # 素材快照（权威优先，与沙盘一致）
    with SessionLocal() as s:
        rows = s.scalars(select(Source).where(Source.lesson_id == lesson_id, Source.excluded.is_(False))).all()
        sources = sorted(
            [{"id": r.id, "title": r.title, "author": r.author, "excerpt": r.excerpt,
              "voteup": r.voteup, "authority_level": r.authority_level, "url": r.url} for r in rows],
            key=lambda x: (x["authority_level"] >= 3, x["voteup"]), reverse=True,
        )
    if len(sources) < 5:
        with SessionLocal() as s:
            _fail(s, lesson_id, 400, f"素材不足（{len(sources)} < 5），请先完善课件素材")
        return

    course = {"name": topic, "outline": [], "era": None}
    # 幕次年份锚点：优先复用导读已核验的事实；无导读时直接从素材抽四维事实再投影
    timeline = kc.project_timeline(content)
    if not timeline:
        try:
            dims = roles.extract_facts(course, sources)["dims"]
            timeline = kc.project_timeline(_content_from_dims(dims))
        except Exception:  # noqa: BLE001  抽取失败按"缺锚点"处理（下方 fail closed）
            timeline = []
    if not timeline:
        with SessionLocal() as s:
            _fail(s, lesson_id, 400, "素材缺少年份事实，无法锚定幕次（请先补充含年份的素材）")
        return

    # 审核意见的确定性整改（spec: product-review-gate）：驳回意见点名了角色（按名字/角色 id 匹配）
    # 时直接从候选池剔除——不依赖 LLM 对提示词的服从度。剔除后不足 3 人则 fail closed。
    def _exclude_flagged(cands: list[dict]) -> tuple[list[dict], list[str]]:
        return exclude_flagged_candidates(cands, feedback)

    # S1 角色挖掘（复用已核验候选时跳过）
    drop_reasons: list[str] = []
    chars = None
    if reuse_candidates:
        with SessionLocal() as s:
            out = s.scalar(select(GenerationTask).where(
                GenerationTask.lesson_id == lesson_id, GenerationTask.stage == 400))
            chars = (out.output_json or {}).get("candidates") if out else None
        if chars is not None:
            chars, excl = _exclude_flagged(chars)
            drop_reasons.extend(excl)
            if len(chars) < 3:
                with SessionLocal() as s:
                    _fail(s, lesson_id, 400, f"按审核意见剔除角色后，可用角色不足（{len(chars)} 位，至少需要 3 位）。"
                                             f"请补充角色素材后重试。剔除原因：{'；'.join(excl[:4])}")
                return
    if not chars:
        with SessionLocal() as s:
            _set(s, _stage(s, lesson_id, 400), "running")
        try:
            facts = "\n".join(f.get("text", "") for sec in content.get("sections") or [] for f in sec.get("fact") or [])
            cands = roles.script_dig_minor_figures(course, sources, kg=content.get("kg"), facts=facts,
                                                  feedback=feedback)["candidates"]
        except Exception as e:  # noqa: BLE001
            with SessionLocal() as s:
                _fail(s, lesson_id, 400, f"角色挖掘失败: {e}")
            return
        # LLM 可能回字符串序号（真实运行实测），归一为 int 再进入判别/守卫
        for c in cands:
            idxs = c.get("source_idx") or []
            c["source_idx"] = [int(i) for i in idxs if str(i).lstrip("-").isdigit()]
        verdicts = roles.script_verify_figures(cands, sources)
        chars, drop_reasons = kc.audit_candidates(cands, verdicts, len(sources))
        if len(chars) < 3:
            with SessionLocal() as s:
                _fail(s, lesson_id, 400, f"可用角色不足（{len(chars)} 位，至少需要 3 位），素材存在缺口；"
                                         f"请补充角色素材后重试。剔除原因：{'；'.join(drop_reasons[:4])}")
            return
        with SessionLocal() as s:
            _set(s, _stage(s, lesson_id, 400), "done",
                 output={"candidates": chars, "dropped": drop_reasons[:6]})

    # S2 角色卡与幕次（锚定 timeline 投影；审核打回的 feedback 回喂此处）
    with SessionLocal() as s:
        _set(s, _stage(s, lesson_id, 401), "running")
    try:
        plan = roles.script_plan_acts(course, timeline, chars, sources, feedback=feedback,
                                      current=base_script if mode == "patch" else None)
    except Exception as e:  # noqa: BLE001
        with SessionLocal() as s:
            _fail(s, lesson_id, 401, f"角色卡与幕次规划失败: {e}")
        return
    characters = plan["characters"] or chars  # LLM 完善失败回退到已核验候选
    acts = plan["acts"]
    kc.ensure_act_ids(acts)  # 落库前补幕稳定节点 id（goto 锚点，spec: add-script-branch-canvas）
    char_ids = [str(c.get("id") or "") for c in characters if c.get("id")]
    names = {str(c.get("id")): str(c.get("name") or c.get("id")) for c in characters if c.get("id")}
    plan_issues = kc.check_lines(acts, char_ids, names) + kc.check_choice_structure(acts)
    if plan_issues:  # 结构不合格：带反馈重问一次（缺史料选项会在 S3 正史路径回归时崩）
        try:
            plan = roles.script_plan_acts(course, timeline, chars, sources, feedback=plan_issues[:6],
                                          current=base_script if mode == "patch" else None)
        except Exception as e:  # noqa: BLE001
            with SessionLocal() as s:
                _fail(s, lesson_id, 401, f"角色卡与幕次规划失败: {e}")
            return
        characters = plan["characters"] or chars
        acts = plan["acts"]
        kc.ensure_act_ids(acts)
        char_ids = [str(c.get("id") or "") for c in characters if c.get("id")]
        names = {str(c.get("id")): str(c.get("name") or c.get("id")) for c in characters if c.get("id")}
        plan_issues = kc.check_lines(acts, char_ids, names) + kc.check_choice_structure(acts)
    if plan_issues:
        with SessionLocal() as s:
            _fail(s, lesson_id, 401, "剧本结构需要调整：" + "；".join(plan_issues[:4]))
        return
    with SessionLocal() as s:
        _set(s, _stage(s, lesson_id, 401), "done", output={"characters": len(characters), "acts": len(acts)})

    # S3 分支与结局（正史路径：反馈重问 1 次 → 代码自动校准兜底，机制同 sandbox）
    endings: list[dict] = []
    branches: dict = {}
    issues: list[str] = []
    for attempt in range(2):
        with SessionLocal() as s:
            _set(s, _stage(s, lesson_id, 402), "running")
        try:
            br = roles.script_branch_endings(course, characters, acts, sources, feedback=issues or None,
                                            user_note=feedback,
                                            current=base_script if mode == "patch" else None)
        except Exception as e:  # noqa: BLE001
            with SessionLocal() as s:
                _fail(s, lesson_id, 402, f"分支与结局生成失败: {e}")
            return
        endings = br.get("endings") or []
        branches = br.get("branches") or {}
        if not isinstance(branches, dict):
            branches = {}
        kc.apply_deltas(acts, br.get("deltas") or {})
        kc.apply_gotos(acts, br.get("gotos") or {}, endings)  # 退出型推演选项提前终局边（白名单回填）
        kc.fill_missing_branches(acts, branches, endings)  # 漏写的演变文案按选项语义补全，不阻断落库
        issues = kc.check_endings_by_char(endings, char_ids)
        if not issues:
            ok, why = kc.check_real_path(acts, endings)
            if ok:
                break
            issues = [f"正史路径（某角色全选史料选项）未命中其 real 结局: {why}；"
                      f"请调整该角色各史料选项的 deltas 使合计命中该区间（保留其余结局可达）"]
        issues = issues[:4]
    calib_notes: list[str] = []
    if issues:  # 两次尝试未命中 → 代码自动校准兜底
        calib_notes = kc.calibrate_to_real(acts, endings)
        ok, why = kc.check_real_path(acts, endings)
        if not ok:
            with SessionLocal() as s:
                _fail(s, lesson_id, 402, f"正史路径校验未通过（已重试+自动校准）: {why}")
            return
    with SessionLocal() as s:
        _set(s, _stage(s, lesson_id, 402), "done",
             output={"branches": len(branches), "endings": len(endings), "calibrated": bool(calib_notes)})

    # S4 强化适宜性审核（带反馈重问 1 次）
    # 被拒的稿子不再 fail-closed（用户决策 2026-11-28）：带 AI 审核意见落库 pending_review，
    # 由老师在编辑器里修改定夺（pending_review 学生不可见，对学生仍是 fail-closed；
    # 重复重跑同类题材只会反复被拒 + 烧 LLM 预算）
    script = {"meta": plan["meta"], "timeline": timeline, "characters": characters,
              "acts": acts, "branches": branches, "endings": endings}
    gate_issues: list[str] = []
    verdict = "pass"
    with SessionLocal() as s:
        _set(s, _stage(s, lesson_id, 403), "running")
    try:
        roles.script_suitability(script)
    except roles.ReviewRejected as e:
        try:
            roles.script_suitability(script, feedback=e.issues)  # 带反馈重问 1 次
        except roles.ReviewRejected as e2:
            # 二次拒绝 → 不再 fail（用户决策 2026-11-28）：带 AI 审核意见落库，老师人工定夺
            verdict = "human_review"
            gate_issues = [f"{e2.gate}: {i}" for i in e2.issues][:8]
        except Exception as ee:  # noqa: BLE001  审核端点异常仍 fail closed
            with SessionLocal() as s:
                _fail(s, lesson_id, 403, f"适宜性审核失败: {ee}")
            return
    except Exception as e:  # noqa: BLE001
        with SessionLocal() as s:
            _fail(s, lesson_id, 403, f"适宜性审核失败: {e}")
        return
    with SessionLocal() as s:
        _set(s, _stage(s, lesson_id, 403), "done",
             output={"verdict": verdict, **({"issues": gate_issues} if gate_issues else {})})

    # 落库：结构守卫 → 自愈（确定性截断 + 带反馈重问 S3 一次）→ 仍不过才 fail closed
    healed: list[str] = []
    try:
        with SessionLocal() as s:
            _set(s, _stage(s, lesson_id, 404), "running")
            lesson = s.get(Lesson, lesson_id)
            issues = kc.check_script(script, timeline, len(sources))
            if issues:
                kc.clamp_choices(script["acts"])  # 确定性归一：推演选项 ≤2
                issues = kc.check_script(script, timeline, len(sources))
                if issues:
                    healed.append(f"结构守卫自愈: {'；'.join(issues[:4])}")
                    br = roles.script_branch_endings(course, characters, script["acts"], sources,
                                                    feedback=issues, user_note=feedback,
                                                    current=base_script if mode == "patch" else None)
                    script["endings"] = br.get("endings") or []
                    script["branches"] = br.get("branches") or {}
                    if not isinstance(script["branches"], dict):
                        script["branches"] = {}
                    kc.apply_deltas(script["acts"], br.get("deltas") or {})
                    kc.apply_gotos(script["acts"], br.get("gotos") or {}, script["endings"])
                    kc.fill_missing_branches(script["acts"], script["branches"], script["endings"])
                    kc.clamp_choices(script["acts"])
                    issues = kc.check_script(script, timeline, len(sources))
                    if not issues:
                        ok, why = kc.check_real_path(script["acts"], script["endings"])
                        if not ok:
                            kc.calibrate_to_real(script["acts"], script["endings"])
                            ok, why = kc.check_real_path(script["acts"], script["endings"])
                        if not ok:
                            issues = [f"正史路径校验未通过: {why}"]
            if issues:
                raise ValueError("结构守卫未通过: " + "；".join(issues[:6]))
            script["review_marks"] = drop_reasons[:4] + calib_notes + healed
            if gate_issues:
                script["gate_issues"] = gate_issues  # AI 适宜性审核意见：编辑器醒目展示，老师人工定夺
            if reuse_candidates:
                script["review_rejected"] = True  # 审核打回重跑的产物：二次 reject 直接 failed（封顶标记随剧本走）
            # spec: product-review-gate——产物落草稿（pending_review），正式列由审核 approve 写入
            from .product_gate import submit_draft
            submitted = submit_draft(s, lesson, "script", script)
            if submitted is None:
                script["review_marks"].append("已有在途待审草稿，本次产物未入队")
            lesson.updated_at = _now()
            _set(s, _stage(s, lesson_id, 404), "done",
                 output={"marks": script["review_marks"][:6], "submitted": submitted is not None})
            s.commit()
    except Exception as e:  # noqa: BLE001  落库失败 fail closed，绝不留下 generating 卡死
        with SessionLocal() as s:
            _fail(s, lesson_id, 404, f"落库失败: {e}")
        return
