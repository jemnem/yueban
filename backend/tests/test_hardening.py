"""P0/P1 修复批次回归：原子抢占守卫、采集哨兵、删除级联、画布版本乐观锁、登录锁定、分析配额"""
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.deps import require_admin
from app.api.nonces import MIN_PLAY_SECONDS, sign_nonce
from app.db import SessionLocal
from app.main import app
from app.models import GenerationTask, InquiryCard, Lesson, PlaySession, uid, utcnow

client = TestClient(app)


@pytest.fixture(autouse=True)
def clean_and_restore_auth():
    app.dependency_overrides.pop(require_admin, None)  # 用真实登录墙的用例照 test_stats 模式恢复
    yield
    app.dependency_overrides[require_admin] = lambda: None
    with SessionLocal() as s:
        for m in (PlaySession, InquiryCard, GenerationTask, Lesson):
            s.query(m).delete()
        s.commit()


def _lesson(**kw) -> str:
    fields = dict(status="approved", script_status="", sandbox_status="", inquiry_status="")
    fields.update(kw)
    with SessionLocal() as s:
        lesson = Lesson(id=uid(), topic="守卫测试包",
                        created_at=utcnow().isoformat(), updated_at=utcnow().isoformat(), **fields)
        s.add(lesson)
        s.commit()
        return lesson.id


def _login():
    return client.post("/api/auth/login", json={"username": "admin", "password": "testpass"}).json()["token"]


def _add_sources(lid: str, n: int = 5) -> None:
    """素材底座就绪（沙盘/剧本杀/探究的 ≥5 条前置闸门）"""
    from app.models import Source

    with SessionLocal() as s:
        for i in range(n):
            s.add(Source(lesson_id=lid, url=f"https://example.com/{lid}/{i}", title=f"素材{i}"))
        s.commit()


H = lambda: {"Authorization": f"Bearer {_login()}"}  # noqa: E731


def test_generate_script_atomic_claim(monkeypatch):
    """并发双触发：第二次 POST 必须 409（原子 UPDATE 守卫），而不是双流水线开跑"""
    monkeypatch.setattr("app.pipeline.script_runner.run_script_pipeline", lambda lid: None)
    lid = _lesson()
    _add_sources(lid)
    assert client.post(f"/api/lessons/{lid}/script", headers=H()).status_code == 202
    assert client.post(f"/api/lessons/{lid}/script", headers=H()).status_code == 409


def test_generate_sandbox_inquiry_atomic_claim(monkeypatch):
    monkeypatch.setattr("app.pipeline.sandbox_runner.run_sandbox_pipeline", lambda lid: None)
    monkeypatch.setattr("app.pipeline.inquiry_runner.run_inquiry_pipeline", lambda lid: None)
    lid = _lesson()
    _add_sources(lid)
    assert client.post(f"/api/lessons/{lid}/sandbox", headers=H()).status_code == 202
    assert client.post(f"/api/lessons/{lid}/sandbox", headers=H()).status_code == 409
    lid2 = _lesson()
    _add_sources(lid2)
    assert client.post(f"/api/lessons/{lid2}/inquiry", headers=H()).status_code == 202
    assert client.post(f"/api/lessons/{lid2}/inquiry", headers=H()).status_code == 409


def test_generate_main_flow_atomic_claim(monkeypatch):
    monkeypatch.setattr("app.api.lessons.run_pipeline", lambda lid, ids: None)  # lessons.py 顶部直接引用，需打在引用方
    lid = _lesson(status='draft')  # spec: product-review-gate——仅 draft/failed 可触发主流程生成
    with SessionLocal() as s:  # generate 需至少一条未剔除素材
        from app.models import Source
        s.add(Source(lesson_id=lid, url="https://example.com/a", fetched_at=utcnow().isoformat()))
        s.commit()
    assert client.post(f"/api/lessons/{lid}/generate", json={}, headers=H()).status_code == 202
    assert client.post(f"/api/lessons/{lid}/generate", json={}, headers=H()).status_code == 409


def test_acquire_sentinel_claim_and_stale_cleanup(monkeypatch):
    monkeypatch.setattr("app.pipeline.acquisition_runner.run_acquisition", lambda lid, model: None)
    lid = _lesson()
    h = H()
    # 在途哨兵（stage=299 running）→ 409
    with SessionLocal() as s:
        s.add(GenerationTask(lesson_id=lid, stage=299, status="running", started_at=utcnow().isoformat()))
        s.commit()
    r = client.post(f"/api/lessons/{lid}/acquire", json={"model": "fast"}, headers=h)
    assert r.status_code == 409
    # 超 30 分钟的崩溃残留哨兵 → 自动清理并放行
    with SessionLocal() as s:
        row = s.scalar(select(GenerationTask).where(GenerationTask.stage == 299))
        row.started_at = (utcnow() - __import__("datetime").timedelta(minutes=31)).isoformat()
        s.commit()
    r = client.post(f"/api/lessons/{lid}/acquire", json={"model": "fast"}, headers=h)
    assert r.status_code == 202
    # TestClient 同步执行后台任务，job 的 finally 应已收回哨兵
    with SessionLocal() as s:
        assert s.scalar(select(GenerationTask).where(GenerationTask.stage == 299)) is None


def test_delete_lesson_cascades_inquiry_cards_and_guards_generating():
    lid = _lesson()
    with SessionLocal() as s:
        s.add(InquiryCard(id=uid(), lesson_id=lid, student_name="学生甲", stance="立场",
                          claim="论点", evidence_json=[], created_at=utcnow().isoformat()))
        s.commit()
    r = client.delete(f"/api/lessons/{lid}", headers=H())
    assert r.status_code == 200
    with SessionLocal() as s:
        assert s.scalar(select(InquiryCard).where(InquiryCard.lesson_id == lid)) is None  # 级联补全
    # 附属产物生成中 → 409 拒删（后台任务写库不受删除竞态破坏）
    lid2 = _lesson(script_status="generating")
    assert client.delete(f"/api/lessons/{lid2}", headers=H()).status_code == 409


def test_canvas_version_optimistic_lock():
    """画布乐观锁改用 script_version：错版本 409；保存成功回填新版本，后续保存冲突仍可检出"""
    from script_fixtures import make_script
    lid = _lesson(script_status="approved", script_json=make_script(),
                  content_json={"sections": [
                      {"dim": "时间", "fact": [{"text": "755 年安史之乱爆发"}, {"text": "756 年马嵬之变"},
                                               {"text": "757 年睢阳之围"}]}]})
    with SessionLocal() as s:
        from app.models import Source
        s.add(Source(lesson_id=lid, url="https://example.com/a", fetched_at=utcnow().isoformat()))
        s.commit()
    h = H()
    # getScript 下发版本号
    d = client.get(f"/api/lessons/{lid}/script", headers=h).json()
    assert d["script_version"] == 0
    # 错版本 → 409
    r = client.put(f"/api/lessons/{lid}/script/canvas", json={"script": make_script(), "base_version": 7}, headers=h)
    assert r.status_code == 409
    # 正确版本 + 合法结构（现成 fixture）→ 保存成功并返回递增后的版本号
    script = make_script()
    r = client.put(f"/api/lessons/{lid}/script/canvas", json={"script": script, "base_version": 0}, headers=h)
    assert r.status_code == 200 and r.json().get("script_version") == 1, r.text[:300]
    # 第二次保存仍带版本检测：旧版本号 → 409（旧实现此处会静默覆盖）
    r = client.put(f"/api/lessons/{lid}/script/canvas", json={"script": script, "base_version": 0}, headers=h)
    assert r.status_code == 409
    r = client.put(f"/api/lessons/{lid}/script/canvas", json={"script": script, "base_version": 1}, headers=h)
    assert r.status_code == 200 and r.json()["script_version"] == 2


def test_generate_resets_stage_rows(monkeypatch):
    """进度条清零修复：新一轮触发清空上一轮工序行，SSE/轮询不再重放旧 done"""
    monkeypatch.setattr("app.api.lessons.run_pipeline", lambda lid, ids: None)
    lid = _lesson(status='draft')  # spec: product-review-gate——仅 draft/failed 可触发主流程生成
    with SessionLocal() as s:
        from app.models import Source
        s.add(Source(lesson_id=lid, url="https://example.com/a", fetched_at=utcnow().isoformat()))
        s.add(GenerationTask(lesson_id=lid, stage=3, status="done", started_at=utcnow().isoformat()))
        s.commit()
    assert client.post(f"/api/lessons/{lid}/generate", json={}, headers=H()).status_code == 202
    with SessionLocal() as s:
        rows = s.scalars(select(GenerationTask).where(
            GenerationTask.lesson_id == lid, GenerationTask.stage < 100)).all()
        assert not rows  # 旧工序行已在触发时清空（job 补丁为 no-op，不会重建）


def test_login_lockout_after_failures():
    """爆破防护：窗口内连续失败达阈值 → 429 锁定；正确密码在锁定期内同样拒绝"""
    import app.api.auth as auth_mod
    auth_mod._login_failures.clear()
    auth_mod._lockout_until = 0.0
    try:
        for _ in range(10):
            r = client.post("/api/auth/login", json={"username": "admin", "password": "wrong"})
            assert r.status_code == 401
        assert client.post("/api/auth/login", json={"username": "admin", "password": "testpass"}).status_code == 429
        assert auth_mod._lockout_until > time.time()
        # 手动过期锁定 → 恢复正常登录
        auth_mod._lockout_until = 0.0
        auth_mod._login_failures.clear()
        assert client.post("/api/auth/login", json={"username": "admin", "password": "testpass"}).status_code == 200
    finally:
        auth_mod._lockout_until = 0.0
        auth_mod._login_failures.clear()


def test_analyze_quota_counts_and_blocks():
    """P0-2：带 user_key 的分析请求计数，超限 429（不触达 LLM——门禁在路由入口）。
    新顺序：published → 完局 → 探究就绪 → 配额，故夹具需满足探究就绪。"""
    lid = _lesson(is_published=True, inquiry_status="approved",
                  inquiry_json={"cards": []})
    key = "quota-user"
    # 完局门槛先过（verified 行），否则 403 先于配额
    with SessionLocal() as s:
        s.add(PlaySession(id=uid(), lesson_id=lid, session_type="script", channel="web",
                          user_id=key, abandon_node="", verified=True,
                          created_at=utcnow().isoformat()))
        s.commit()
    from app.api import play as play_mod
    try:
        # 压满当日配额（直接操纵计数器，避免真实调用 LLM 流）
        from app.db import SessionLocal as SL
        from app.models import QuotaCounter
        day = utcnow().date().isoformat()
        with SL() as s:
            s.add(QuotaCounter(key=f"analyze:{key}:{day}", count=play_mod._ANALYZE_DAILY_LIMIT))
            s.commit()
        r = client.get(f"/api/play/{lid}/inquiry/analyze/stream",
                       params={"angle": "平民"}, headers={"x-user-key": key})
        assert r.status_code == 429
    finally:
        with SessionLocal() as s:
            for row in s.scalars(select(QuotaCounter)).all():
                s.delete(row)
            s.commit()


def test_nonce_min_play_window():
    """nonce 时窗下限：刚签发的 nonce（age < MIN_PLAY_SECONDS）不能定谳 verified"""
    from app.api.nonces import verify_nonce
    lid, key = "l1", "u1"
    fresh = sign_nonce(lid, key)  # ts=now
    assert verify_nonce(fresh, lid, key) is False  # age≈0 < 30s
    aged = sign_nonce(lid, key, ts=int(time.time()) - MIN_PLAY_SECONDS - 1)
    assert verify_nonce(aged, lid, key) is True


def test_user_identity_bind_idempotent():
    """PG 唯一约束：同一 (anon_uuid, provider, zhihu_user_id) 重复绑定只留一行（oauth 回调幂等）"""
    from sqlalchemy import func, select
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from app.models import UserIdentity, utcnow
    pair = {"anon_uuid": "anon-idem", "provider": "zhihu", "zhihu_user_id": "zhihu-1"}
    with SessionLocal() as s:
        for _ in range(2):  # 模拟并发双回调：第二次冲突被跳过
            s.execute(pg_insert(UserIdentity)
                      .values(id=uid(), bound_at=utcnow(), **pair)
                      .on_conflict_do_nothing(index_elements=["anon_uuid", "provider", "zhihu_user_id"]))
        s.commit()
        assert s.scalar(select(func.count()).select_from(UserIdentity).where(
            UserIdentity.anon_uuid == pair["anon_uuid"])) == 1


def test_startup_cleanup_spares_fresh_running_tasks():
    """多 worker 互不误杀：新 running 行保留，仅超 30 分钟残留与 pending 被标 failed"""
    from datetime import timedelta
    from app.main import cleanup_interrupted_tasks
    lid = _lesson()
    fresh_lid = _lesson()
    with SessionLocal() as s:
        s.add(GenerationTask(lesson_id=lid, stage=1, status="running",
                             started_at=utcnow() - timedelta(minutes=31)))  # 崩溃残留
        s.add(GenerationTask(lesson_id=lid, stage=2, status="pending"))  # 未起跑
        s.add(GenerationTask(lesson_id=fresh_lid, stage=1, status="running",
                             started_at=utcnow()))  # 其他 worker 正在跑
        s.commit()
    cleanup_interrupted_tasks()
    with SessionLocal() as s:
        by = {(t.lesson_id, t.stage): t.status for t in s.scalars(select(GenerationTask).where(
            GenerationTask.lesson_id.in_([lid, fresh_lid])))}
        assert by[(lid, 1)] == "failed"      # 崩溃残留清理
        assert by[(lid, 2)] == "failed"      # pending 未起跑清理
        assert by[(fresh_lid, 1)] == "running"  # 其他 worker 的新任务不被误杀
