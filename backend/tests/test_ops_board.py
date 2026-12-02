"""ops-mvp1 数据看板测试（原型 pane-board）：课题排行 + 角色展开 + 同口径 + 样本灰显"""
import pytest
from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.main import app
from app.models import PlaySession, utcnow
from app.ops import draft as draft_mod
from tests.ops_scene import add_rule, build_standard_scene

client = TestClient(app)

_CARD = {"title": "t", "diagnosis": "d", "revision_brief": "b", "expected_effect": "e"}


@pytest.fixture(autouse=True)
def _scene(monkeypatch):
    monkeypatch.setattr(draft_mod, "chat_json", lambda *a, **k: dict(_CARD))
    with SessionLocal() as s:
        from app.models import OpsRule
        s.query(OpsRule).delete()
        s.commit()
        add_rule(s)
        build_standard_scene(s)
        # 附加：导读/沙盘/探究各一条 + admin 渠道一条 + 匿名一条（三产物列与 dashboard 同口径：全量计入）
        base = utcnow()
        for i, (u, st, ch) in enumerate([
            ("u-g", "guide", "web"), ("u-s", "sandbox", "web"), ("u-i", "inquiry", "web"),
            ("u-a", "sandbox", "admin"), ("", "sandbox", "web"),
        ]):
            s.add(PlaySession(id=f"pb-x{i}", lesson_id="LAAA", session_type=st,
                              channel=ch, user_id=u, character_id="",
                              abandon_node="" if st in ("guide", "inquiry") else "1",
                              dwell_total_ms=1000, created_at=base))
        s.commit()
    yield


def test_board_rows_and_counts():
    r = client.get("/api/ops/board", params={"days": 7})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["min_sample"] == 10
    rows = {row["lesson_id"]: row for row in data["lessons"]}
    # 排行第一：开局最多
    assert data["lessons"][0]["lesson_id"] == "LCCC"
    hm = rows["LAAA"]
    assert hm["topic"] == "虎门销烟"
    assert hm["script_opens"] == 20 and hm["script_finished"] == 14 and hm["script_rate"] == 70.0
    assert hm["guide_opens"] == 1 and hm["sandbox_opens"] == 3 and hm["inquiry_opens"] == 1  # 三产物列含 admin/匿名（与 dashboard 同口径）
    lc = rows["LCCC"]
    assert lc["script_opens"] == 53 and lc["script_rate"] == 35.8
    # 角色展开：按样本降序，样本 <10 灰显标记
    assert [c["id"] for c in lc["chars"]] == ["charA", "charB"]
    assert lc["chars"][0]["low_sample"] is False
    assert lc["chars"][1]["rate"] == round(5 / 13 * 100, 1)
    assert lc["chars"][1]["low_sample"] is False  # charB n=13 达标


def test_board_low_sample_flag():
    with SessionLocal() as s:
        s.add(PlaySession(id="pb-low", lesson_id="LAAA", session_type="script", channel="web",
                          user_id="u-low1", character_id="char_z", abandon_node="1",
                          dwell_total_ms=1000, created_at=utcnow()))
        s.add(PlaySession(id="pb-low2", lesson_id="LAAA", session_type="script", channel="web",
                          user_id="u-low2", character_id="char_z", abandon_node="",
                          dwell_total_ms=1000, created_at=utcnow()))
        s.commit()
    data = client.get("/api/ops/board", params={"days": 7}).json()
    la = next(r for r in data["lessons"] if r["lesson_id"] == "LAAA")
    cz = next(c for c in la["chars"] if c["id"] == "char_z")
    assert cz["n"] == 2 and cz["low_sample"] is True  # 样本不足灰显（原型 * 标注）


def test_board_range_validation():
    assert client.get("/api/ops/board", params={"days": 5}).status_code == 422
    r = client.get("/api/ops/board", params={"window_start": "2026-01-01T00:00:00",
                                             "window_end": "2026-01-08T00:00:00"})
    assert r.status_code == 200 and r.json()["window"]["days"] == 7
    # 窗口外数据不计入
    data = client.get("/api/ops/board", params={"window_start": "2026-01-01T00:00:00",
                                                "window_end": "2026-01-02T00:00:00"}).json()
    assert data["lessons"] == []
