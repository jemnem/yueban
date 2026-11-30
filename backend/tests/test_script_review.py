"""剧本杀审核流测试（tasks 3.x）：FastAPI TestClient + mock LLM，走真实路由与状态机。
约定：GET /script 始终返回 status 与 script 数据；**学生端仅 status=="approved" 时展示剧本入口与数据**，
pending_review/generating/failed 均不可见（前端按 status 判定，API 不做角色区分——POC 无身份体系）。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from test_script_pipeline import _make_ready_lesson, _plan_mocks  # noqa: E402

from app.agents import roles  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Lesson  # noqa: E402

client = TestClient(app)  # 不进上下文：跳过 startup 清理，互不干扰其他用例的库状态


def _status(lid):
    with SessionLocal() as s:
        return s.get(Lesson, lid).script_status


def test_generate_accepts_and_lands_pending_review(monkeypatch):
    lid = _make_ready_lesson()
    _plan_mocks(monkeypatch)
    monkeypatch.setattr(roles, "script_suitability", lambda *a, **k: None)
    r = client.post(f"/api/lessons/{lid}/script")
    assert r.status_code == 202
    data = client.get(f"/api/lessons/{lid}/script").json()
    assert data["status"] == "pending_review", data["stages"]
    assert data["script"]["meta"]["title"]
    assert [t["stage"] for t in data["stages"]] == [400, 401, 402, 403, 404]
    assert all(t["status"] == "done" for t in data["stages"])


def test_generate_guards(monkeypatch):
    lid = _make_ready_lesson()
    # 四产物平级：导读状态不再拦截，只看素材底座就绪；在途生成仍 409
    monkeypatch.setattr("app.pipeline.script_runner.run_script_pipeline", lambda *a, **k: None)
    with SessionLocal() as s:
        s.get(Lesson, lid).status = "generating"
        s.commit()
    assert client.post(f"/api/lessons/{lid}/script").status_code == 202
    assert client.post(f"/api/lessons/{lid}/script").status_code == 409  # 生成中
    assert client.get("/api/lessons/nope/script").status_code == 404


def test_review_approve_sets_ready(monkeypatch):
    lid = _make_ready_lesson()
    _plan_mocks(monkeypatch)
    monkeypatch.setattr(roles, "script_suitability", lambda *a, **k: None)
    client.post(f"/api/lessons/{lid}/script")
    r = client.post(f"/api/lessons/{lid}/script/review", json={"action": "approve"})
    assert r.status_code == 200 and r.json() == {"status": "approved"}
    assert _status(lid) == "approved"
    assert client.get(f"/api/lessons/{lid}/script").json()["status"] == "approved"


def test_plan_prompt_gets_global_note_and_current_script(monkeypatch):
    captured: dict = {}

    def fake_json(name, prompt, **kw):
        captured["prompt"] = prompt
        return {"meta": {}, "characters": [{"id": "c1"}], "acts": [{"no": 1}]}

    monkeypatch.setattr(roles, "_json", fake_json)
    roles.script_plan_acts(
        {"name": "课题"}, [], [{"id": "c1", "name": "甲"}],
        [{"title": "素材", "excerpt": "摘录", "authority_level": 2}],
        feedback="把第二幕改短",
        current={"meta": {"title": "旧标题"}, "characters": [], "acts": []},
    )
    assert "把第二幕改短" in captured["prompt"]
    assert "旧标题" in captured["prompt"]


def test_branch_prompt_gets_global_note_and_current_script(monkeypatch):
    captured: dict = {}

    def fake_json(name, prompt, **kw):
        captured["prompt"] = prompt
        return {"branches": {}, "deltas": {}, "endings": [{"id": "e1"}]}

    monkeypatch.setattr(roles, "_json", fake_json)
    roles.script_branch_endings(
        {"name": "课题"}, [{"id": "c1", "name": "甲"}],
        [{"character_id": "c1", "no": 1, "choices": []}],
        [], user_note="把结局改得缓和一些",
        current={"endings": [{"id": "e1", "title": "旧结局"}], "branches": {}},
    )
    assert "把结局改得缓和一些" in captured["prompt"]
    assert "旧结局" in captured["prompt"]

    """reject → note 回喂重跑（后台）→ 仍 pending_review 且带封顶标记；二次 reject → failed"""
    lid = _make_ready_lesson()
    _plan_mocks(monkeypatch)
    feedbacks = []
    orig_plan = roles.script_plan_acts

    def spy_plan(course, timeline, characters, sources, feedback=None, current=None):
        feedbacks.append(feedback)
        return orig_plan(course, timeline, characters, sources)

    monkeypatch.setattr(roles, "script_plan_acts", spy_plan)
    monkeypatch.setattr(roles, "script_suitability", lambda *a, **k: None)
    client.post(f"/api/lessons/{lid}/script")

    r = client.post(f"/api/lessons/{lid}/script/review", json={"action": "reject", "note": "台词美化攻城"})
    assert r.status_code == 200 and r.json() == {"status": "generating"}
    data = client.get(f"/api/lessons/{lid}/script").json()
    assert data["status"] == "pending_review", data["stages"]  # TestClient 同步跑完后台任务
    assert data["script"]["review_rejected"] is True
    assert feedbacks and "台词美化攻城" in (feedbacks[-1] or ""), "审核意见应回喂 S2"

    r2 = client.post(f"/api/lessons/{lid}/script/review", json={"action": "reject", "note": "仍不达标"})
    assert r2.json() == {"status": "failed"}
    assert _status(lid) == "failed"
    assert len([f for f in feedbacks if f]) == 1, "封顶后不再重跑（首轮 None 不计）"


def test_review_invalid_action_and_state(monkeypatch):
    lid = _make_ready_lesson()
    assert client.post(f"/api/lessons/{lid}/script/review",
                       json={"action": "delete"}).status_code == 400  # 非法 action
    assert client.post(f"/api/lessons/{lid}/script/review",
                       json={"action": "approve"}).status_code == 400  # 非 pending_review
    _plan_mocks(monkeypatch)
    monkeypatch.setattr(roles, "script_suitability", lambda *a, **k: None)
    client.post(f"/api/lessons/{lid}/script")
    assert client.post(f"/api/lessons/{lid}/script/review",
                       json={"action": "nope"}).status_code == 400


# ---------- 分支画布端点（spec: add-script-branch-canvas，tasks 3.1-3.3）----------

def _ready_script_lesson(monkeypatch):
    """生成剧本草稿并 approve 成正式版（画布仅编辑 approved 正式版），返回 lid 与完整 script_json。"""
    lid = _make_ready_lesson()
    _plan_mocks(monkeypatch)
    monkeypatch.setattr(roles, "script_suitability", lambda *a, **k: None)
    client.post(f"/api/lessons/{lid}/script")
    r = client.post(f"/api/lessons/{lid}/script/review", json={"action": "approve"})
    assert r.status_code == 200, r.text
    data = client.get(f"/api/lessons/{lid}/script").json()
    return lid, data["script"]


def test_canvas_save_passes_and_returns_pending_review(monkeypatch):
    lid, script = _ready_script_lesson(monkeypatch)
    script["canvas_layout"] = {"c0-a1": {"x": 100, "y": 0}}  # 布局字段随整体保存
    r = client.put(f"/api/lessons/{lid}/script/canvas", json={"script": script})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "approved"  # 编辑即审核：老师保存 = 定稿
    data = client.get(f"/api/lessons/{lid}/script").json()
    assert data["status"] == "approved"
    assert data["script"]["canvas_layout"]["c0-a1"]["x"] == 100


def test_canvas_save_rejects_dead_end_and_dangling_goto(monkeypatch):
    lid, script = _ready_script_lesson(monkeypatch)
    a0 = next(a for a in script["acts"] if a["character_id"] == "c0")
    a0["choices"][0]["goto"] = "ghost-act"
    r = client.put(f"/api/lessons/{lid}/script/canvas", json={"script": script})
    assert r.status_code == 400
    assert any("goto 目标不存在" in i for i in r.json()["detail"]["issues"])
    a0["choices"][0]["goto"] = f"c0-a{a0['no']}"  # 自环死路
    r = client.put(f"/api/lessons/{lid}/script/canvas", json={"script": script})
    assert r.status_code == 400
    assert any("死路" in i for i in r.json()["detail"]["issues"])


def test_canvas_save_conflict_409(monkeypatch):
    lid, script = _ready_script_lesson(monkeypatch)
    from datetime import datetime, timezone
    with SessionLocal() as s:
        stale = s.get(Lesson, lid).updated_at
    with SessionLocal() as s:
        lesson = s.get(Lesson, lid)
        lesson.updated_at = datetime(2099, 1, 1, tzinfo=timezone.utc)  # timestamptz 列
        s.commit()
    r = client.put(f"/api/lessons/{lid}/script/canvas",
                   json={"script": script, "base_updated_at": stale.isoformat()})
    assert r.status_code == 409


def test_canvas_save_state_guard(monkeypatch):
    lid, script = _ready_script_lesson(monkeypatch)
    with SessionLocal() as s:
        s.get(Lesson, lid).script_status = "generating"
        s.commit()
    r = client.put(f"/api/lessons/{lid}/script/canvas", json={"script": script})
    assert r.status_code == 400 and "画布仅可编辑" in r.json()["detail"]
    # failed 且有 script_json：可编辑恢复（重跑失败不锁死已有成果）
    with SessionLocal() as s:
        s.get(Lesson, lid).script_status = "failed"
        s.commit()
    r = client.put(f"/api/lessons/{lid}/script/canvas", json={"script": script})
    assert r.status_code == 200 and r.json()["status"] == "approved"


def test_canvas_draft_act_gate_and_shape(monkeypatch):
    lid, script = _ready_script_lesson(monkeypatch)
    from_act = script["acts"][0]
    from app.pipeline import script_checks as kc
    fid = kc.act_id(from_act)

    good = {"title": "亲赴舒城", "scene": "林则徐轻车简从亲赴舒城，田溥权衡后出山相助。",
            "anchor_year": "1839",
            "choices": [{"label": "出山献策", "seal": "献", "plausible": False, "source_idx": [0], "deltas": {"fate": 6}},
                        {"label": "婉拒随后", "seal": "辞", "plausible": True, "deltas": {"fate": -8}}],
            "branches": {"0": "你出山献策，成为销烟关键参考。", "1": "你婉拒随后，只余书信往来。"}}
    calls = []

    def fake_draft(course, character, from_a, intent, timeline, sources):
        calls.append(intent)
        return {**good, "anchor_year": "9999",  # 非法锚点 → API 归一到最近年份
                "choices": good["choices"] + [{"label": "多余", "seal": "余", "plausible": True,
                                               "deltas": {"fate": 99}}]}
    monkeypatch.setattr(roles, "script_draft_branch_act", fake_draft)
    monkeypatch.setattr(roles, "script_suitability", lambda *a, **k: None)
    r = client.post(f"/api/lessons/{lid}/script/canvas/draft-act",
                    json={"from_act_id": fid, "intent": "林则徐亲赴舒城拜访"})
    assert r.status_code == 201, r.text
    d = r.json()["draft"]
    assert d["anchor_year"] in {str(t["year"]) for t in script["timeline"]}
    assert len(d["choices"]) == 3 and d["choices"][2]["deltas"]["fate"] == 20  # 推演 ≤2，fate 钳制 ±20
    assert set(d["branches"].keys()) == {"0", "1", "2"}
    assert r.json()["suggested_no"] > max(a["no"] for a in script["acts"])

    # 起点幕不存在
    r = client.post(f"/api/lessons/{lid}/script/canvas/draft-act",
                    json={"from_act_id": "nope", "intent": "x"})
    assert r.status_code == 404
    # 闸门拒绝（fail closed）
    from app.agents.roles import ReviewRejected
    def reject(*a, **k):
        raise ReviewRejected("剧本适宜性审核", ["红线内容"])
    monkeypatch.setattr(roles, "script_suitability", reject)
    monkeypatch.setattr(roles, "script_draft_branch_act",
                        lambda *a, **k: (_ for _ in ()).throw(ReviewRejected("剧本适宜性审核", ["红线内容"])))
    r = client.post(f"/api/lessons/{lid}/script/canvas/draft-act",
                    json={"from_act_id": fid, "intent": "红线意图"})
    assert r.status_code == 400 and "适宜性审核" in r.json()["detail"]


def test_canvas_save_rejects_hist_path_to_wrong_ending(monkeypatch):
    """D6 正史路径保持：史料选项 goto 指向非 real 结局 → 保存被拒。"""
    lid, script = _ready_script_lesson(monkeypatch)
    a0 = next(a for a in script["acts"] if a["character_id"] == "c0")
    a0["choices"][0]["goto"] = "ending:e01"  # c0 的史料选项 → 非 real 结局
    r = client.put(f"/api/lessons/{lid}/script/canvas", json={"script": script})
    assert r.status_code == 400
    assert any("正史路径" in i for i in r.json()["detail"]["issues"])
