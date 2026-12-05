"""产物级审核闸门专项测试（spec: product-review-gate，tasks 1.4/2.2/3.4）：
草稿在途互斥、approve 原子切换、reject 不触碰正式内容、闸门语义（pending_review 不可玩 /
approved 可玩 / 单产物未通过不阻塞其他产物）、play_progress 列出条件、回填脚本幂等。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app.db import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import ContentDraft, GenerationTask, Lesson  # noqa: E402
from app.pipeline.product_gate import submit_draft  # noqa: E402

client = TestClient(app)  # 不进上下文：跳过 startup 清理（conftest 全局放行 require_admin）

H = lambda: {"Authorization": "Bearer test-ok"}  # noqa: E731  conftest 已放行 require_admin


def _lesson(**kw) -> str:
    # is_trial 默认 True：闸门用例的匿名 play 调用假定可达（体验卷分层见 test_anon_trial.py）
    fields = dict(status="draft", script_status="", sandbox_status="", inquiry_status="", is_trial=True)
    fields.update(kw)
    with SessionLocal() as s:
        lesson = Lesson(topic="闸门测试包", **fields)
        s.add(lesson)
        s.commit()
        return lesson.id


def _set(lesson_id, **cols):
    with SessionLocal() as s:
        lesson = s.get(Lesson, lesson_id)
        for k, v in cols.items():
            setattr(lesson, k, v)
        s.commit()


def _drafts(lesson_id, product):
    with SessionLocal() as s:
        return s.query(ContentDraft).filter_by(lesson_id=lesson_id, product=product)\
                .order_by(ContentDraft.id.desc()).all()


# ---------- 草稿暂存与在途互斥（task 1.4） ----------

def test_submit_draft_lands_pending_review_without_touching_formal():
    lid = _lesson()
    with SessionLocal() as s:
        lesson = s.get(Lesson, lid)
        d = submit_draft(s, lesson, "content", {"meta": {"title": "v1"}})
        s.commit()
        assert d.status == "pending_review"
        s.refresh(lesson)
        assert lesson.status == "pending_review"
        assert lesson.content_json is None  # 正式列未被写入（唯一写入口是 approve）


def test_submit_draft_inflight_mutex():
    lid = _lesson()
    with SessionLocal() as s:
        lesson = s.get(Lesson, lid)
        first = submit_draft(s, lesson, "sandbox", {"v": 1})
        second = submit_draft(s, lesson, "sandbox", {"v": 2})
        s.commit()
        assert first is not None and second is None  # 在途互斥：第二份不入队
        assert len(_drafts(lid, "sandbox")) == 1


# ---------- approve 原子切换 / reject 不触碰正式内容（task 3.4） ----------

def test_approve_switches_formal_atomically():
    lid = _lesson(status="approved", content_json={"sections": [{"no": "01", "old": True}]})
    with SessionLocal() as s:
        submit_draft(s, s.get(Lesson, lid), "content", {"sections": [{"no": "01", "new": True}]})
        s.commit()
    r = client.post(f"/api/review/{lid}/content/approve", headers=H())
    assert r.status_code == 200 and r.json()["status"] == "approved"
    with SessionLocal() as s:
        lesson = s.get(Lesson, lid)
        assert lesson.status == "approved"
        assert lesson.content_json == {"sections": [{"no": "01", "new": True}]}  # 草稿切换为正式
        d = _drafts(lid, "content")[0]
        assert d.status == "approved" and d.decided_at is not None


def test_reject_keeps_formal_and_records_note(monkeypatch):
    # 只验状态机：管线本体打桩（四产物平级后，无素材的夹具会真跑并立刻 fail）
    monkeypatch.setattr("app.pipeline.script_runner.run_script_pipeline", lambda *a, **k: None)
    lid = _lesson(status="approved", script_status="approved",
                  script_json={"meta": {"title": "正式版"}})
    with SessionLocal() as s:
        submit_draft(s, s.get(Lesson, lid), "script", {"meta": {"title": "草稿版"}})
        s.commit()
    r = client.post(f"/api/review/{lid}/script/reject", headers=H(), json={"note": "台词美化攻城"})
    assert r.status_code == 200 and r.json()["status"] == "generating"
    with SessionLocal() as s:
        lesson = s.get(Lesson, lid)
        assert lesson.script_json == {"meta": {"title": "正式版"}}  # 正式内容纹丝不动
        assert lesson.script_status == "approved"  # 已通过产物驳回重生成：旧版保持对用户可见可玩
    ds = _drafts(lid, "script")
    rej = next(d for d in ds if d.status == "rejected")
    assert "台词美化攻城" in rej.feedback_note  # 驳回留档在草稿上
    assert ds[0].status == "pending_review" and ds[0].draft_json is None  # 新版在途预约


def test_reject_requires_note():
    lid = _lesson(script_status="pending_review")
    with SessionLocal() as s:
        submit_draft(s, s.get(Lesson, lid), "script", {"meta": {}})
        s.commit()
    r = client.post(f"/api/review/{lid}/script/reject", headers=H(), json={"note": "  "})
    assert r.status_code == 400  # 意见必填


def test_approve_without_pending_draft_400():
    lid = _lesson(script_status="approved")
    r = client.post(f"/api/review/{lid}/script/approve", headers=H())
    assert r.status_code == 400


# ---------- 闸门语义（task 2.2） ----------

def test_play_gate_pending_review_not_playable_approved_playable():
    lid = _lesson(status="pending_review", is_published=True)  # 仅导读待审核
    assert client.get(f"/api/play/{lid}").status_code == 404  # 无任何 approved → 不可玩
    _set(lid, status="approved", content_json={"sections": []})
    r = client.get(f"/api/play/{lid}")
    assert r.status_code == 200
    assert r.json()["folds_available"]["content"] is True
    assert r.json()["folds_available"]["script"] is False  # 剧本未 approved → 折卡不可用


def test_single_product_not_approved_does_not_block_others():
    lid = _lesson(status="approved", content_json={"sections": []},
                  script_status="pending_review", sandbox_status="approved",
                  sandbox_json={"meta": {}})
    _set(lid, is_published=True)
    r = client.get(f"/api/play/{lid}")
    assert r.status_code == 200
    flags = r.json()["folds_available"]
    assert flags["sandbox"] is True and flags["script"] is False  # 剧本待审不阻塞沙盘
    # 全折开锁：approved 产物直发（不要求完局）；未 approved 的剧本折仍不下发
    assert "content" in r.json()["folds"]
    assert "sandbox" in r.json()["folds"]
    assert "script" not in r.json()["folds"]


def test_play_progress_lists_lesson_with_any_approved():
    """列出条件（lids）放宽为"已发布且至少一个产物 approved"：完局映射只在该范围内统计"""
    from app.models import PlaySession
    lid = _lesson(status="approved", script_status="pending_review", is_published=True)
    lid2 = _lesson(status="pending_review", is_published=True)  # 无任何 approved → 不在列出范围
    with SessionLocal() as s:
        for lid_ in (lid, lid2):
            s.add(PlaySession(lesson_id=lid_, user_id="u1", session_type="script",
                              abandon_node="", verified=True))
        s.commit()
    r = client.get("/api/play/progress", headers={"x-user-key": "u1"})
    progress = r.json()["progress"]
    assert progress.get(lid) is True  # 列出条件不再被剧本杀绑架
    assert lid2 not in progress  # 无 approved 产物 → 不列出


def test_review_products_view():
    lid = _lesson(status="approved", content_json={"sections": []})
    with SessionLocal() as s:
        submit_draft(s, s.get(Lesson, lid), "script", {"meta": {"title": "初稿"}})
        s.commit()
    r = client.get(f"/api/review/{lid}/products", headers=H())
    assert r.status_code == 200
    data = r.json()
    assert data["any_approved"] is True
    by = {p["product"]: p for p in data["products"]}
    assert by["content"]["status"] == "approved" and by["content"]["draft"] is None
    assert by["script"]["status"] == "pending_review"
    assert by["script"]["draft"]["draft_json"]["meta"]["title"] == "初稿"  # 只读预览草稿


# ---------- 存量迁移（ready→approved 由迁移执行；pending_review 初稿合成草稿） ----------

def test_synthesize_legacy_pending_review_drafts():
    """旧模型下 AI 初稿直接写在正式列（script_status=pending_review 无草稿行）：
    合成草稿后可进入新审核面板流转（保持人工审核语义，不自动通过）"""
    lid = _lesson(script_status="pending_review", script_json={"meta": {"title": "存量初稿"}})
    from scripts.backfill_product_status import synthesize_legacy_drafts
    with SessionLocal() as s:
        n = synthesize_legacy_drafts(s)
        s.commit()
        assert n >= 1
        ds = _drafts(lid, "script")
        assert len(ds) == 1 and ds[0].status == "pending_review"
        assert ds[0].draft_json == {"meta": {"title": "存量初稿"}}
    # 合成后可正常 approve → 正式列切换
    r = client.post(f"/api/review/{lid}/script/approve", headers=H())
    assert r.status_code == 200
    with SessionLocal() as s:
        lesson = s.get(Lesson, lid)
        assert lesson.script_status == "approved"
        assert lesson.script_json == {"meta": {"title": "存量初稿"}}


def test_backfill_no_legacy_ready_rows():
    """迁移 b3e8f6a21c47 已在约束换名前执行 ready→approved 映射；
    回填脚本作为旧库兜底工具存在（新 CHECK 下无法再写入 ready），此处验证映射已生效。"""
    from sqlalchemy import text
    with SessionLocal() as s:
        n = s.execute(text(
            "SELECT count(*) FROM lessons WHERE status = 'ready' "
            "OR sandbox_status = 'ready' OR script_status = 'ready' OR inquiry_status = 'ready'"
        )).scalar()
        assert n == 0  # 迁移后不存在遗留 ready 行
        # 回填脚本可直接运行（幂等，无 ready 行时零更新）
    import importlib
    mod = importlib.import_module("scripts.backfill_product_status")
    mod.main()


def test_exclude_flagged_candidates():
    """审核意见点名的角色从候选池确定性剔除（不依赖 LLM 服从度）"""
    from app.pipeline.script_runner import exclude_flagged_candidates
    cands = [{"id": "c1", "name": "雍希颢"}, {"id": "c3", "name": "张巡妾室"}]
    kept, reasons = exclude_flagged_candidates(cands, "删除角色c3（张巡妾室），全剧不得出现该角色")
    assert [c["id"] for c in kept] == ["c1"]
    assert any("张巡妾室" in r for r in reasons)
    kept2, reasons2 = exclude_flagged_candidates(cands, None)
    assert len(kept2) == 2 and reasons2 == []  # 无意见不动
    kept3, _ = exclude_flagged_candidates(cands, "台词美化攻城")
    assert len(kept3) == 2  # 意见未点名角色不动
    # 候选名带括号注记（真实案例："张巡妾室（姓名未载）"）：意见只写核心名也要命中
    cands4 = [{"id": "c3", "name": "张巡妾室（姓名未载）"}, {"id": "c1", "name": "雍希颢"}]
    kept4, reasons4 = exclude_flagged_candidates(cands4, "删除角色c3（张巡妾室）的情节")
    assert [c["id"] for c in kept4] == ["c1"]
    assert any("张巡妾室" in r for r in reasons4)


# ---------- 撤回 / 恢复 / 已通过产物重生成（spec: 撤回与恢复 / 重生成②） ----------

def test_withdraw_returns_to_pending_then_approve_again():
    """撤回 = 回到待审核（用户立即不可见，内容保留）；待审核下可直接审核通过"""
    lid = _lesson(status="approved", script_status="approved",
                  script_json={"meta": {"title": "正式版"}})
    _set(lid, is_published=True)
    assert client.get(f"/api/play/{lid}").status_code == 200  # 撤回前可玩
    r = client.post(f"/api/review/{lid}/script/withdraw", headers=H())
    assert r.status_code == 200 and r.json()["status"] == "pending_review"
    r = client.get(f"/api/play/{lid}")
    assert r.status_code == 200  # 导读仍 approved → 课题仍可访问（逐产物可见性）
    assert r.json()["folds_available"]["script"] is False  # 但剧本折立即消失
    with SessionLocal() as s:
        lesson = s.get(Lesson, lid)
        assert lesson.script_status == "pending_review"  # 回到待审核
        assert lesson.script_json == {"meta": {"title": "正式版"}}  # 内容保留
    # 待审核状态下可直接审核通过（无草稿 → 状态回 approved）
    r = client.post(f"/api/review/{lid}/script/approve", headers=H())
    assert r.status_code == 200 and r.json()["status"] == "approved"
    assert client.get(f"/api/play/{lid}").status_code == 200


def test_regenerate_approved_creates_new_version_keeps_formal_visible(monkeypatch):
    """已通过产物可直接重生成：预约新草稿，正式版继续可见可玩；新版通过后原子替换"""
    monkeypatch.setattr("app.pipeline.script_runner.run_script_pipeline", lambda *a, **k: None)
    lid = _lesson(status="approved", script_status="approved",
                  script_json={"meta": {"title": "正式版"}})
    _set(lid, is_published=True)
    r = client.post(f"/api/review/{lid}/script/regenerate", headers=H(),
                    json={"note": "删除角色c3（张巡妾室）的情节"})
    assert r.status_code == 200 and r.json()["status"] == "generating"
    with SessionLocal() as s:
        lesson = s.get(Lesson, lid)
        assert lesson.script_status == "approved"  # 新版本在途：正式版仍在线
        assert lesson.script_json == {"meta": {"title": "正式版"}}
        d = s.query(ContentDraft).filter_by(lesson_id=lid, product="script")\
             .order_by(ContentDraft.id.desc()).first()
        assert d.status == "pending_review" and d.draft_json is None  # 预约占位
        assert "张巡妾室" in d.feedback_note
    assert client.get(f"/api/play/{lid}").status_code == 200  # 旧版保持可玩
    # 管线履约：submit_draft 填充预约草稿 → 已通过 + 新版草稿待审
    from app.pipeline.product_gate import submit_draft
    with SessionLocal() as s:
        submit_draft(s, s.get(Lesson, lid), "script", {"meta": {"title": "新版"}, "acts": []})
        s.commit()
        assert s.get(Lesson, lid).script_status == "approved"
    r = client.post(f"/api/review/{lid}/script/approve", headers=H())
    assert r.status_code == 200  # 审核通过 → 正式版原子替换
    with SessionLocal() as s:
        assert s.get(Lesson, lid).script_json == {"meta": {"title": "新版"}, "acts": []}


def test_regenerate_conflict_on_inflight_reservation(monkeypatch):
    monkeypatch.setattr("app.pipeline.script_runner.run_script_pipeline", lambda *a, **k: None)
    lid = _lesson(status="pending_review", script_status="pending_review")
    client.post(f"/api/review/{lid}/script/regenerate", headers=H(), json={"note": "第一版意见"})
    r = client.post(f"/api/review/{lid}/script/regenerate", headers=H(), json={"note": "第二版意见"})
    assert r.status_code == 409  # 在途互斥（预约未履约）


def test_regenerate_patch_dispatches_current_script_and_global_note(monkeypatch):
    captured: dict = {}
    monkeypatch.setattr("app.pipeline.script_runner.run_script_pipeline",
                        lambda lid, **kw: captured.update(kw))
    lid = _lesson(status="approved", script_status="approved",
                  script_json={"meta": {"title": "旧版"}, "acts": [{"no": 1}]})
    r = client.post(f"/api/review/{lid}/script/regenerate", headers=H(),
                    json={"note": "只改第二幕", "mode": "patch"})
    assert r.status_code == 200
    assert captured["mode"] == "patch"
    assert captured["base_script"]["meta"]["title"] == "旧版"
    assert captured["feedback"] == "只改第二幕"
    assert captured["reuse_candidates"] is True


def test_regenerate_rewrite_has_no_base_and_remines_candidates(monkeypatch):
    captured: dict = {}
    monkeypatch.setattr("app.pipeline.script_runner.run_script_pipeline",
                        lambda lid, **kw: captured.update(kw))
    lid = _lesson(status="approved", script_status="approved",
                  script_json={"meta": {"title": "旧版"}, "acts": [{"no": 1}]})
    r = client.post(f"/api/review/{lid}/script/regenerate", headers=H(),
                    json={"note": "整篇重来", "mode": "rewrite"})
    assert r.status_code == 200
    assert captured["mode"] == "rewrite"
    assert captured["base_script"] is None
    assert captured["reuse_candidates"] is False


def test_regenerate_clears_script_progress_rows_but_keeps_candidates(monkeypatch):
    """局部调整保留 400 已核验角色候选供 S1 复用；清空 401+ 旧工序行。"""
    monkeypatch.setattr("app.pipeline.script_runner.run_script_pipeline", lambda *a, **k: None)
    lid = _lesson(status="pending_review", script_status="pending_review",
                  script_json={"meta": {"title": "旧版"}, "acts": [{"no": 1}]})
    with SessionLocal() as s:
        s.add(GenerationTask(lesson_id=lid, stage=400, status="done",
                             output_json={"candidates": [{"name": "甲"}, {"name": "乙"}, {"name": "丙"}]}))
        s.add_all([GenerationTask(lesson_id=lid, stage=st, status="done") for st in (401, 402)])
        s.commit()
    r = client.post(f"/api/review/{lid}/script/regenerate", headers=H(),
                    json={"note": "重来", "mode": "patch"})
    assert r.status_code == 200
    with SessionLocal() as s:
        kept = s.query(GenerationTask).filter(
            GenerationTask.lesson_id == lid, GenerationTask.stage == 400).one()
        assert kept.output_json["candidates"]
        rows = s.query(GenerationTask).filter(
            GenerationTask.lesson_id == lid, GenerationTask.stage.between(401, 499)).all()
        assert rows == []


def test_approve_regen_in_progress_returns_400():
    lid = _lesson(status="pending_review", script_status="pending_review")
    client.post(f"/api/review/{lid}/script/regenerate", headers=H(), json={"note": "意见"})
    r = client.post(f"/api/review/{lid}/script/approve", headers=H())
    assert r.status_code == 400  # 预约未履约（生成中）不可通过


def test_regenerate_patch_sandbox_dispatches_current_and_note(monkeypatch):
    """沙盘局部调整：以当前沙盘为基底，提示词作为全局指令透传"""
    captured: dict = {}
    monkeypatch.setattr("app.pipeline.sandbox_runner.run_sandbox_pipeline",
                        lambda lid, **kw: captured.update(kw))
    lid = _lesson(status="approved", sandbox_status="approved",
                  sandbox_json={"nodes": [{"id": "n1", "title": "旧关口"}]})
    r = client.post(f"/api/review/{lid}/sandbox/regenerate", headers=H(),
                    json={"note": "增加一个关口", "mode": "patch"})
    assert r.status_code == 200
    assert captured["mode"] == "patch"
    assert captured["base"]["nodes"][0]["title"] == "旧关口"
    assert captured["feedback"] == "增加一个关口"


def test_regenerate_note_is_optional_with_default(monkeypatch):
    """重生成提示词选填：空指令不再 400，改派一句兜底语义给流水线"""
    captured: dict = {}
    monkeypatch.setattr("app.pipeline.script_runner.run_script_pipeline",
                        lambda lid, **kw: captured.update(kw))
    lid = _lesson(status="approved", script_status="approved",
                  script_json={"meta": {"title": "旧版"}, "acts": []})
    r = client.post(f"/api/review/{lid}/script/regenerate", headers=H(), json={"mode": "rewrite"})
    assert r.status_code == 200, r.text
    assert captured["feedback"] and "重新生成" in captured["feedback"]


def test_regenerate_empty_note_inquiry_uses_default(monkeypatch):
    captured: dict = {}
    monkeypatch.setattr("app.pipeline.inquiry_runner.run_inquiry_pipeline",
                        lambda lid, **kw: captured.update(kw))
    lid = _lesson(status="approved", inquiry_status="approved",
                  inquiry_json={"stances": [{"stance": "旧视角"}], "cards": []})
    r = client.post(f"/api/review/{lid}/inquiry/regenerate", headers=H(), json={"note": "  "})
    assert r.status_code == 200
    assert "新视角" in captured["feedback"]


def test_regenerate_inquiry_is_append_with_current_and_note(monkeypatch):
    """深度探究不再分模式：重新生成视角 = 增量补充，以当前视角卡包为基底"""
    captured: dict = {}
    monkeypatch.setattr("app.pipeline.inquiry_runner.run_inquiry_pipeline",
                        lambda lid, **kw: captured.update(kw))
    lid = _lesson(status="approved", inquiry_status="approved",
                  inquiry_json={"stances": [{"stance": "旧视角"}], "cards": []})
    r = client.post(f"/api/review/{lid}/inquiry/regenerate", headers=H(),
                    json={"note": "增加平民视角", "mode": "patch"})
    assert r.status_code == 200
    assert captured["mode"] == "append"
    assert captured["base"]["stances"][0]["stance"] == "旧视角"
    assert captured["feedback"] == "增加平民视角"


def test_regenerate_inquiry_without_package_returns_400():
    lid = _lesson(status="pending_review", inquiry_status="pending_review")
    r = client.post(f"/api/review/{lid}/inquiry/regenerate", headers=H(),
                    json={"note": "增加平民视角"})
    assert r.status_code == 400
    assert "首次生成" in r.json()["detail"]


def test_merge_stances_keeps_existing_and_drops_duplicates():
    from app.pipeline.inquiry_runner import merge_stances
    existing = [{"stance": "清廷禁烟派", "desc": "主张严禁"}, {"stance": "地方烟贩", "desc": "利益受损"}]
    generated = [{"stance": "清廷禁烟派", "desc": "改名"}, {"stance": "禁烟派", "desc": "近义"},
                 {"stance": "平民百姓", "desc": "被动承受"}]
    merged = merge_stances(existing, generated)
    assert [s["stance"] for s in merged] == ["清廷禁烟派", "地方烟贩", "平民百姓"]
    assert merged[0]["desc"] == "主张严禁"  # 现有立场描述不被改写


def test_regenerate_content_forced_to_rewrite(monkeypatch):
    """导读没有可改写文本：即使传 patch 也按整篇重新生成执行"""
    captured: dict = {}
    monkeypatch.setattr("app.pipeline.runner.run_pipeline",
                        lambda lid, **kw: captured.update(kw))
    lid = _lesson(status="approved", content_json={"sections": []})
    r = client.post(f"/api/review/{lid}/content/regenerate", headers=H(),
                    json={"note": "改标题", "mode": "patch"})
    assert r.status_code == 200
    assert r.json()["mode"] == "rewrite"
    assert captured["feedback"] == "改标题"
    # 重新生成导读不重跑素材审核，避免删素材改变素材版本、牵连其他已通过产物
    assert captured["audit_sources"] is False


def test_regenerate_patch_without_current_returns_400():
    lid = _lesson(status="pending_review", sandbox_status="pending_review")
    r = client.post(f"/api/review/{lid}/sandbox/regenerate", headers=H(),
                    json={"note": "局部改", "mode": "patch"})
    assert r.status_code == 400
    assert "局部调整" in r.json()["detail"]


def test_sandbox_and_inquiry_prompts_carry_global_note_and_current(monkeypatch):
    """S1/S2 与证据卡包：全局修改指令 + 当前内容基底都进入提示词"""
    from app.agents import roles
    prompts: list[str] = []

    def fake_json(name, prompt, **kw):
        prompts.append(prompt)
        return {"nodes": [{"id": "n1", "opts": []}], "bars": [], "endings": [], "stances": []}

    monkeypatch.setattr(roles, "_json", fake_json)
    roles.extract_decision_points({"name": "课题"}, [],
                                  teacher_note="把第二关改短",
                                  current={"nodes": [{"stage": 1, "title": "旧关口", "opts": []}]})
    roles.plan_situation({"name": "课题"}, [{"id": "n1", "opts": []}], [],
                         teacher_note="把结局改缓和",
                         current={"endings": [{"id": "e1", "title": "旧结局"}], "bars": []})
    roles.inquiry_package({"name": "课题"}, [], teacher_note="增加平民视角",
                          current={"stances": [{"stance": "旧立场"}],
                                   "cards": [{"idx": 0, "stance": "旧立场", "summary": "摘要"}]})
    assert "把第二关改短" in prompts[0] and "旧关口" in prompts[0]
    assert "把结局改缓和" in prompts[1] and "旧结局" in prompts[1]
    assert "增加平民视角" in prompts[2] and "旧立场" in prompts[2]


def test_regenerate_failure_keeps_approved_formal_visible():
    """已通过产物重生成失败：正式版不下线，预约草稿标记失败（不卡「生成中」）"""
    from app.pipeline import script_runner

    lid = _lesson(status="approved", script_status="approved",
                  script_json={"meta": {"title": "正式版"}})
    _set(lid, is_published=True)
    with SessionLocal() as s:
        s.add(ContentDraft(lesson_id=lid, product="script", draft_json=None,
                           status="pending_review", feedback_note="删改意见"))
        s.commit()
    script_runner.run_script_pipeline(lid, feedback="删改意见")  # 无素材 → 守卫失败
    with SessionLocal() as s:
        lesson = s.get(Lesson, lid)
        assert lesson.script_status == "approved"  # 正式版保持对用户可见可玩
        assert lesson.script_json == {"meta": {"title": "正式版"}}
        d = s.query(ContentDraft).filter_by(lesson_id=lid, product="script")\
             .order_by(ContentDraft.id.desc()).first()
        assert d.status == "rejected" and "生成失败" in d.feedback_note
    assert client.get(f"/api/play/{lid}").status_code == 200
