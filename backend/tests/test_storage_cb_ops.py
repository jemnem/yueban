"""storage_cb/ops（ops-mvp1 cloudbase 轨）单测：mock 网关客户端，不触网。

覆盖：聚合拉行复用 aggregate、run 落卡 RPC、insights 状态转移守卫、
动作链条件更新 / 自愈 / 回执、上架打回钩子、路由分发完备性守护。
"""
import re
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException

from app.storage_cb import client as cb_client
from app.storage_cb import ops as cb_ops

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)

_CARD = {"title": "义律线第二幕减负", "diagnosis": "语义过载",
         "revision_brief": "只改义律第二幕", "expected_effect": "完局率回升"}


# ---------- 聚合：拉行复用纯 Python ----------

def test_lesson_stats_pulls_and_aggregates(monkeypatch):
    captured = {}

    def fake_select(table, *, filters=None, columns="*", order=None, limit=None):
        captured["filters"] = filters
        assert table == cb_ops.SESSIONS
        assert "session_type,channel,user_id,character_id" in columns
        return [{"lesson_id": "L1", "session_type": "script", "channel": "web",
                 "user_id": "u1", "character_id": "charB", "abandon_node": "",
                 "verified": True, "created_at": NOW.isoformat()}]

    monkeypatch.setattr(cb_client, "select", fake_select)
    ws, we = NOW - timedelta(days=7), NOW + timedelta(days=1)
    stats = cb_ops.lesson_stats(ws, we)
    assert stats["L1"].n == 1 and stats["L1"].finished == 1
    assert stats["L1"].chars["charB"].n == 1
    # 口径下推：script / 排 admin / 排匿名 + 时间窗 and 组合
    assert captured["filters"]["session_type"] == "eq.script"
    assert captured["filters"]["channel"] == "neq.admin"
    assert "created_at.gte." in captured["filters"]["and"]


def test_product_counts_full_scope(monkeypatch):
    rows = [{"lesson_id": "L1", "session_type": "guide"},
            {"lesson_id": "L1", "session_type": "sandbox"},
            {"lesson_id": "L1", "session_type": "sandbox"},
            {"lesson_id": "L2", "session_type": "inquiry"}]
    monkeypatch.setattr(cb_client, "select", lambda *a, **k: rows)
    counts = cb_ops.product_counts(NOW, NOW + timedelta(days=1))
    assert counts == {"L1": {"guide": 1, "sandbox": 2}, "L2": {"inquiry": 1}}


# ---------- board ----------

def test_board_shape(monkeypatch):
    from app.ops.metrics import CharStat, LessonStat
    st = LessonStat(lesson_id="L1")
    st.n, st.finished = 13, 5
    st.chars["charB"] = CharStat(character_id="charB", n=13, finished=5)
    monkeypatch.setattr(cb_ops, "lesson_stats", lambda ws, we: {"L1": st})
    monkeypatch.setattr(cb_ops, "product_counts",
                        lambda ws, we: {"L1": {"guide": 2, "sandbox": 3}})
    monkeypatch.setattr(cb_ops, "current_rules",
                        lambda: [{"min_sample": 10}])
    monkeypatch.setattr(cb_ops, "lessons_needed", lambda ids: {
        "L1": {"id": "L1", "topic": "甲午海战", "mode": "textbook", "is_published": True,
               "script_status": "approved", "script_json": {
                   "characters": [{"id": "charB", "name": "义律"}]}}})
    data = cb_ops.board(NOW - timedelta(days=7), NOW, 7)
    assert data["min_sample"] == 10
    row = data["lessons"][0]
    assert row["lesson_id"] == "L1" and row["topic"] == "甲午海战"
    assert row["script_rate"] == round(5 / 13 * 100, 1)
    assert row["guide_opens"] == 2 and row["sandbox_opens"] == 3
    assert row["chars"][0]["name"] == "义律" and row["chars"][0]["low_sample"] is False


# ---------- run：RPC 落卡（归档让位原子） ----------

def _rule() -> dict:
    return {"rule_key": "completion_rate_lag", "rule_version": 1,
            "params": {"lesson_gap_pp": 10, "sibling_gap_pp": 15}, "min_sample": 10}


def _lesson_row(lid="L1") -> dict:
    return {"id": lid, "topic": "甲午海战", "mode": "textbook", "is_published": True,
            "script_status": "approved",
            "script_json": {"characters": [{"id": "charA", "name": "甲"},
                                           {"id": "charB", "name": "义律"}]}}


def _stats3():
    """三课题同类池：L1 50%（charA 76.9 / charB 23.1），L2/L3 69.2% → charB 行动卡。"""
    from app.ops.metrics import CharStat, LessonStat
    out = {}
    for lid, a_fin, b_fin in (("L1", 10, 3), ("L2", 9, 9), ("L3", 9, 9)):
        st = LessonStat(lesson_id=lid)
        st.chars["charA"] = CharStat(character_id="charA", n=13, finished=a_fin)
        st.chars["charB"] = CharStat(character_id="charB", n=13, finished=b_fin)
        st.n, st.finished = 26, a_fin + b_fin
        out[lid] = st
    return out


def test_run_insights_emit_rpc(monkeypatch):
    from app.ops import draft as draft_mod
    monkeypatch.setattr(cb_ops, "lesson_stats", lambda ws, we: _stats3())
    monkeypatch.setattr(cb_ops, "lessons_needed",
                        lambda ids: {lid: _lesson_row(lid) for lid in ids})
    monkeypatch.setattr(cb_ops, "current_rules", lambda: [_rule()])
    monkeypatch.setattr(draft_mod, "chat_json", lambda *a, **k: dict(_CARD))
    seen = {}

    def fake_rpc(fn, args):
        seen[fn] = args
        assert fn == "ops_emit_insight"
        return {"id": 11, "archived": True}

    monkeypatch.setattr(cb_client, "insert", lambda table, rows: [{**rows[0], "id": 7}]
                        if table == cb_ops.OPS_RUNS else rows)
    monkeypatch.setattr(cb_client, "rpc", fake_rpc)
    updates = []
    monkeypatch.setattr(cb_client, "update",
                        lambda table, *, filters, payload: updates.append(payload) or [{"id": 7}])
    out = cb_ops.run_insights("manual", NOW - timedelta(days=14), NOW, 14)
    assert out["status"] == "done" and out["insights_created"] == 1
    assert out["llm_calls"] == 1  # 真实调用才记账
    assert any("旧卡已归档" in n for n in out["notes"])
    args = seen["ops_emit_insight"]
    assert args["p_rule_key"] == "completion_rate_lag"
    assert args["p_character_id"] == "charB" and args["p_insight_type"] == "action"
    assert args["p_run_id"] == 7
    assert updates[-1]["status"] == "done" and updates[-1]["insights_created"] == 1


def test_run_insights_failure_marks_run(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("网关不可达")
    monkeypatch.setattr(cb_client, "insert", lambda table, rows: [{**rows[0], "id": 9}])
    monkeypatch.setattr(cb_ops, "lesson_stats", boom)
    updates = []
    monkeypatch.setattr(cb_client, "update",
                        lambda table, *, filters, payload: updates.append(payload) or [])
    with pytest.raises(RuntimeError):
        cb_ops.run_insights("manual", NOW, NOW, 14)
    assert updates[-1]["status"] == "failed" and "网关不可达" in updates[-1]["summary"]["error"]


# ---------- insights：状态转移守卫 ----------

def _insight_row(**over) -> dict:
    row = {"id": 5, "rule_key": "completion_rate_lag", "rule_version": 1,
           "lesson_id": "L1", "character_id": "charB", "insight_type": "action",
           "status": "pending", "llm_card": dict(_CARD), "evidence": {"char_rate": 38.5},
           "window_days": 14, "created_at": NOW.isoformat(), "updated_at": NOW.isoformat(),
           "rejected_reason": ""}
    row.update(over)
    return row


def test_adopt_happy_and_guards(monkeypatch):
    seen = {}

    def fake_select(table, *, filters=None, columns="*", order=None, limit=None):
        return [dict(seen.get("row") or _insight_row())]

    monkeypatch.setattr(cb_client, "select", fake_select)
    monkeypatch.setattr(cb_client, "rpc",
                        lambda fn, args: seen.update(adopt=args) or 42)
    assert cb_ops.adopt(5) == 42
    assert seen["adopt"]["p_insight_id"] == 5
    assert seen["adopt"]["p_revision_brief"] == "只改义律第二幕"
    assert seen["adopt"]["p_baseline_rate"] == 38.5
    # 已采纳 → 409；观察卡 → 409；纯数据卡 → 409
    seen["row"] = _insight_row(status="adopted")
    with pytest.raises(HTTPException) as e:
        cb_ops.adopt(5)
    assert e.value.status_code == 409 and "勿重复操作" in e.value.detail
    seen["row"] = _insight_row(insight_type="observation")
    with pytest.raises(HTTPException):
        cb_ops.adopt(5)
    seen["row"] = _insight_row(llm_card=None)
    with pytest.raises(HTTPException) as e:
        cb_ops.adopt(5)
    assert "无 AI 修订指令" in e.value.detail
    # 不存在 → 404
    monkeypatch.setattr(cb_client, "select", lambda *a, **k: [])
    with pytest.raises(HTTPException) as e:
        cb_ops.adopt(5)
    assert e.value.status_code == 404


def test_reject_conditional_update(monkeypatch):
    monkeypatch.setattr(cb_client, "select", lambda *a, **k: [_insight_row()])
    updates = []
    monkeypatch.setattr(cb_client, "update",
                        lambda table, *, filters, payload:
                        updates.append((filters, payload)) or [{"id": 5}])
    assert cb_ops.reject_insight(5, "理由不充分") == {"ok": True, "status": "rejected"}
    filters, payload = updates[0]
    assert filters["status"] == "in.(pending,adopted)"  # 条件更新乐观并发
    assert payload["status"] == "rejected" and payload["rejected_reason"] == "理由不充分"
    # 竞态 0 行 → 409
    monkeypatch.setattr(cb_client, "update", lambda *a, **k: [])
    with pytest.raises(HTTPException) as e:
        cb_ops.reject_insight(5, "x")
    assert e.value.status_code == 409


def test_dismiss_and_delete_guards(monkeypatch):
    state = {"insight": _insight_row(), "linked": []}

    def fake_select(table, *, filters=None, columns="*", order=None, limit=None):
        if table == cb_ops.OPS_ACTIONS:
            return list(state["linked"])
        return [dict(state["insight"])]

    def fake_update(table, *, filters, payload):
        if not state["insight"]:  # 模拟竞态 0 行
            return []
        state["insight"] = {**state["insight"], **payload}
        return [dict(state["insight"])]

    monkeypatch.setattr(cb_client, "select", fake_select)
    monkeypatch.setattr(cb_client, "update", fake_update)
    # dismiss：仅 pending 可标记已读
    assert cb_ops.dismiss_insight(5) == {"ok": True, "status": "archived"}
    state["insight"] = _insight_row(status="adopted")
    with pytest.raises(HTTPException) as e:
        cb_ops.dismiss_insight(5)
    assert e.value.status_code == 409
    # delete：adopted → 409；关联未放弃任务 → 409；否则删除
    with pytest.raises(HTTPException) as e:
        cb_ops.delete_insight(5)
    assert "任务卡" in e.value.detail
    state["insight"] = _insight_row(status="archived")
    state["linked"] = [{"id": 1}]
    with pytest.raises(HTTPException) as e:
        cb_ops.delete_insight(5)
    assert "关联了采纳任务" in e.value.detail
    state["linked"] = []
    deleted = {}
    monkeypatch.setattr(cb_client, "delete",
                        lambda table, *, filters: deleted.update(table=table) or 1)
    assert cb_ops.delete_insight(5) == {"ok": True, "deleted": 5}
    assert deleted["table"] == cb_ops.OPS_INSIGHTS


# ---------- 动作链：条件更新 / 自愈 / 回执 ----------

def _action_row(**over) -> dict:
    row = {"id": 1, "insight_id": 5, "lesson_id": "L1", "character_id": "charB",
           "product": "script", "revision_brief": "b", "status": "generating",
           "review_round": 0, "baseline_rate": 38.5, "receipt": None, "error": "",
           "created_at": NOW.isoformat(), "updated_at": NOW.isoformat(),
           "published_at": None, "verify_at": None}
    row.update(over)
    return row


def test_retry_conditional_and_guards(monkeypatch):
    updates = []
    monkeypatch.setattr(cb_client, "update",
                        lambda table, *, filters, payload: updates.append(filters) or [_action_row()])
    monkeypatch.setattr(cb_client, "select", lambda *a, **k: [])
    cb_ops.retry(1)
    assert updates[0]["status"] == "eq.failed"
    # 0 行回传 + 行不在 → 404；行非 failed → 409
    monkeypatch.setattr(cb_client, "update", lambda *a, **k: [])
    with pytest.raises(HTTPException) as e:
        cb_ops.retry(1)
    assert e.value.status_code == 404
    monkeypatch.setattr(cb_client, "select", lambda *a, **k: [_action_row(status="reviewing")])
    with pytest.raises(HTTPException) as e:
        cb_ops.retry(1)
    assert "仅失败可重试" in e.value.detail


def test_abandon_guards_and_rpc(monkeypatch):
    monkeypatch.setattr(cb_client, "select", lambda *a, **k: [_action_row()])
    seen = {}
    monkeypatch.setattr(cb_client, "rpc", lambda fn, args: seen.update(args) or "abandoned")
    cb_ops.abandon(1)
    assert seen["p_action_id"] == 1 and "p_now" in seen
    monkeypatch.setattr(cb_client, "select", lambda *a, **k: [_action_row(status="reviewing")])
    with pytest.raises(HTTPException) as e:
        cb_ops.abandon(1)
    assert e.value.status_code == 409 and "不可放弃" in e.value.detail


def test_selfheal_transitions(monkeypatch):
    from app.storage_cb import lessons as cb_lessons
    stuck = [_action_row(id=1, lesson_id="L1"), _action_row(id=2, lesson_id="L2"),
             _action_row(id=3, lesson_id="L3")]
    monkeypatch.setattr(cb_client, "select", lambda *a, **k: stuck)
    statuses = {"L1": "generating", "L2": "pending_review", "L3": ""}
    monkeypatch.setattr(cb_lessons, "get",
                        lambda lid: {"script_status": statuses[lid]})
    marks = []

    def fake_update(table, *, filters, payload):
        marks.append((filters["id"], payload["status"]))
        return [_action_row()]

    monkeypatch.setattr(cb_client, "update", fake_update)
    cb_ops.selfheal()
    ids = {i for i, _ in marks}
    assert "eq.1" not in ids                        # 管线在跑，不动
    assert ("eq.2", "reviewing") in marks           # 草稿已落只是回调丢失
    assert ("eq.3", "failed") in marks              # 无在途草稿 → 超时失败


def test_settle_due_receipt_valid(monkeypatch):
    from app.ops.metrics import CharStat, LessonStat
    from app.storage_cb import lessons as cb_lessons
    st = LessonStat(lesson_id="L1")
    st.chars["charB"] = CharStat(character_id="charB", n=13, finished=7)  # 53.8%
    st.n, st.finished = 13, 7
    monkeypatch.setattr(cb_ops, "lesson_stats", lambda ws, we: {"L1": st})
    monkeypatch.setattr(cb_lessons, "get", lambda lid: None)
    due = _action_row(id=1, status="published", baseline_rate=38.5, verify_at=NOW.isoformat())
    monkeypatch.setattr(cb_client, "select",
                        lambda table, **k: [due] if table == cb_ops.OPS_ACTIONS
                        else ([_insight_row(status="adopted", window_days=14)]
                              if table == cb_ops.OPS_INSIGHTS else []))
    payload_a, payload_i = [], []
    orig = cb_client.update

    def fake_update(table, *, filters, payload):
        (payload_a if table == cb_ops.OPS_ACTIONS else payload_i).append((filters, payload))
        return [{"id": 1}]

    monkeypatch.setattr(cb_client, "update", fake_update)
    settled = cb_ops.settle_due()
    assert settled == 1
    fa, pa = payload_a[0]
    assert fa["status"] == "eq.published"  # 条件更新幂等
    rc = pa["receipt"]
    assert pa["status"] == "done_valid"
    assert rc["current_rate"] == round(7 / 13 * 100, 1) and rc["delta_pp"] == 15.3
    assert rc["verdict"] == "valid" and rc["window_days"] == 14
    fi, pi = payload_i[0]  # 关联洞察 adopted → archived
    assert fi["status"] == "eq.adopted" and pi["status"] == "archived"


def test_list_actions_out_names(monkeypatch):
    from app.storage_cb import lessons as cb_lessons
    monkeypatch.setattr(cb_ops, "selfheal", lambda: None)
    monkeypatch.setattr(cb_ops, "settle_due", lambda: 0)
    monkeypatch.setattr(cb_client, "select", lambda *a, **k: [_action_row()])
    monkeypatch.setattr(cb_ops, "lessons_needed",
                        lambda ids: {"L1": _lesson_row("L1")})
    outs = cb_ops.list_actions()
    assert outs[0]["lesson_topic"] == "甲午海战"
    assert outs[0]["character_name"] == "义律"


# ---------- 上架/打回钩子 ----------

def test_on_script_approved_hook(monkeypatch):
    monkeypatch.setattr(cb_client, "select", lambda *a, **k: [_action_row(status="reviewing")])
    updates = []
    monkeypatch.setattr(cb_client, "update",
                        lambda table, *, filters, payload: updates.append((filters, payload)))
    cb_ops.on_script_approved("L1")
    filters, payload = updates[0]
    assert filters["status"] == "in.(generating,reviewing,failed)"
    assert payload["status"] == "published"
    assert datetime.fromisoformat(payload["verify_at"]) - datetime.fromisoformat(
        payload["published_at"]) == timedelta(days=14)
    # 无对应任务静默
    monkeypatch.setattr(cb_client, "select", lambda *a, **k: [])
    cb_ops.on_script_approved("L1")  # 不抛异常即静默


def test_on_script_rejected_hook_rpc(monkeypatch):
    seen = {}
    monkeypatch.setattr(cb_client, "rpc", lambda fn, args: seen.update({fn: args}))
    cb_ops.on_script_rejected("L1")
    assert seen["ops_bump_review_round"]["p_lesson_id"] == "L1"


# ---------- overview ----------

def test_overview_counts(monkeypatch):
    def fake_select(table, *, filters=None, columns="*", order=None, limit=None):
        if table == cb_ops.OPS_RUNS:
            if filters and "trigger" in filters:  # auto_ran_today：无 auto 运行
                return []
            return [{"id": 7, "trigger": "manual", "status": "done", "window_days": 14,
                     "started_at": NOW.isoformat(), "finished_at": NOW.isoformat(),
                     "insights_created": 1, "llm_calls": 1}]
        if table == cb_ops.OPS_INSIGHTS:
            return [{"status": "pending"}, {"status": "pending"}, {"status": "archived"}]
        return [{"id": 1}]  # active actions

    monkeypatch.setattr(cb_client, "select", fake_select)
    out = cb_ops.overview()
    assert out["last_run"]["id"] == 7 and out["counts"] == {
        "pending": 2, "adopted": 0, "rejected": 0, "archived": 1}
    assert out["active_actions"] == 1 and out["auto_due"] is True


# ---------- 路由分发完备性守护（防未来漏分发 → cloudbase 轨 500） ----------

def test_ops_routes_all_have_cb_dispatch():
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "app" / "api" / "ops.py").read_text()
    blocks = re.split(r"\n@router\.", src)[1:]
    routes = {m.group(1) for b in blocks if (m := re.match(r'(\w+)(?:\("([^"]+)"\))?', b))}
    # @router.get("/xxx") 形式取路径；无路径的 router 是模块挂载——此处按端点函数断言
    endpoints = ["overview", "run", "board", "list_insights", "adopt", "reject",
                 "dismiss", "delete_insight", "list_actions", "retry_action", "abandon_action"]
    for fn in endpoints:
        block = next((b for b in blocks if re.search(rf"\ndef {fn}\(", b)), None)
        assert block is not None, f"端点 {fn} 不存在"
        assert "_cb_ops()" in block, f"端点 {fn} 缺少 cloudbase 分发（漏分发会 500）"
