"""自定义素材端点 + 全文预览端点测试"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import hashlib

from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.main import app
from app.models import Lesson, Source
from app.tools import zhihu_client

client = TestClient(app)


def _make_lesson():
    with SessionLocal() as s:
        lesson = Lesson(topic="洋务运动", status="draft", mode="open",
                        created_at="2026-01-01T00:00:00+00:00", updated_at="2026-01-01T00:00:00+00:00")
        s.add(lesson)
        s.commit()
        return lesson.id


def _make_source(lesson_id, url="https://www.zhihu.com/q/1", excerpt="摘录" * 100):
    with SessionLocal() as s:
        src = Source(lesson_id=lesson_id, external_id="ext-1", url=url, author="作者",
                     title="标题", excerpt=excerpt, voteup=10, authority_level=4,
                     content_hash="h", fetched_at="2026-01-01T00:00:00+00:00")
        s.add(src)
        s.commit()
        return src.id


def _get_src(source_id):
    with SessionLocal() as s:
        return s.get(Source, source_id)


# ---------- custom 端点 ----------

def test_custom_source_created():
    lesson_id = _make_lesson()
    text = "教师自备的洋务运动讲义全文，始于1861年。"
    resp = client.post(f"/api/lessons/{lesson_id}/sources/custom",
                       json={"title": "讲义一", "text": text})
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert data["id"] > 0
    assert data["title"] == "讲义一"
    assert data["author"] == "教师自备"
    assert data["url"] == ""
    assert data["excerpt"] == text[:120]
    assert data["authority_level"] == 3
    assert data["voteup"] == 0
    row = _get_src(data["id"])
    assert row.lesson_id == lesson_id
    assert row.excerpt == text
    assert row.content_hash == hashlib.sha256(text.encode()).hexdigest()
    assert row.fetched_at


def test_custom_source_title_missing_400():
    lesson_id = _make_lesson()
    resp = client.post(f"/api/lessons/{lesson_id}/sources/custom", json={"text": "正文"})
    assert resp.status_code == 400
    resp = client.post(f"/api/lessons/{lesson_id}/sources/custom", json={"title": "x" * 201, "text": "正文"})
    assert resp.status_code == 400


def test_custom_source_text_missing_400():
    lesson_id = _make_lesson()
    assert client.post(f"/api/lessons/{lesson_id}/sources/custom", json={"title": "t"}).status_code == 400
    assert client.post(f"/api/lessons/{lesson_id}/sources/custom",
                       json={"title": "t", "text": "x" * 20001}).status_code == 400


def test_custom_source_authority_out_of_range_400():
    lesson_id = _make_lesson()
    for bad in (0, 5, "high"):
        resp = client.post(f"/api/lessons/{lesson_id}/sources/custom",
                           json={"title": "t", "text": "正文", "authority_level": bad})
        assert resp.status_code == 400


def test_custom_source_lesson_not_found_404():
    resp = client.post("/api/lessons/no-such-lesson/sources/custom",
                       json={"title": "t", "text": "正文"})
    assert resp.status_code == 404


# ---------- generate 勾选校验 ----------

def test_generate_requires_source_ids():
    """缺省/空勾选走「全部未剔除」路径；该课件无素材 → 400 无可用水素材（spec 7.2 语义升级）"""
    lesson_id = _make_lesson()
    r1 = client.post(f"/api/lessons/{lesson_id}/generate", json={})
    r2 = client.post(f"/api/lessons/{lesson_id}/generate", json={"source_ids": []})
    r3 = client.post(f"/api/lessons/{lesson_id}/generate", json={"source_ids": ["a", "b"]})
    assert {r.status_code for r in (r1, r2, r3)} == {400}
    assert all("无可用水素材" in r.json()["detail"] for r in (r1, r2, r3))
    with SessionLocal() as s:
        assert s.get(Lesson, lesson_id).status == "draft"


# ---------- fulltext 端点 ----------

def test_fulltext_custom_source_fallback_excerpt():
    lesson_id = _make_lesson()
    text = "自定义素材全文，无 url。" * 30  # 超过 120 字，验证回退是全量 excerpt
    sid = _make_source(lesson_id, url="", excerpt=text)
    resp = client.get(f"/api/lessons/{lesson_id}/sources/{sid}/fulltext")
    assert resp.status_code == 200
    data = resp.json()
    assert data["fallback"] is True
    assert data["content"] == text


def test_fulltext_fetch_success(monkeypatch):
    lesson_id = _make_lesson()
    sid = _make_source(lesson_id, url="https://www.zhihu.com/q/ok")
    monkeypatch.setattr(zhihu_client, "fetch_full_text", lambda url: "知乎原页正文")
    resp = client.get(f"/api/lessons/{lesson_id}/sources/{sid}/fulltext")
    assert resp.status_code == 200
    data = resp.json()
    assert data == {"content": "知乎原页正文", "fallback": False}


def test_fulltext_fetch_none_fallback_full_excerpt(monkeypatch):
    lesson_id = _make_lesson()
    text = "抓取失败回退摘录" * 50
    sid = _make_source(lesson_id, url="https://www.zhihu.com/q/fail", excerpt=text)
    monkeypatch.setattr(zhihu_client, "fetch_full_text", lambda url: None)
    resp = client.get(f"/api/lessons/{lesson_id}/sources/{sid}/fulltext")
    data = resp.json()
    assert data["fallback"] is True
    assert data["content"] == text


def test_fulltext_source_not_in_lesson_404(monkeypatch):
    lesson_id = _make_lesson()
    other_lesson = _make_lesson()
    sid = _make_source(other_lesson, url="https://www.zhihu.com/q/x")
    resp = client.get(f"/api/lessons/{lesson_id}/sources/{sid}/fulltext")
    assert resp.status_code == 404


def test_fulltext_fetch_exception_fallback(monkeypatch):
    lesson_id = _make_lesson()
    text = "异常回退摘录" * 50
    sid = _make_source(lesson_id, url="https://www.zhihu.com/q/boom", excerpt=text)

    def boom(url):
        raise RuntimeError("网络错误")

    monkeypatch.setattr(zhihu_client, "fetch_full_text", boom)
    resp = client.get(f"/api/lessons/{lesson_id}/sources/{sid}/fulltext")
    data = resp.json()
    assert data["fallback"] is True
    assert data["content"] == text


def test_exclude_source_toggle_and_filtering():
    """剔除端点：标记/恢复 + 候选列表与缺省生成过滤（不删行）。"""
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db import SessionLocal
    from app.models import Lesson, Source

    client = TestClient(app)
    with SessionLocal() as s:
        lesson = Lesson(topic="剔除测试", status="draft", created_at="now", updated_at="now")
        s.add(lesson)
        s.flush()
        sid_rows = [Source(lesson_id=lesson.id, url=f"u{i}", author="a", title=f"t{i}", excerpt=f"e{i}",
                           voteup=0, authority_level=4, content_hash=f"h{i}", fetched_at="now")
                    for i in range(3)]
        for r in sid_rows:
            s.add(r)
        s.commit()
        lid, sids = lesson.id, [r.id for r in sid_rows]

    # 剔除第 1 条
    r = client.patch(f"/api/lessons/{lid}/sources/{sids[0]}/exclude", json={"excluded": True})
    assert r.status_code == 200 and r.json() == {"id": sids[0], "excluded": True}
    # 候选列表不再含剔除行
    ids = [c["id"] for c in client.get(f"/api/lessons/{lid}/sources").json()["candidates"]]
    assert sids[0] not in ids and sids[1] in ids
    # 恢复
    r = client.patch(f"/api/lessons/{lid}/sources/{sids[0]}/exclude", json={"excluded": False})
    assert r.json()["excluded"] is False
    ids = [c["id"] for c in client.get(f"/api/lessons/{lid}/sources").json()["candidates"]]
    assert sids[0] in ids
    # 404：素材不属于该课件
    r = client.patch(f"/api/lessons/other-lesson/sources/{sids[0]}/exclude", json={"excluded": True})
    assert r.status_code == 404

    with SessionLocal() as s:
        for r2 in sid_rows:
            s.delete(r2)
        s.delete(s.get(Lesson, lid))
        s.commit()
