"""课题素材底座（四产物共享素材池）的读侧派生计算。

素材池本身是 lesson 级持久化数据（sources 表），四个产物只读消费。
本模块只做派生：版本号、条数、忙碌互斥判定——不写素材，也不改产物。
数据访问驱动无关（SQLA / CloudBase REST 内部分发）。
"""
import hashlib

# 素材底座门槛：条数 + 内容量（站内不足会先走全网补检；补检后仍不足则禁用产物生成）
MIN_SOURCES = 5
MIN_CHARS = 3000


def material_stats(lesson_id: str) -> tuple[int, int]:
    """未剔除素材的（条数, 总摘录字数）。"""
    from . import store

    rows = store.load_sources(lesson_id)
    return len(rows), sum(len(r.get("excerpt") or "") for r in rows)


def material_sufficient(n: int, chars: int) -> bool:
    return n >= MIN_SOURCES and chars >= MIN_CHARS


def unexcluded_ids(lesson_id: str) -> list[int]:
    from . import store

    return store.unexcluded_ids(lesson_id)


def material_rev(lesson_id: str) -> str:
    """素材底座版本号：未剔除素材 id 集合 + 事实基座哈希（素材或事实变化都会变）。

    事实是素材的派生数据：素材更新后重新抽取的事实若发生变化，同样意味着产物该重建。
    """
    from . import store

    ids = unexcluded_ids(lesson_id)
    lesson = store.get_lesson(lesson_id)
    facts = (lesson.get("facts_rev") if lesson else "") or ""
    # 无事实基座时保持旧口径（兼容迁移前的已通过产物，避免一次性全员误判失配）
    payload = ",".join(map(str, ids)) + (f"|{facts}" if facts else "")
    return "v" + hashlib.sha1(payload.encode()).hexdigest()[:6]


def count_sources(lesson_id: str) -> int:
    return len(unexcluded_ids(lesson_id))


def collecting(lesson_id: str) -> bool:
    """采集在途：acquire 端点的 stage=299 哨兵行存在。"""
    from . import store

    return store.stage_get(lesson_id, 299) is not None


def any_generating(lesson: dict) -> bool:
    """任一产物在生成中——此时禁止重新采集，避免产物读到半新半旧的池子。

    lesson 接受 dict（store.get_lesson 输出）；ORM 对象传进来时按属性取值。
    """
    from .product_gate import PRODUCTS, PRODUCT_FIELDS

    def _get(o, key):
        return o.get(key) if isinstance(o, dict) else getattr(o, key)

    return any((_get(lesson, PRODUCT_FIELDS[p][0]) or "") == "generating" for p in PRODUCTS)
