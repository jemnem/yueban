"""剔除=全面退出（tasks 7.3）：S1 沙盘 / S2 剧本杀 / S3 深度探究 runner 的素材查询同样排除 excluded 素材"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agents import roles
from app.db import SessionLocal
from app.models import GenerationTask, Lesson, Source
from app.pipeline import inquiry_runner, sandbox_runner, script_runner

TS = "2026-01-01T00:00:00+00:00"


def _lesson_ready():
    with SessionLocal() as s:
        lesson = Lesson(topic="洋务运动", status="approved", mode="open", content_json={"sections": []},
                        created_at=TS, updated_at=TS)
        s.add(lesson)
        s.commit()
        return lesson.id


def _sources(lesson_id, n):
    ids = []
    with SessionLocal() as s:
        for i in range(n):
            src = Source(lesson_id=lesson_id, external_id=f"ext-{i}", url=f"https://zhuanlan.zhihu.com/p/8{i}",
                         author=f"作者{i}", title=f"洋务运动史料{i}", excerpt=f"片段{i}", voteup=10,
                         authority_level=4, content_hash=f"h{i}", fetched_at=TS)
            s.add(src)
            s.flush()
            ids.append(src.id)
        s.commit()
    return ids


def _exclude(source_id):
    with SessionLocal() as s:
        s.get(Source, source_id).excluded = True
        s.commit()


def _task(lesson_id, stage):
    with SessionLocal() as s:
        return s.query(GenerationTask).filter_by(lesson_id=lesson_id, stage=stage).one()


def test_sandbox_runner_excludes(monkeypatch):
    """5 条素材剔除 1 条 → 沙盘素材守卫按 4 条计数（素材不足 < 5）"""
    lesson_id = _lesson_ready()
    ids = _sources(lesson_id, 5)
    _exclude(ids[0])
    sandbox_runner.run_sandbox_pipeline(lesson_id)
    assert "素材不足（4 < 5）" in _task(lesson_id, 101).error


def test_script_runner_excludes():
    """5 条素材剔除 1 条 → 剧本杀素材守卫按 4 条计数"""
    lesson_id = _lesson_ready()
    ids = _sources(lesson_id, 5)
    _exclude(ids[0])
    script_runner.run_script_pipeline(lesson_id)
    assert "素材不足（4 < 5）" in _task(lesson_id, 400).error


def test_inquiry_runner_excludes(monkeypatch):
    """2 条素材剔除 1 条 → 证据卡包仅收到未剔除素材"""
    lesson_id = _lesson_ready()
    ids = _sources(lesson_id, 2)
    _exclude(ids[0])
    captured = {}

    def fake_pkg(course, sources, teacher_note="", current=None):
        captured["n"] = len(sources)
        return {"stances": []}

    monkeypatch.setattr(roles, "inquiry_package", fake_pkg)
    inquiry_runner.run_inquiry_pipeline(lesson_id)
    assert captured["n"] == 1
    assert "立场数不足" in _task(lesson_id, 201).error
