"""Stage 7 结构校验与 lesson 组装（纯函数，可单测）
顺序：权威与溯源 -> 结构 -> 语言（标注不拒绝）。依据 backend/app/design/lesson_schema.py 契约。
"""
import re

from ..design import lesson_schema

FORBIDDEN = ["因此", "所以", "这说明", "可见", "我们应该"]
DIM_ORDER = ["时间", "地点", "人物", "事件", "起因", "经过", "结果"]


def filter_by_era(dims: list[dict], era: list[int] | None) -> tuple[list[dict], list[str]]:
    """确定性守卫：含时代范围外年份的事实直接剔除（提示词不可靠，代码可靠）"""
    import re

    if not era:
        return dims, []
    dropped = []
    year_re = re.compile(r"\b(1[5-9]\d{2}|20\d{2})\b")
    out = []
    for d in dims:
        kept = []
        for f in d["facts"]:
            years = [int(y) for y in year_re.findall(f["text"])]
            if years and (min(years) < era[0] or max(years) > era[1]):
                dropped.append(f["text"][:40])
                continue
            kept.append(f)
        if kept:
            out.append({"dim": d["dim"], "facts": kept})
    return out, dropped


def audit_kg(triples: list[dict], sources: list[dict]) -> tuple[list[dict], bool]:
    """三元组回验（代码守卫，同 filter_by_era 哲学）：s/p/o 缺失或非字符串丢弃；source_idx 空/越界丢弃；
    全部来源权威 <3 丢弃。返回 (有效三元组, degraded)——有效数 <5 视为 KG 过薄，不阻断流水线。"""
    valid = []
    for t in triples:
        if not all(isinstance(t.get(k), str) and t.get(k).strip() for k in ("s", "p", "o")):
            continue
        idxs = [i for i in (t.get("source_idx") or []) if isinstance(i, int) and 0 <= i < len(sources)]
        if not idxs or all(sources[i]["authority_level"] < 3 for i in idxs):
            continue
        valid.append({**t, "source_idx": idxs})
    return valid, len(valid) < 5


def project_relation_map(kg: dict, sources: list[dict] | None = None) -> dict | None:
    """从有效三元组确定性投影 relation-map（不经 LLM）：中心取度数最高的人物实体，
    并列取中心三元组来源权威更高者。不可投影（中心度数 <2 或无有效人物三元组）返回 None。"""
    kg = kg or {}
    people = [e["name"] for e in kg.get("entities", []) if e.get("type") == "person"]
    triples = [t for t in kg.get("triples", []) if t.get("s") in people or t.get("o") in people]
    if not people or not triples:
        return None
    srcs = sources or []
    def authority(t: dict) -> int:
        idxs = [i for i in (t.get("source_idx") or []) if isinstance(i, int) and i < len(srcs)]
        return max((srcs[i]["authority_level"] for i in idxs), default=0)

    degree = {p: sum(1 for t in triples if t.get("s") == p or t.get("o") == p) for p in people}
    # 并列时取涉及三元组权威更高者，再取先出现者（people/index 即抽取顺序）
    center = max(people, key=lambda p: (degree[p], max((authority(t) for t in triples if p in (t.get("s"), t.get("o"))), default=0), -people.index(p)))
    if degree[center] < 2:
        return None
    nodes = []
    for t in triples:
        other, rel = (t["o"], t["p"]) if t.get("s") == center else ((t["s"], "被" + t["p"]) if t.get("o") == center else (None, None))
        if other and other != center and all(n["name"] != other for n in nodes):
            nodes.append({"name": other, "relation": rel, "dashed": False})
    return {"center": {"name": center, "role": "中心人物"}, "nodes": nodes}


def is_low_authority_ext(fact: dict, sources: list[dict]) -> bool:
    """zhihu_ext 事实引用了越界或权威等级 < 3 的素材 → 防幻觉丢弃（无条件生效，不区分 open 模式）"""
    idxs = fact.get("source_idx") or []
    return fact.get("track") == "zhihu_ext" and bool(idxs) and any(
        i >= len(sources) or sources[i]["authority_level"] < 3 for i in idxs
    )


def check_authority(dims: list[dict], sources: list[dict]) -> None:
    """溯源（每事实 >=1 源，schema 已强制）+ 权威（zhihu_ext 引用须 AuthorityLevel>=3）"""
    for d in dims:
        for f in d["facts"]:
            idxs = f.get("source_idx") or []
            if not idxs:
                raise ValueError(f"事实缺来源: {f['text'][:20]}")
            if f.get("track") == "zhihu_ext":
                for i in idxs:
                    if i >= len(sources) or sources[i]["authority_level"] < 3:
                        raise ValueError(f"zhihu_ext 事实引用低权威来源: {f['text'][:20]}")


def build_lesson(topic: str, course: dict, dims: list[dict],
                 theme: str, sources: list[dict],
                 kg: dict | None = None, mode: str = "textbook") -> dict:
    """组 lesson JSON 并过 pydantic 结构校验（四要素屏 + 叙事折叠、字数上限）。
    图形层与三问屏已移除：section 不含 figure 键，lesson 不含 questions。"""
    dims = sorted(dims, key=lambda d: DIM_ORDER.index(d["dim"]) if d["dim"] in DIM_ORDER else 99)

    def _facts_of(d: dict) -> list[dict]:
        return [{"text": fa["text"], "track": fa["track"],
                 "sources": [i + 1 for i in fa["source_idx"] if i < len(sources)]} for fa in d["facts"]]

    sections = []
    for dim in DIM_ORDER:
        d = next((x for x in dims if x["dim"] == dim), None)
        if not d or not d["facts"]:
            continue  # 6 维为常态下限：缺维跳过成屏（阈值由 Stage 5/10 把关）
        if dim not in ("时间", "地点", "人物", "事件"):
            continue  # 起因/经过/结果折叠进事件屏 narrative，不独立成屏（阈值判定仍在 runner）
        sec = {
            "no": f"0{len(sections)+1}", "dim": dim,
            "fact": _facts_of(d),
            "caption": dim + "示意",
            "sources": sorted({sid for fa in d["facts"] for sid in (i + 1 for i in fa["source_idx"] if i < len(sources))}),
        }
        if dim == "事件":
            # 事件屏纯叙事：事件维度事实不上屏（数据仍在 dims，沙盘/KG 下游不受影响）
            sec["fact"] = []
            sec["sources"] = []
            sec["caption"] = "事件始末"
            narr = [{"dim": nd, "facts": _facts_of(nd_d)}
                    for nd in ("起因", "经过", "结果")
                    if (nd_d := next((x for x in dims if x["dim"] == nd), None)) and nd_d["facts"]]
            if narr:
                sec["narrative"] = narr  # 空（未命中任何叙事维）→ 无 narrative 键
                sec["sources"] = sorted({sid for g in narr for fa in g["facts"] for sid in fa["sources"]})
        sections.append(sec)
    four = [{"k": "时间", "v": _first_fact(dims, "时间")}, {"k": "地点", "v": _first_fact(dims, "地点")},
            {"k": "人物", "v": _first_fact(dims, "人物")}, {"k": "事件", "v": _first_fact(dims, "事件")}]
    lesson = lesson_schema.Lesson(
        topic=topic,
        meta={"title": topic, "subtitle": "四件事", "four": four},
        sections=sections,
        theme=theme,
        kg=kg or {},
        mode=mode,
    )
    return lesson.model_dump(exclude_none=True)


def language_check(sections: list[dict]) -> list[str]:
    """事实屏禁词检查：返回标注位置列表（允许手动修改，不拒绝）"""
    marks = []
    for sec in sections:
        for j, f in enumerate(sec["fact"]):
            hit = [w for w in FORBIDDEN if w in f["text"]]
            if hit:
                marks.append(f"屏{sec['no']}事实{j+1} 含禁词 {hit}")
    return marks


def _first_fact(dims: list[dict], dim: str) -> str:
    d = next((x for x in dims if x["dim"] == dim), None)
    return (d["facts"][0]["text"] if d and d["facts"] else "—")
