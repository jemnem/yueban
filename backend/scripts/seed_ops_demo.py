#!/usr/bin/env python3
"""运营闭环 MVP-1 演示种子：本地 PG 写入近 14 天剧本杀游玩局（含 character_id）。

构造《虎门销烟》课题完局率 42%，角色义律 38.5%（5/13）显著落后林则徐 70%——
配合另外两个同类课题（洋务运动 70% / 甲午海战 65%）满足「同类 ≥3 才比中位数」的规则门槛。

用法：cd backend && .venv/bin/python scripts/seed_ops_demo.py [--clean]
之后演示链路：管理端运营中心「运行洞察」→ 采纳 → 产物页过审 → 上架 → 14 天后回执。
"""
import sys
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import SessionLocal, init_db  # noqa: E402
from app.models import Lesson, OpsRule, PlaySession, Source, utcnow  # noqa: E402

WINDOW_DAYS = 14

# 演示素材（虎门销烟）：管线要求 ≥5 条；仅用于演示链路，正式课件请走真实采集
DEMO_SOURCES = [
    ("虎门销烟始末：林则徐的禁烟措施", "1839 年林则徐奉旨禁烟，在虎门海滩当众销毁鸦片……", 4, 3200),
    ("义律与鸦片战争前夜的交涉", "英方驻华商务总监督义律在禁烟运动中的照会与应对……", 3, 2100),
    ("虎门销烟的历史背景与经过", "道光十九年，两广总督邓廷桢配合林则徐收缴鸦片……", 3, 1800),
    ("鸦片流入与白银外流的账目考证", "据粤海关档案，1838 年鸦片输入达四万箱……", 4, 2600),
    ("销烟池与石灰海水法的工艺记载", "《虎门销烟记》载：以石灰卤水浸化烟土……", 2, 900),
    ("林则徐致外国人书与禁烟布告", "林则徐《谕各国夷人呈缴烟土稿》原件拓片释文……", 4, 1500),
]

# 课题：id 固定便于重复执行幂等；角色 id ≤32 字符
LESSONS = [
    # (id, topic, mode, [(char_id, name, n, finished)])
    ("opsdemo_hm", "虎门销烟", "textbook", [
        ("char_lin", "林则徐", 20, 14),   # 70%
        ("char_yi", "义律", 13, 5),       # 38.5% ← 行动卡目标
        ("", "", 12, 0),                  # 旧客户端缺角色局：稀释课题率 → 42.2%
    ]),
    ("opsdemo_yw", "洋务运动", "textbook", [("char_zl", "李鸿章", 20, 14)]),   # 70%
    ("opsdemo_jw", "甲午海战", "textbook", [("char_ds", "丁汝昌", 20, 13)]),      # 65%
]


def ensure_rule(s) -> None:
    if s.query(OpsRule).filter(OpsRule.rule_key == "completion_rate_lag",
                               OpsRule.is_current.is_(True)).first() is None:
        s.add(OpsRule(rule_key="completion_rate_lag", rule_version=1,
                      signal="completion_rate",
                      params={"lesson_gap_pp": 10, "sibling_gap_pp": 15},
                      min_sample=10, insight_type="action", enabled=True, is_current=True))
        s.commit()
        print("seeded rule completion_rate_lag v1")


def seed_sessions(s, lesson_id: str, char_id: str, n: int, finished: int) -> None:
    """近 7 天逐日铺开（7/14/30 天窗口均可命中样本门槛）：
    每 user 一局（首次尝试口径天然成立），学号式确定性 id 便于清理"""
    now = utcnow()
    for i in range(n):
        created = now - timedelta(days=(i % 7),
                                  hours=(i * 3) % 24, minutes=(i * 17) % 60)
        s.add(PlaySession(
            id=f"sd_{lesson_id[-8:]}_{(char_id or 'noc')[-8:]}_{i:03d}",
            lesson_id=lesson_id, session_type="script", channel="web",
            user_id=f"stu-{lesson_id[-6:]}-{(char_id or 'noc')[-6:]}-{i:03d}",
            character_id=char_id,
            abandon_node="" if i < finished else str((i % 3) + 1),
            dwell_total_ms=60000 + i * 1000, created_at=created))


def main() -> None:
    clean = "--clean" in sys.argv
    init_db()
    with SessionLocal() as s:
        if clean:
            n = s.query(PlaySession).filter(
                PlaySession.lesson_id.in_([lid for lid, *_ in LESSONS])).delete(
                synchronize_session=False)
            s.query(Lesson).filter(Lesson.id.in_([lid for lid, *_ in LESSONS])).delete(
                synchronize_session=False)
            s.commit()
            print(f"cleaned {n} demo sessions + lessons")
        ensure_rule(s)
        total = 0
        for lid, topic, mode, chars in LESSONS:
            if s.get(Lesson, lid) is not None:
                print(f"skip {lid}（已存在，--clean 可重建）")
                continue
            chars_json = [{"id": cid, "name": name} for cid, name, *_ in chars if cid]
            s.add(Lesson(id=lid, topic=topic, mode=mode, dynasty="qing",
                         description=f"{topic}（运营闭环演示课题）",
                         is_published=True, published_at=utcnow(),
                         script_status="approved",
                         script_json={"meta": {"title": topic}, "characters": chars_json}))
            if lid == "opsdemo_hm":  # 演示素材：让「采纳 → 重生成」链路具备运行条件
                for i, (title, excerpt, authority, voteup) in enumerate(DEMO_SOURCES):
                    s.add(Source(lesson_id=lid, url=f"https://example.com/ops-demo/{i}",
                                 author=f"答主{i}", title=title, excerpt=excerpt,
                                 voteup=voteup, authority_level=authority,
                                 fetched_at=utcnow()))
            for cid, name, n, fin in chars:
                seed_sessions(s, lid, cid, n, fin)
                total += n
            s.commit()
            print(f"seeded lesson {lid}《{topic}》")
        print(f"total sessions: {total}")
        print("下一步：管理端 /ops-center 运行洞察（手动窗口 14 天）→ 采纳义律卡")


if __name__ == "__main__":
    main()
