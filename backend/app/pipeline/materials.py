"""课题素材底座（四产物共享素材池）的读侧派生计算。

素材池本身是 lesson 级持久化数据（sources 表），四个产物只读消费。
本模块只做派生：版本号、条数、忙碌互斥判定——不写素材，也不改产物。
"""
import hashlib

from sqlalchemy import select

from ..models import GenerationTask, Lesson, Source

# 素材底座门槛：条数 + 内容量（站内不足会先走全网补检；补检后仍不足则禁用产物生成）
MIN_SOURCES = 5
MIN_CHARS = 3000


def material_stats(s, lesson_id: str) -> tuple[int, int]:
    """未剔除素材的（条数, 总摘录字数）。"""
    rows = s.execute(
        select(Source.id, Source.excerpt)
        .where(Source.lesson_id == lesson_id, Source.excluded.is_(False))).all()
    return len(rows), sum(len(r.excerpt or "") for r in rows)


def material_sufficient(n: int, chars: int) -> bool:
    return n >= MIN_SOURCES and chars >= MIN_CHARS


def unexcluded_ids(s, lesson_id: str) -> list[int]:
    return list(s.scalars(
        select(Source.id)
        .where(Source.lesson_id == lesson_id, Source.excluded.is_(False))
        .order_by(Source.id)).all())


def material_rev(s, lesson_id: str) -> str:
    """素材底座版本号：未剔除素材 id 集合 + 事实基座哈希（素材或事实变化都会变）。

    事实是素材的派生数据：素材更新后重新抽取的事实若发生变化，同样意味着产物该重建。
    """
    ids = unexcluded_ids(s, lesson_id)
    lesson = s.get(Lesson, lesson_id)
    facts = (lesson.facts_rev if lesson else "") or ""
    # 无事实基座时保持旧口径（兼容迁移前的已通过产物，避免一次性全员误判失配）
    payload = ",".join(map(str, ids)) + (f"|{facts}" if facts else "")
    return "v" + hashlib.sha1(payload.encode()).hexdigest()[:6]


def count_sources(s, lesson_id: str) -> int:
    return len(unexcluded_ids(s, lesson_id))


def collecting(s, lesson_id: str) -> bool:
    """采集在途：acquire 端点的 stage=299 哨兵行存在。"""
    return s.scalar(select(GenerationTask.id).where(
        GenerationTask.lesson_id == lesson_id, GenerationTask.stage == 299).limit(1)) is not None


def any_generating(lesson: Lesson) -> bool:
    """任一产物在生成中——此时禁止重新采集，避免产物读到半新半旧的池子。"""
    from .product_gate import PRODUCTS, PRODUCT_FIELDS

    return any((getattr(lesson, PRODUCT_FIELDS[p][0]) or "") == "generating" for p in PRODUCTS)
