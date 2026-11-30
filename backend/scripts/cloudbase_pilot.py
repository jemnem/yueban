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

    # 清理：lessons 删行（FK CASCADE 清 play_sessions/inquiry_cards）+ analyze 配额键
    delete_lesson(lid)
    cb_client.delete("quota_counters", filters={"key": "like.analyze:pilot-user:*"})
    assert cb_client.select("play_sessions", filters={"lesson_id": f"eq.{lid}"}) == []
    print("[22] B3 探针已清理（FK CASCADE 生效）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
