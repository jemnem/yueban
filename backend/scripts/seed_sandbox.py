#!/usr/bin/env python3
"""种子脚本：把 demo 数据集（赤壁之战）写入 SQLite 作为 ready 课件 + sandbox_json，
用于端到端验证 /sandbox 前端渲染。用法：.venv/bin/python scripts/seed_sandbox.py"""
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import SessionLocal, init_db  # noqa: E402
from app.models import Lesson, Source  # noqa: E402


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def main() -> None:
    init_db()
    import subprocess
    demo = ROOT.parent / "sandbox-event-chibi.js"
    raw = subprocess.run(["node", "-e",
        "globalThis.EVENTS={};const fs=require('fs');eval(fs.readFileSync(process.argv[1],'utf8'));"
        "const d=JSON.parse(JSON.stringify(EVENTS.chibi));"
        "d.nodes=Object.entries(d.nodes).map(([id,n])=>({id,...n}));"
        "process.stdout.write(JSON.stringify(d))", str(demo)],
        capture_output=True, text=True, check=True)
    data = json.loads(raw.stdout)
    data.setdefault("review", [])
    data.setdefault("review_marks", [])
    topic = "赤壁之战"

    with SessionLocal() as s:
        lesson = Lesson(topic=topic, status="ready", created_at=now(), updated_at=now())
        lesson.content_json = {"theme": "tang"}
        lesson.sandbox_json = data
        lesson.sandbox_status = "ready"
        s.add(lesson)
        s.flush()
        # 种 3 条演示素材供溯源徽标
        for i, t in enumerate(["赤壁之战考辨：曹操兵力与疫病", "孙刘联盟的形成过程", "黄盖诈降与火攻的史料链"]):
            s.add(Source(lesson_id=lesson.id, url=f"https://example.com/{i}", author=f"答主{i}",
                         title=t, excerpt=f"《{t}》的回答摘录：本答案依据《三国志》相关记载展开……",
                         voteup=1200 - i * 300, authority_level=4 - (i % 2), fetched_at=now()))
        s.commit()
        print(f"seeded lesson {lesson.id}")


if __name__ == "__main__":
    main()
