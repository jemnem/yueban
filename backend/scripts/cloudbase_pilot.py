"""CloudBase PG REST 试点验证（feature/cloudbase-pg）：P1 配置中心 + P2-B1 会话/配额。

覆盖：
- P1：REST select/insert/update/delete + Fernet 密钥加密落库 + 删除回落默认
- B1：会话签发/校验/撤销（REST）+ RPC 原子操作（nonce 占坑防重放、计数自增、幂等绑定）
探针 key 均 pilot_ 前缀或运行后立即清理（试用期环境）。

用法：cd backend && .venv/bin/python scripts/cloudbase_pilot.py
前置：.env 已配置 CLOUDBASE_ENV_ID / CLOUDBASE_API_KEY；
     CloudBase PG 已应用 cloudbase/migrations/（app_settings + B1 表 + RPC）
"""
import os
import sys
import secrets
from datetime import timedelta
from pathlib import Path

from fastapi import HTTPException

os.environ["DB_DRIVER"] = "cloudbase"  # 必须先于 app.config 导入
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # backend/ 入 sys.path

from app import config_store  # noqa: E402
from app.config import settings  # noqa: E402
from app.models import utcnow  # noqa: E402
from app.storage_cb import quota as cb_quota  # noqa: E402
from app.storage_cb import sessions as cb_sessions  # noqa: E402
from app.storage_cb import settings_store  # noqa: E402


def main() -> int:
    assert settings.db_driver == "cloudbase", "DB_DRIVER=cloudbase 覆盖未生效"
    assert settings.cloudbase_env_id and settings.cloudbase_api_key, "缺少 CLOUDBASE_* 配置"

    key = "llm_model"
    original = config_store.get_config(key)
    print(f"[1] 连接 OK，当前 llm_model = {original!r}")

    config_store.set_config(key, "pilot-probe-model")
    assert config_store.get_config(key) == "pilot-probe-model"
    print("[2] 写入+读回 OK（REST insert -> select）")

    config_store.set_config(key, "pilot-probe-model-v2")
    assert config_store.get_config(key) == "pilot-probe-model-v2"
    print("[3] 覆盖更新 OK（select -> update）")

    secret = "pilot-secret-do-not-use"
    config_store.set_config("llm_api_key", secret)
    raw = settings_store.get_setting("llm_api_key")
    assert raw and raw != secret and raw.startswith("gAAAA"), "密钥未加密落库"
    assert config_store.get_config("llm_api_key") == secret
    print("[4] 密钥类 Fernet 加密落库 + 解密读回 OK")

    config_store.set_config(key, None)
    config_store.set_config("llm_api_key", None)
    assert config_store.get_config(key) == original
    assert settings_store.get_setting("llm_api_key") is None
    print("[5] 删除回落默认 OK，探针已清理")

    settings_store.set_setting("pilot_probe", "cloudbase-pilot-ok")
    print("[6] 留下 pilot_probe 标记行供服务端二次核验（稍后清理）")

    # ---------- P2-B1：会话 + 配额 ----------
    token = secrets.token_hex(32)
    now = utcnow()
    cb_sessions.create_session(token=token, kind="admin", created_at=now,
                               expires_at=now + timedelta(days=7))
    assert cb_sessions.session_valid(token, "admin"), "刚签发的会话校验应通过"
    assert not cb_sessions.session_valid(token, "portal"), "kind 互斥校验失败"
    print("[7] 会话签发 + REST 校验 + kind 互斥 OK")

    cb_sessions.delete_session(token)
    assert not cb_sessions.session_valid(token, "admin"), "撤销后的会话应失效"
    print("[8] 会话撤销 OK")

    probe = f"pilot_{secrets.token_hex(4)}"
    assert cb_quota.claim_nonce(probe) is True, "首次占坑应成功"
    assert cb_quota.claim_nonce(probe) is False, "二次占坑应失败（防重放）"
    print("[9] nonce 占坑防重放 OK（RPC claim_nonce）")

    n1 = cb_quota.quota_increment(probe, 1)
    n2 = cb_quota.quota_increment(probe, 2)
    assert (n1, n2) == (2, 4), f"自增序列异常: {n1}, {n2}"
    print("[10] 计数原子自增 OK（RPC quota_increment）")

    cb_sessions.bind_identity(anon_uuid="p" * 32, zhihu_user_id="pilot-zhihu-1",
                              bound_at=utcnow())
    cb_sessions.bind_identity(anon_uuid="p" * 32, zhihu_user_id="pilot-zhihu-1",
                              bound_at=utcnow())
    print("[11] 幂等绑定 ×2 OK（RPC bind_identity，冲突跳过）")

    # 清理 B1 探针（quota 行 + 绑定行）
    from app.storage_cb import client as cb_client
    cb_client.delete("quota_counters", filters={"key": f"eq.{probe}"})
    cb_client.delete("user_identities", filters={"anon_uuid": "eq." + "p" * 32})
    print("[12] B1 探针已清理")

    # ---------- P2-B2：课题 CRUD + 素材 ----------
    from fastapi import Response
    from app.api.catalog import catalog as catalog_endpoint
    from app.api.lessons import (
        create_lesson, delete_lesson, get_lesson, list_lessons,
        list_sources, list_excluded_sources, create_custom_source,
        exclude_source, patch_lesson, patch_publish,
    )

    lid = create_lesson({"topic": "试点课题（pilot）"})["lesson_id"]
    assert get_lesson(lid)["topic"] == "试点课题（pilot）"
    assert any(x["id"] == lid for x in list_lessons()["lessons"])
    print("[13] 课题创建 + 查询 + 列表 OK")

    patch_lesson(lid, {"topic": "试点课题 v2", "description": "desc"})
    row = get_lesson(lid)
    assert row["topic"] == "试点课题 v2" and row["description"] == "desc"
    try:  # 无 approved 产物 → 拒绝上架（spec: product-review-gate）
        patch_publish(lid, {"is_published": True})
        raise AssertionError("无 approved 产物应拒绝上架")
    except HTTPException as e:
        assert e.status_code == 400
    print("[14] 课题编辑 + 上架前置校验 OK")

    src = create_custom_source(lid, {"title": "自备素材", "text": "正文内容", "authority_level": 2})
    assert list_sources(lid)["candidates"][0]["id"] == src["id"]
    exclude_source(lid, src["id"], {"excluded": True})
    assert list_excluded_sources(lid)["excluded"][0]["id"] == src["id"]
    exclude_source(lid, src["id"], {"excluded": False})
    assert not list_excluded_sources(lid)["excluded"]
    print("[15] 素材：自备落库 + 列表 + 剔除/恢复 OK")

    published = catalog_endpoint(Response())["packages"]
    assert published == [] or all(p["lesson_id"] != lid for p in published)
    print(f"[16] 公开目录 OK（当前上架 {len(published)} 包，未上架课件不可见）")

    delete_lesson(lid)
    assert cb_client.select("lessons", filters={"id": f"eq.{lid}"}) == []
    assert cb_client.select("sources", filters={"lesson_id": f"eq.{lid}"}) == []
    print("[17] 课题级联删除 OK（lessons+sources 均清）")

    # ---------- P2-B3：门户游玩主链路（REST 投影 + 完局解锁 + 深度观点） ----------
    import uuid as _uuid
    from fastapi.testclient import TestClient
    from fastapi import Response as _Resp
    from app.main import app as _app

    tc = TestClient(_app)
    lid = create_lesson({"topic": "游玩试点"})["lesson_id"]
    cb_client.update("lessons", filters={"id": f"eq.{lid}"}, payload={
        "status": "approved", "script_status": "approved", "is_published": True,
        "published_at": utcnow().isoformat(),
        "content_json": {"sections": []},
        "script_json": {"meta": {"title": "t", "era_note": "e", "intro": "i"},
                        "timeline": [], "characters": [{"id": "c1", "name": "n"}],
                        "acts": [], "branches": {}, "endings": []}})

    r = tc.get(f"/api/play/{lid}", headers={"X-User-Key": "pilot-user"})
    assert r.status_code == 200 and r.json()["folds_available"]["script"] is True
    assert r.json()["finished"] is False and "session_nonce" in r.json()
    print("[18] 门户 play_data（未完局）OK：折一投影 + 完局门禁关闭")

    cb_client.insert("play_sessions", [{
        "id": _uuid.uuid4().hex, "lesson_id": lid, "session_type": "script",
        "user_id": "pilot-user", "abandon_node": "", "verified": True}])
    r = tc.get(f"/api/play/{lid}", headers={"X-User-Key": "pilot-user"})
    body = r.json()
    assert body["finished"] is True and "reveal" in body["folds"] and "content" in body["folds"]
    print("[19] 完局解锁 OK：折二揭底/导读下发（verified 行驱动）")

    r = tc.get("/api/play/progress", headers={"X-User-Key": "pilot-user"})
    assert r.json()["progress"].get(lid) is True
    print("[20] 完局进度 OK（in. 批量查询）")

    cid = _uuid.uuid4().hex
    cb_client.insert("inquiry_cards", [{
        "id": cid, "lesson_id": lid, "student_name": "p", "stance": "角度",
        "claim": "观点", "evidence_json": {"content": "正文", "cited_cards": []},
        "origin": "ai", "status": "approved"}])
    r = tc.get(f"/api/play/{lid}/inquiry", headers={"X-User-Key": "pilot-user"})
    assert r.status_code == 200 and r.json()["finished"] is True
    r = tc.get(f"/api/play/{lid}/inquiry/analyses", headers={"X-User-Key": "pilot-user"})
    assert r.json()["analyses"][0]["card_id"] == cid
    r = tc.get(f"/api/play/inquiry/cards/{cid}", headers={"X-User-Key": "pilot-user"})
    assert r.status_code == 200 and r.json()["content"] == "正文"
    r = tc.get(f"/api/play/{lid}/inquiry/analyze/stream", params={"angle": "x"},
               headers={"X-User-Key": "pilot-user"})
    assert r.status_code == 503  # inquiry_runner 未迁（B5），明确拒绝而非误触 SQLA
    print("[21] 深度观点读取 + analyze 守卫 503 OK")

    # ---------- P2-B4：审核闸门（RPC 原子）+ 画布乐观锁 ----------
    import secrets as _secrets
    from datetime import timedelta as _td
    admin_token = _secrets.token_hex(32)
    cb_client.insert("admin_sessions", [{
        "token": admin_token, "kind": "admin",
        "created_at": utcnow().isoformat(),
        "expires_at": (utcnow() + _td(days=1)).isoformat()}])
    H = {"Authorization": f"Bearer {admin_token}"}
    from datetime import timedelta as _td

    from app.storage_cb import review as cb_review

    # 审核面板 + 草稿视图（真实流程中 pipeline submit_draft 会置 pending_review）
    cb_client.update("lessons", filters={"id": f"eq.{lid}"},
                     payload={"status": "pending_review"})
    did = cb_client.insert("content_drafts", [{
        "lesson_id": lid, "product": "content", "status": "pending_review",
        "draft_json": {"sections": [{"no": 1, "title": "新导读"}], "meta": {}}}])[0]["id"]
    r = tc.get(f"/api/review/{lid}/products", headers=H)
    assert r.status_code == 200
    content = next(p for p in r.json()["products"] if p["product"] == "content")
    assert content["status"] == "pending_review" and content["draft"]["id"] == did
    assert content["formal_json"] == {"sections": []}  # 正式列未被草稿污染
    print("[23] 审核面板 products OK（草稿视图 + 正式列隔离）")

    # approve RPC：草稿原子切换正式列 + rev 盖章 + 草稿留档
    before = utcnow()
    r = tc.post(f"/api/review/{lid}/content/approve", headers=H)
    assert r.status_code == 200 and r.json()["status"] == "approved"
    row = cb_client.select("lessons", filters={"id": f"eq.{lid}"})[0]
    assert row["status"] == "approved"
    assert row["content_json"]["sections"][0]["title"] == "新导读"  # 草稿内容已切换
    assert row["content_rev"].startswith("v")       # 素材版本盖章
    d = cb_client.select("content_drafts", filters={"id": f"eq.{did}"})[0]
    assert d["status"] == "approved" and d["decided_at"]
    print("[24] approve RPC OK（草稿→正式列 + rev 盖章 + 草稿留档）")

    # withdraw：approved → pending_review（正式内容保留）
    r = tc.post(f"/api/review/{lid}/content/withdraw", headers=H)
    assert r.status_code == 200 and r.json()["status"] == "pending_review"
    row = cb_client.select("lessons", filters={"id": f"eq.{lid}"})[0]
    assert row["status"] == "pending_review" and row["content_json"] is not None
    try:  # 重复撤回 → 400（条件更新空返回）
        cb_review.withdraw(lid, "content", utcnow().isoformat())
        raise AssertionError("非 approved 撤回应 400")
    except HTTPException as e:
        assert e.status_code == 400
    print("[25] withdraw OK（条件更新 + 重复撤回 400）")

    # reject / regenerate / regenerate-all：pipeline 派发未迁（B5）→ 503
    for path, payload in (
            (f"/api/review/{lid}/content/reject", {"note": "x"}),
            (f"/api/review/{lid}/content/regenerate", {}),
            (f"/api/review/{lid}/regenerate-all", {})):
        r = tc.post(path, json=payload, headers=H)
        assert r.status_code == 503, f"{path} 应 503，得到 {r.status_code}"
    print("[26] reject/regenerate 503 守卫 OK")

    # heal_stale：超时预约草稿（created_at = 16 分钟前）→ 自愈 rejected
    stale_did = cb_client.insert("content_drafts", [{
        "lesson_id": lid, "product": "sandbox", "status": "pending_review",
        "draft_json": None, "created_at": (before - _td(minutes=16)).isoformat()}])[0]["id"]
    n = cb_review.heal_stale(lid, before.isoformat(), utcnow().isoformat())
    assert n == 1
    d = cb_client.select("content_drafts", filters={"id": f"eq.{stale_did}"})[0]
    assert d["status"] == "rejected" and d["feedback_note"] == "生成超时失败"
    print("[27] 预约草稿超时自愈 OK（heal_stale）")

    # workbench 聚合（素材统计 + 事实摘要 + 产物门禁）
    r = tc.get(f"/api/review/{lid}/workbench", headers=H)
    assert r.status_code == 200
    body = r.json()
    assert body["materials"]["count"] == 0  # 游玩试点课件无素材
    assert body["materials"]["facts"]["total"] == 0
    content = next(p for p in body["products"] if p["product"] == "content")
    assert content["status"] == "pending_review"
    assert content["can_generate"] is False and content["block_reason"] == "已生成，请审核"
    r = tc.get(f"/api/review/{lid}/progress", params={"product": "content"}, headers=H)
    assert r.status_code == 200 and r.json()["total"] == 10
    print("[28] workbench + progress 聚合 OK")

    # script 审核流：approve 分支走 approve RPC
    sid = cb_client.insert("content_drafts", [{
        "lesson_id": lid, "product": "script", "status": "pending_review",
        "draft_json": {"meta": {"title": "新剧本"}, "acts": [], "endings": []}}])[0]["id"]
    cb_client.update("lessons", filters={"id": f"eq.{lid}"},
                     payload={"script_status": "pending_review"})
    r = tc.post(f"/api/lessons/{lid}/script/review", json={"action": "approve"}, headers=H)
    assert r.status_code == 200 and r.json() == {"status": "approved"}
    row = cb_client.select("lessons", filters={"id": f"eq.{lid}"})[0]
    assert row["script_status"] == "approved" and row["script_json"]["meta"]["title"] == "新剧本"
    print("[29] script approve 分支 OK（RPC 原子切换）")

    # 画布：乐观锁前置 409 + 结构守卫 400（kc 校验在 cloudbase 分支生效）
    base_ver = row["script_version"] or 0
    r = tc.put(f"/api/lessons/{lid}/script/canvas", json={
        "script": {"acts": [], "endings": []}, "base_version": base_ver + 1}, headers=H)
    assert r.status_code == 409  # 版本不符 → 冲突（先于结构校验判定）
    r = tc.put(f"/api/lessons/{lid}/script/canvas", json={
        "script": {"acts": [], "endings": []}, "base_version": base_ver}, headers=H)
    assert r.status_code == 400  # 空 acts/endings → 数据不完整（fail closed）
    # REST 条件更新即乐观锁机制：版本匹配可写、不匹配返回空
    rows = cb_client.update("lessons", filters={
        "id": f"eq.{lid}", "script_version": f"eq.{base_ver}"},
        payload={"script_version": base_ver + 1})
    assert rows and rows[0]["script_version"] == base_ver + 1
    rows = cb_client.update("lessons", filters={
        "id": f"eq.{lid}", "script_version": f"eq.{base_ver}"}, payload={"topic": "x"})
    assert rows == []  # 版本已递增 → 空返回 = 冲突
    print("[30] 画布乐观锁 OK（409 前置 + 校验 400 + 条件更新机制）")

    # ---------- P2-B5a：stats 上报/看板 + inquiry 管理端 + zhihu 配额 ----------
    from app.storage_cb import stats as cb_stats

    # 上报：完局（nonce 一次性消费 + ≥3 幕 + ≥10s + 服务端时钟窗 ≥30s）→ verified 行
    # 时钟窗是防「秒过完局」的设计行为：试点用带旧 ts 的合法签名绕开等待（D4 语义不变）
    import time as _time
    from app.api.nonces import sign_nonce
    nonce = sign_nonce(lid, "pilot-user", ts=int(_time.time()) - 31)
    payload = {"lesson_id": lid, "session_type": "script", "channel": "web",
               "user_id": "pilot-user", "ending_id": "e1",
               "decision_seq": [{"act_no": 1, "choice_idx": 0, "dwell_ms": 3000},
                                {"act_no": 2, "choice_idx": 1, "dwell_ms": 3000},
                                {"act_no": 3, "choice_idx": 0, "dwell_ms": 4000}],
               "dwell_total_ms": 12000}
    r = tc.post("/api/stats/session", json={**payload, "nonce": nonce})
    assert r.status_code == 200
    rows = cb_client.select("play_sessions", filters={"lesson_id": f"eq.{lid}",
                                                       "dwell_total_ms": "eq.12000"})
    assert len(rows) == 1 and rows[0]["verified"] is True
    # 重放同 nonce → verified=False（一次性消费）
    cb_client.insert("quota_counters", [{"key": "nonce:x", "count": 1}])  # 占位防误删报错
    cb_client.delete("quota_counters", filters={"key": "eq.nonce:x"})
    r = tc.post("/api/stats/session", json={**payload, "nonce": nonce, "dwell_total_ms": 11000})
    rows = cb_client.select("play_sessions", filters={"lesson_id": f"eq.{lid}",
                                                      "dwell_total_ms": "eq.11000"})
    assert len(rows) == 1 and rows[0]["verified"] is False  # 第二局 nonce 已消费 → 不可信
    # share_event：归到最近一局 verified 行
    r = tc.post("/api/stats/session", json={"lesson_id": lid, "session_type": "script",
                                            "channel": "web", "user_id": "pilot-user",
                                            "share_event": True})
    verified_row = cb_client.select("play_sessions",
                                    filters={"lesson_id": f"eq.{lid}", "verified": "eq.true",
                                             "dwell_total_ms": "eq.12000"}, limit=1)[0]
    row = cb_client.select("play_sessions", filters={"id": f"eq.{verified_row['id']}"})[0]
    assert row["share_clicked"] is True
    print("[31] stats 上报 OK（完局 verified + nonce 一次性 + share_event 归属）")

    r = tc.get("/api/stats/dashboard", params={"days": 30}, headers=H)
    assert r.status_code == 200
    body = r.json()
    assert body["opening"] == 3 and body["finished"] == 3  # 率值按 abandon_node 计（弃坑与否），排除导读/探究
    assert body["by_lesson"] and body["by_lesson"][0]["topic"] == "游玩试点"
    assert any(n["abandoned"] == 0 for n in body["abandon_by_node"]) or body["abandon_by_node"] == []
    print("[32] dashboard 聚合 OK（REST 拉行 + 纯函数聚合）")

    # inquiry 管理端：观点审核流（同视角下线 + promote）
    cb_client.update("lessons", filters={"id": f"eq.{lid}"},
                     payload={"inquiry_status": "pending_review"})
    ai_cards = cb_client.select("inquiry_cards", filters={"lesson_id": f"eq.{lid}",
                                                          "origin": "eq.ai"})
    old_id = ai_cards[0]["id"]
    new_id = _uuid.uuid4().hex
    cb_client.insert("inquiry_cards", [{
        "id": new_id, "lesson_id": lid, "student_name": "p", "stance": ai_cards[0]["stance"],
        "claim": "新观点", "evidence_json": {"content": "新正文", "cited_cards": []},
        "origin": "ai", "status": "pending_review"}])
    r = tc.post(f"/api/lessons/{lid}/inquiry/analyses/{new_id}/approve", headers=H)
    assert r.status_code == 200 and r.json()["superseded"] == 1
    old = cb_client.select("inquiry_cards", filters={"id": f"eq.{old_id}"})[0]
    assert old["status"] == "rejected" and "替换" in (old["feedback_note"] or "")
    row = cb_client.select("lessons", filters={"id": f"eq.{lid}"})[0]
    assert row["inquiry_status"] == "approved" and row["inquiry_rev"].startswith("v")
    # 驳回 + 删除 + 读取
    r = tc.post(f"/api/lessons/{lid}/inquiry/analyses/{new_id}/reject",
                json={"note": "证据不足"}, headers=H)
    assert r.status_code == 200
    r = tc.get(f"/api/lessons/{lid}/inquiry/analyses", headers=H)
    st = {a["card_id"]: a["status"] for a in r.json()["analyses"]}
    assert st[new_id] == "rejected"
    r = tc.delete(f"/api/lessons/{lid}/inquiry/analyses/{new_id}", headers=H)
    assert r.status_code == 200
    r = tc.get(f"/api/inquiry/cards/{old_id}", headers=H)  # inquiry_router 挂 require_admin
    assert r.status_code == 200 and r.json()["content"] == "正文"
    print("[33] inquiry 管理端 OK（approve 同视角下线 + promote 盖章 + reject/delete/读取）")

    # 论证卡提交：补 inquiry_json（深度探究就绪态）+ 2 条素材（红线：≥2 条证据含反对）
    cb_client.update("lessons", filters={"id": f"eq.{lid}"},
                     payload={"inquiry_json": {"stances": [], "cards": []}})
    # LLM 连通性不属于本批次验证范围（agents 层与驱动无关）：patch 掉学生文本适宜性审核
    from app.agents import roles as _roles
    _orig_suit = _roles.suitability_check
    _roles.suitability_check = lambda *a, **k: None
    ids = [cb_client.insert("sources", [{
        "lesson_id": lid, "title": f"素材{i}", "author": "a", "excerpt": "正文" * 10,
        "url": "https://x", "voteup": 10, "authority_level": 2}])[0]["id"] for i in range(2)]
    r = tc.post(f"/api/lessons/{lid}/inquiry/cards", headers=H, json={
        "student_name": "学生", "stance": "立场", "claim": "主张",
        "evidences": [{"source_idx": 0, "side": "support", "reason": "佐证"},
                      {"source_idx": 1, "side": "against", "reason": "反证回应"}]})
    assert r.status_code == 201, r.text
    cid2 = r.json()["card_id"]
    card = cb_client.select("inquiry_cards", filters={"id": f"eq.{cid2}"})[0]
    assert card["origin"] == "student" and len(card["evidence_json"]["evidences"]) == 2
    r = tc.get(f"/api/inquiry/cards/{cid2}", headers=H)
    ev = r.json()["evidences"]
    assert ev[0]["title"] == "素材0" and ev[1]["side"] == "against"
    # 红线：无反对证据 → 400
    r = tc.post(f"/api/lessons/{lid}/inquiry/cards", headers=H, json={
        "student_name": "s", "stance": "x", "claim": "y",
        "evidences": [{"source_idx": 0, "side": "support", "reason": "r"},
                      {"source_idx": 1, "side": "support", "reason": "r"}]})
    assert r.status_code == 400
    print("[34] 论证卡提交 OK（红线校验 + 素材标题注入）")

    _roles.suitability_check = _orig_suit  # 恢复
    # zhihu 配额（quota_increment RPC 复用）
    from app.tools import zhihu_client
    left0 = zhihu_client.quota_left()
    zhihu_client._consume(2)
    assert zhihu_client.quota_left() == left0 - 2
    cb_client.delete("quota_counters", filters={"key": "eq.zhihu_search"})
    print("[35] zhihu 配额 OK（quota_left 读 + _consume RPC）")

    # 清理：lessons 删行（FK CASCADE 清 play_sessions/inquiry_cards）+ analyze 配额键
    delete_lesson(lid)
    cb_client.delete("quota_counters", filters={"key": "like.analyze:pilot-user:*"})
    assert cb_client.select("play_sessions", filters={"lesson_id": f"eq.{lid}"}) == []
    print("[22] B3 探针已清理（FK CASCADE 生效）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
