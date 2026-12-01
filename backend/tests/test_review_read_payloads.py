"""review 读端点双轨一致性：行读取器 + 纯组装函数（_products/_workbench/_progress_payload）。

SQLA 轨端到端由 test_review*/test_product_review_gate 覆盖；
这里锁两点：①组装函数（两轨共用）输出契约；②CloudBase 分支经 stub 走通 HTTP 层。"""
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.api import review as R
from app.main import app

client = TestClient(app)  # conftest 全局放行 require_admin


def test_products_payload_shape():
    pending = {"id": "d1", "status": "pending_review", "draft_json": {"a": 1},
               "feedback_note": "", "created_at": "t", "decided_at": None}
    row = {"id": "l1", "topic": "T", "is_published": True, "status": "approved",
           "content_json": {"s": 1},
           "content_rev": "v1", "script_status": "pending_review", "script_json": None,
           "script_rev": "", "sandbox_status": "", "sandbox_json": None,
           "sandbox_rev": "", "inquiry_status": "pending_review", "inquiry_json": None,
           "inquiry_rev": ""}
    out = R._products_payload("l1", row,
                              pending={"script": pending},
                              latest={"script": pending},
                              analyses=[{"card_id": "c1", "angle": "角度", "title": "题", "content": "文"}],
                              any_appr=True)
    assert out["lesson_id"] == "l1" and out["topic"] == "T" and out["is_published"] is True
    assert out["any_approved"] is True and len(out["products"]) == 4
    script = next(p for p in out["products"] if p["product"] == "script")
    assert script["status"] == "pending_review" and script["formal_json"] is None
    assert script["draft"]["id"] == "d1" and script["draft"]["draft_json"] == {"a": 1}
    inquiry = next(p for p in out["products"] if p["product"] == "inquiry")
    assert inquiry["player_view"]["analyses"][0]["card_id"] == "c1"
    content = next(p for p in out["products"] if p["product"] == "content")
    assert content["approved"] is True and content["status"] == "approved"


def test_workbench_payload_shape():
    row = {"id": "l1", "topic": "T", "description": "", "is_published": False, "status": "draft",
           "acquisition_json": {"coverage": [{"verdict": "satisfied"}, {"verdict": "missing"}],
                                "coverage_degraded": False, "degraded": True,
                                "global_supplement": {"n": 1}},
           "content_json": None, "content_rev": "",
           "script_status": "generating", "script_json": None, "script_rev": "",
           "sandbox_status": "", "sandbox_json": None, "sandbox_rev": "",
           "inquiry_status": "", "inquiry_json": None, "inquiry_rev": ""}
    reservation = {"id": "r1", "status": "pending_review", "draft_json": None,
                   "feedback_note": "", "created_at": "t", "decided_at": None}
    out = R._workbench_payload(
        "l1", row, pending={"script": reservation},
        n=5, chars=3000, rev="v9", fetched_at="2026-12-01T00:00:00",
        acq_rows=[{"stage": 305, "status": "running", "output_json": {"x": 1}, "error": ""},
                  {"stage": 300, "status": "done", "output_json": None, "error": ""}],
        collecting_now=True, facts={"dims": [], "total": 0}, busy=True)
    assert out["lesson"] == {"id": "l1", "topic": "T", "description": "",
                             "is_published": False, "status": "draft"}
    m = out["materials"]
    assert m["sufficient"] is True and m["coverage_total"] == 2
    assert m["coverage_satisfied"] == 1 and m["degraded"] is True
    assert m["acquired_at"] == "2026-12-01T00:00:00" and m["facts"] == {"dims": [], "total": 0}
    assert out["collection"]["collecting"] is True
    assert out["collection"]["facts_extracting"] is True
    assert [t["stage"] for t in out["collection"]["stages"]] == [305, 300]
    assert out["busy"] == {"any_generating": True}
    script = next(p for p in out["products"] if p["product"] == "script")
    assert script["generating"] is True and script["can_generate"] is False
    assert script["block_reason"] == "生成中"
    assert out["approved_count"] == 0 and out["any_approved"] is False


def test_progress_payload_shape():
    nodes = [(400, "角色挖掘"), (401, "角色与幕次")]
    rows = [{"stage": 400, "status": "done", "output_json": {"k": 1}, "error": ""},
            {"stage": 401, "status": "running", "output_json": None, "error": ""}]
    out = R._progress_payload("script", nodes, rows, has_content=False)
    assert out["done"] == 1 and out["total"] == 2 and out["has_content"] is False
    assert out["current_label"] == "角色与幕次" and out["running"] is True
    assert out["stages"][0]["output"] == {"k": 1}
    # 无工序行：全部 pending，current 回落第一节点
    out2 = R._progress_payload("script", nodes, [], has_content=False)
    assert out2["done"] == 0 and out2["current_label"] == "角色挖掘"


def test_products_endpoint_cloudbase_branch(monkeypatch):
    """CloudBase 分支端到端（stub 掉 cb 模块函数）：HTTP 层组装走通且契约正确。"""
    lesson = {"id": "l-cb", "topic": "云上包", "is_published": True,
              "status": "pending_review", "content_json": {"sections": []},
              "content_rev": "", "script_status": "approved", "script_json": {"acts": []},
              "script_rev": "vab", "sandbox_status": "", "sandbox_json": None,
              "sandbox_rev": "", "inquiry_status": "", "inquiry_json": None,
              "inquiry_rev": "", "description": "",
              "acquisition_json": None}
    draft = {"id": "d-cb", "status": "pending_review", "draft_json": {"acts": [1]},
             "feedback_note": "", "created_at": "t", "decided_at": None}
    stub = SimpleNamespace(
        heal_stale=lambda *a: None,
        pending_draft=lambda lid, p: draft if p == "script" else None,
        latest_draft=lambda lid, p: draft if p == "script" else None,
        approved_ai_cards=lambda lid: [],
        PRODUCT_COLS={"content": ("status", "content_json"),
                      "script": ("script_status", "script_json"),
                      "sandbox": ("sandbox_status", "sandbox_json"),
                      "inquiry": ("inquiry_status", "inquiry_json")},
    )
    monkeypatch.setattr(R, "_cb_review", lambda: stub)
    monkeypatch.setattr("app.storage_cb.lessons.get", lambda lid: lesson if lid == "l-cb" else None)
    r = client.get("/api/review/l-cb/products")
    assert r.status_code == 200
    d = r.json()
    assert d["lesson_id"] == "l-cb" and d["topic"] == "云上包" and d["is_published"] is True
    assert d["any_approved"] is True
    script = next(p for p in d["products"] if p["product"] == "script")
    assert script["status"] == "approved" and script["approved"] is True
    assert script["draft"]["draft_json"] == {"acts": [1]}
    # 404：课件不存在
    assert client.get("/api/review/l-none/products").status_code == 404
