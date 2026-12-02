"""7 个 Agent 角色（文档 10.3）。LLM 只产出数据；各角色的降级策略见函数 docstring。
fail closed 的两个审核函数在拒绝/自身失败时均抛出 ReviewRejected。
"""
import json
from pathlib import Path

from ..design import theme_selection
from ..prompts import loader
from ..tools.llm_client import chat_json, chat_stream

_CURRICULUM = Path(__file__).resolve().parents[1] / "data" / "curriculum.json"


class ReviewRejected(Exception):
    def __init__(self, gate: str, issues: list[str]):
        super().__init__(f"{gate}: {'; '.join(issues)}")
        self.gate = gate
        self.issues = issues


class OutputFormatError(Exception):
    """结构化输出连续 max_try 次不符合预期格式。"""


def _check_shape(data, spec: dict, nonempty: tuple[str, ...] = ()) -> None:
    if not isinstance(data, dict):
        raise OutputFormatError("输出不是 JSON 对象")
    for key, types in spec.items():
        if key not in data:
            raise OutputFormatError(f"缺少字段 {key}")
        if not isinstance(data[key], types):
            raise OutputFormatError(f"字段 {key} 类型不符")
        if key in nonempty and not data[key]:
            raise OutputFormatError(f"字段 {key} 不能为空")


def _json(agent: str, prompt: str, spec: dict | None = None, nonempty: tuple[str, ...] = (),
          system: str = "", max_try: int = 3) -> dict:
    """结构化输出格式校验节点：类型/必填/非空校验失败时回喂错误并重试，最多 max_try 次。"""
    last = None
    for _ in range(max_try):
        try:
            raw = chat_json(agent, prompt, system=system) if system else chat_json(agent, prompt)
            if spec:
                _check_shape(raw, spec, nonempty)
            return raw
        except Exception as e:  # noqa: BLE001  JSON/网络/结构错误统一重试
            last = e
            prompt = prompt + f"\n\n上次输出结构不符合要求（{e}），请严格按指定 JSON 结构重出。"
    raise OutputFormatError(f"LLM 输出格式校验失败（{agent}，{max_try} 次）: {last}") from last


# ---------- Stage 2 素材审核（不通过直接删除；合并原"素材筛选"的排序职责）----------

def source_audit(course: dict, sources: list[dict]) -> tuple[list[int], list[str]]:
    """返回 (保留的索引, 剔除原因列表)。只删硬伤素材：非历史内容（当代新闻/展览）、
    假设性推演问答、与课题无关、适宜性硬伤。排序（权威优先）仍由调用方执行。"""
    listing = "\n".join(
        f"[{i}] 权威{s['authority_level']} 《{s['title']}》：{s['excerpt'][:300]}"
        for i, s in enumerate(sources)
    )
    try:
        r = _json(
            "source_audit",
            loader.load("source_audit").format(
                topic=course["name"], outline="；".join(course["outline"]), listing=listing
            ),
            spec={"bad": list},
            system="你是历史学科素材审读员。宁缺毋滥的对象是'坏素材'，不是'平庸素材'。",
        )
        bad = [i for i in (r.get("bad") or []) if isinstance(i, int) and 0 <= i < len(sources)]
        return bad, r.get("reasons") or []
    except Exception:
        return [], []  # 审核 Agent 故障不阻塞采集（素材还有后续史实核对兜底）


# ---------- Stage 4 事实抽取（双轨；重试由 runner 控制）----------

_EXTRACT_SYS = "你是严谨的历史编辑。只依据给定素材抽取事实，不编造；学习要点内的归 textbook，其余归 zhihu_ext。"


def lesson_description(topic: str, facts_text: str) -> str:
    """主题级介绍（门户卡片/详情用）：客观史实向，2-3 句、90-130 字，不含任何课件环节叙事。
    纯文本输出（trim 后即正文）；失败由调用方兜底（留空可后补/手写）。"""
    prompt = loader.load("lesson_description").format(topic=topic, facts=facts_text[:3500])
    buf: list[str] = []
    for delta in chat_stream("lesson_description", prompt, system=_EXTRACT_SYS):
        buf.append(delta)
    return "".join(buf).strip()


def extract_facts(course: dict, sources: list[dict]) -> dict:
    """输出 {"dims": [{dim, facts: [{text, track, source_idx: [n]}]}]}。open 模式（无课标）全部 zhihu_ext"""
    open_mode = not course.get("outline")
    outline = "；".join(course["outline"]) or "（无预设学习要点，纯知乎素材课外拓展）"
    era = course.get("era")
    era_line = f"\n- 时代范围 {era[0]}-{era[1]}：只抽取该范围内的史实，凡日期在范围外的内容（含当代新闻/展览/纪念报道）一律不得作为事实" if era else ""
    listing = "\n".join(
        f"[{i}] 权威{s['authority_level']} 《{s['title']}》：{s['excerpt'][:900]}"
        for i, s in enumerate(sources)
    )
    track_rule = ("- 每条 <=90 字，只写事实不评价（禁止 因此/所以/这说明/可见/我们应该）\n"
                  "- 优先挑素材里最出人意料的具体细节：数字、天数、金额、人物关系、反常做法——不写教科书式概括\n"
                  "- 每条必须标注引用的素材序号（至少 1 个），track 一律填 zhihu_ext\n"
                  "- 素材之间互相矛盾的，取多数素材或权威更高素材的说法，不写存疑内容") if open_mode else \
                 ("- 每条 <=90 字，只写事实不评价（禁止 因此/所以/这说明/可见/我们应该）\n"
                  "- 优先挑素材里最出人意料的具体细节：数字、天数、金额、人物关系、反常做法——不写教科书式概括\n"
                  "- 每条必须标注引用的素材序号（至少 1 个）\n"
                  "- 与学习要点一致的标 textbook，纯知乎扩展且仅当所有引用素材权威等级>=3 才标 zhihu_ext")
    prompt = loader.load("fact_extract").format(
        topic=course["name"], outline=outline, listing=listing, era_line=era_line, track_rule=track_rule
    )
    return _json("fact_extract", prompt, spec={"dims": list}, nonempty=("dims",), system=_EXTRACT_SYS)


# ---------- Stage 4 KG 抽取（三元组带溯源；回验与降级判定在 checks.audit_kg，代码守卫）----------

def extract_kg(course: dict, sources: list[dict]) -> dict:
    """输出 {"entities": [{name, type}], "triples": [{s, p, o, source_idx: [n]}]}"""
    listing = "\n".join(f"[{i}] 《{s['title']}》：{s['excerpt'][:400]}" for i, s in enumerate(sources))
    r = _json(
        "kg_extract",
        loader.load("kg_extract").format(
            topic=course["name"], outline="；".join(course["outline"]), listing=listing[:6000]
        ),
        spec={"entities": list, "triples": list},
    )
    return {"entities": r.get("entities") or [], "triples": r.get("triples") or []}


# ---------- Stage 3 观点聚类 ----------

def cluster_viewpoints(course: dict, sources: list[dict]) -> list[dict]:
    listing = "\n".join(f"[{i}] 《{s['title']}》：{s['excerpt'][:400]}" for i, s in enumerate(sources))
    r = _json(
        "cluster",
        loader.load("cluster").format(topic=course["name"], listing=listing),
        spec={"stances": list},
    )
    stances = r.get("stances") or []
    if not 3 <= len(stances) <= 6:
        raise ValueError(f"立场数不符: {len(stances)}")
    return stances


# ---------- Stage 8 主题选择（图形层已移除：LLM 调用省掉，FigureView 前端保留待复用）----------

def theme_pick(topic: str, outline: list[str], theme_ids: list[str]) -> str:
    """从主题库选主题；库外 id / 解析失败 → default（theme_selection 内置降级）"""
    return theme_selection.select_theme(
        topic, "；".join(outline), [{"id": t} for t in theme_ids],
        lambda p: (lambda resp: resp.get("theme_id", "default") if isinstance(resp, dict) else "default")(
            _json("theme_select", p, spec={"theme_id": str})),
    )


# ---------- 深度探究：证据卡包 ----------

def inquiry_package(course: dict, sources: list[dict], teacher_note: str = "",
                    current: dict | None = None) -> dict:
    """深度探究证据卡包：立场 2-4 个 + 每素材立场归属 + 一句话证据摘要（1 次调用）。
    只基于已审核素材；归属必须是立场之一，否则归「未分组」（代码守卫兜底）。
    current：局部调整基底（当前视角卡包），只改指令点名部分。"""
    listing = "\n".join(f"[{i}] 权威{s['authority_level']} 《{s['title']}》：{s['excerpt'][:400]}" for i, s in enumerate(sources))
    note = f"\n\n【本次修改指令｜最高优先级】{teacher_note[:300]}\n只调整立场角度与证据组织，不得改动素材原文与出处。" if teacher_note else ""
    cur = ""
    if current:
        base = {"stances": current.get("stances") or [],
                "assign": [{k: c.get(k) for k in ("idx", "stance", "summary")}
                           for c in (current.get("cards") or [])][:40]}
        cur = ("\n\n【当前视角卡包（已有，必须保留）】\n"
               + json.dumps(base, ensure_ascii=False)[:4000]
               + "\n必须保留上述立场（名称与描述不变），在此基础上新增 1-2 个角度不同、不重复的立场，"
                 "并为全部素材重新标注归属；禁止删除或改写已有立场；输出完整 JSON。")
    r = _json(
        "inquiry_package",
        loader.load("inquiry_package").format(topic=course["name"], listing=listing[:6000]) + cur + note,
        spec={"stances": list, "assign": list}, nonempty=("stances",),
        system="你是历史教研员，为课后论证练习准备多视角史料。",
    )
    return r


def inquiry_custom_stance(course_name: str, angle: str, cards: list[dict]) -> dict:
    """自定义视角：生成一句描述，并从现有证据卡中挑选 1-3 条支撑证据。"""
    listing = "\n".join(
        f"[{c.get('idx')}]《{c.get('title')}》：{(c.get('excerpt') or '')[:300]}" for c in cards)
    stances = "、".join(dict.fromkeys(str(c.get("stance") or "") for c in cards if c.get("stance")))
    r = _json(
        "inquiry_custom_stance",
        loader.load("inquiry_custom_stance").format(
            topic=course_name, stances=stances[:200], angle=angle, listing=listing[:4000]),
        spec={"desc": str, "evidence": list}, nonempty=("desc",),
        system="你是历史教研员，为教师自定义的视角挑选史料证据。",
    )
    return {"desc": str(r.get("desc") or "")[:30],
            "evidence": [i for i in (r.get("evidence") or []) if isinstance(i, int)]}


def deep_analysis_stream(course_name: str, angle: str, cards: list[dict], lesson_id: str = "",
                         feedback: str = ""):
    """按用户选择的角度流式生成结构化深度分析（generator）。
    事件序列：("stage", 文案) → ("delta", 增量文本)×N → ("save", 完整数据)。
    两段式：①知乎直答深度思考（社区内容综合）②LLM 融合证据卡结构化生成。
    输出为纯文本（首行「标题：xxx」，随后【小节】正文），引用卡号由正文回提。"""
    import re as _re

    from ..tools.zhihu_client import zhida_answer

    listing = "\n".join(f"《{c['title']}》（视角：{c['stance']}）：{c['excerpt'][:300]}" for c in cards)
    yield ("stage", "知乎直答检索社区讨论中…（快速模型，数秒）")
    zhida_content = ""
    try:
        zhida_content = zhida_answer(f"从「{angle}」的角度，如何评价「{course_name}」？请结合知乎社区中的真实讨论与史料展开深度分析")
    except Exception:  # noqa: BLE001  直答失败不阻塞：退化为仅用证据卡生成
        pass
    zhida_block = f"\n【知乎社区综合分析（直答深度思考结果，作为背景参考）】\n{zhida_content[:3000]}" if zhida_content else ""
    yield ("stage", "融合证据卡，结构化生成中…")
    # 修改指令双保险：格式区之后紧跟指令块（模型读到这里就知道要改什么），
    # prompt 末尾再重申一次（长 prompt 末端指令遵循更可靠）。
    # 如指令与默认篇幅/结构冲突，以指令为准——否则「压缩到 300 字」这类要求会被默认 600-900 字格式淹没。
    fb = (feedback or "").strip()[:800]
    fb_block = (f"\n【审核人修改指令（最高优先级，必须逐条落实到正文中）】\n{fb}\n"
                "（如指令与上文默认篇幅/小节结构冲突，以本指令为准；每个小节都要体现指令要求。）"
                if fb else "")
    prompt = loader.load("deep_analysis").format(
        topic=course_name, angle=angle, listing=listing[:5000], zhida_block=zhida_block,
        feedback_block=fb_block,
    )
    if fb:
        prompt += "\n\n再次强调：严格逐条落实上文【审核人修改指令】，修改意图必须在生成的正文中可见。"
    buf: list[str] = []
    for delta in chat_stream("deep_analysis", prompt, lesson_id,
                             system="你是历史教研员，擅长基于多视角史料写作结构化深度分析。观点可以有倾向，但史料引用必须诚实。"):
        buf.append(delta)
        yield ("delta", delta)
    content = "".join(buf)
    m = _re.search(r"标题[:：]\s*(.+)", content.split("\n", 1)[0])
    title = (m.group(1).strip() if m else "")[:20] or f"「{angle}」视角分析"
    body = content.split("\n", 1)[1].strip() if "\n" in content else content
    cited = []
    for i, c in enumerate(cards):
        # 正文以《素材标题》指代（标题前 10 字做去噪匹配）
        key = c["title"].split(" - 知乎")[0][:10]
        if key and key in body:
            cited.append(i)
    cited = sorted(set(cited))
    cited_cards = [{**cards[i], "idx": i} for i in cited]
    yield ("save", {"title": title, "content": body, "cited": cited, "cited_cards": cited_cards})


# ---------- 采集：覆盖度检查（design D4，fail 保守方向）----------

def coverage_check(needs, sources: list[dict], topic: str = "") -> list[dict]:
    """对照需求清单逐项裁决 satisfied/missing。代码守卫（提示词不可靠，代码可靠）：
    verdict 非法按 missing（fail 方向偏保守）；satisfied 无有效 evidence 降级 missing；
    evidence 越界 idx 剔除；missing_query 缺失用 needs 模板兜底。"""
    from ..pipeline.needs import missing_query_for

    listing = "\n".join(f"[{i}] 权威{s['authority_level']} 《{s['title']}》：{s['excerpt'][:200]}" for i, s in enumerate(sources))
    needs_block = "\n".join(f"- 【{n.id}】{n.desc}（判定要点：{n.criteria}）" for n in needs)
    r = _json(
        "coverage_check",
        loader.load("coverage_check").format(
            topic=topic, needs_block=needs_block, listing=listing, need_count=len(needs),
        ),
        spec={"items": list},
        system="你是历史教研员，对照取材需求清单裁决素材池覆盖度。宁缺勿假，拿不准按 missing。",
    )
    by_id = {n.id: n for n in needs}
    out = []
    for item in (r.get("items") or []):
        if not isinstance(item, dict) or item.get("id") not in by_id:
            continue
        need = by_id[item["id"]]
        ev = [i for i in (item.get("evidence") or []) if isinstance(i, int) and 0 <= i < len(sources)]
        verdict = item.get("verdict")
        if verdict != "satisfied" or not ev:  # 非法 verdict / satisfied 无实证 → 保守按 missing
            verdict = "missing"
        mq = (item.get("missing_query") or "").strip()
        if verdict == "missing" and not mq:
            mq = missing_query_for(need, topic) if topic else need.missing_query
        out.append({"id": need.id, "verdict": verdict, "evidence": sorted(set(ev)), "missing_query": mq})
    for n in needs:  # 漏裁决的清单项按 missing 补齐
        if not any(o["id"] == n.id for o in out):
            out.append({"id": n.id, "verdict": "missing", "evidence": [],
                        "missing_query": missing_query_for(n, topic) if topic else n.missing_query})
    return out


def argument_check(claim: str, evidences: list[dict], sources: list[dict]) -> list[str]:
    """证据-观点匹配提示（非阻塞）：检查学生所选证据与主张的关联性，返回提示列表。"""
    listing = "\n".join(
        f"[{i}] {e.get('side', 'support')} | 素材：{sources[e['source_idx']]['title'] if 0 <= e.get('source_idx', -1) < len(sources) else '?'} | 理由：{str(e.get('reason', ''))[:60]}"
        for i, e in enumerate(evidences)
    )
    r = _json(
        "argument_check",
        loader.load("argument_check").format(claim=claim[:120], listing=listing),
        spec={"hints": list},
        system="你是历史教研员，检查「论从史出」，只提示不强拦。",
    )
    return [h for h in (r.get("hints") or []) if isinstance(h, dict) and h.get("hint")][:3]


# ---------- 沙盘演练：S1 决策点抽取 ----------

_S1_SYS = "你是历史课件的沙盘设计师。只依据给定素材设计决策关口，不虚构历史上不存在的选项；推演数值与结局是观点游戏，但选项本身必须有据。"


def extract_decision_points(course: dict, sources: list[dict], teacher_note: str = "",
                            current: dict | None = None) -> dict:
    """S1：3-4 个决策关口，每关 2-4 个当时真实考虑过的选项，每选项挂 source_idx。
    current：局部调整基底（当前沙盘的关口与选项），只改指令点名部分。"""
    listing = "\n".join(f"[{i}] 权威{s['authority_level']} 《{s['title']}》：{s['excerpt'][:500]}" for i, s in enumerate(sources))
    era = course.get("era")
    era_line = f"\n- 时代范围 {era[0]}-{era[1]}：关口与选项必须落在该时代内" if era else ""
    note = f"\n\n【本次修改指令｜最高优先级】{teacher_note[:300]}\n未涉及部分保持原结构；不得虚构无素材依据的选项。" if teacher_note else ""
    cur = ""
    if current:
        base = [{"stage": n.get("stage"), "title": n.get("title"), "lead": n.get("lead"),
                 "owner": n.get("owner"), "ownerName": n.get("ownerName"),
                 "opts": [{k: o.get(k) for k in ("label", "seal", "hist", "basis", "source_idx")}
                          for o in (n.get("opts") or [])]}
                for n in (current.get("nodes") or [])][:4]
        cur = ("\n\n【当前沙盘（局部调整基底）】\n"
               + json.dumps(base, ensure_ascii=False)[:5000]
               + "\n在此基底上只修改本次修改指令点名的部分，其余关口的 stage/标题/选项保持原样；输出完整 JSON。")
    r = _json(
        "sandbox_points",
        loader.load("sandbox_points").format(topic=course["name"], era_line=era_line, listing=listing[:6000]) + cur + note,
        spec={"nodes": list}, nonempty=("nodes",),
        system=_S1_SYS,
    )
    return {"nodes": r.get("nodes") or []}


# ---------- 沙盘演练：S2 态势与分支 ----------

def plan_situation(course: dict, nodes: list[dict], sources: list[dict], feedback: list[str] | None = None,
                   teacher_note: str = "", current: dict | None = None) -> dict:
    """S2：态势指标、各选项 deltas、情势短句、结局池、时间刻度。数值平衡由正史路径代码校验兜底。
    current：局部调整基底（当前态势/结局），只改指令点名部分。"""
    n = json.dumps(nodes, ensure_ascii=False)[:4000]
    fb = ""
    if feedback:
        fb = "\n上一版数值校验未通过：\n- " + "\n- ".join(feedback) + "\n必须调整 deltas/endings 后重出全部数值。"
    if teacher_note:
        fb += f"\n\n【本次修改指令｜最高优先级】{teacher_note[:300]}\n未涉及部分保持原数值；不得改动有据选项。"
    cur = ""
    if current:
        base = {k: current.get(k) for k in ("bars", "timeLabels", "endings", "era", "intro", "factions") if current.get(k) is not None}
        cur = ("\n\n【当前沙盘数值（局部调整基底）】\n"
               + json.dumps(base, ensure_ascii=False)[:5000]
               + "\n在此基底上只修改本次修改指令点名的部分，其余指标/结局/数值保持原样；输出完整 JSON。")
    r = _json(
        "sandbox_situation",
        loader.load("sandbox_situation").format(topic=course["name"], nodes=n, fb=fb) + cur,
        spec={"bars": list, "deltas": dict, "endings": list}, nonempty=("bars", "endings"),
        system=_S1_SYS,
    )
    return r


# ---------- 沙盘演练：S3 复盘问题 ----------

def generate_sandbox_review(course: dict, nodes: list[dict], endings: list[dict], teacher_note: str = "") -> list[str]:
    """S3：两道事件专属复盘问题（第三问由前端按学生行为动态生成）"""
    ne = json.dumps(nodes, ensure_ascii=False)[:1500]
    ee = json.dumps([{k: e.get(k) for k in ("title", "sub", "tone")} for e in endings], ensure_ascii=False)[:800]
    note = f"\n\n【本次修改指令｜最高优先级】{teacher_note[:300]}" if teacher_note else ""
    r = _json(
        "sandbox_review",
        loader.load("sandbox_review").format(topic=course["name"], nodes=ne, endings=ee) + note,
        spec={"review": list},
        system="你是历史教研员，擅长用问题引导学生反思史观。",
    )
    return [q for q in (r.get("review") or []) if isinstance(q, str)][:2]


# ---------- Stage 6 审核闸门（fail closed）----------

def fact_check(course: dict, dims: list[dict], kg: dict | None = None) -> list[dict]:
    """史实核对（spec 6.1：冲突事实降级或丢弃）。返回需剔除的事实片段列表；
    自身执行失败仍 fail closed（抛 ReviewRejected）。kg 提供时注入有效三元组交叉比对
    （重点抓人物-事件错配、年代错配）；kg 缺失/降级时退化为整段对账，行为不变。"""
    outline = "；".join(course["outline"])
    payload = json.dumps(dims, ensure_ascii=False)[:4500]
    kg_line = ""
    if kg and kg.get("triples"):
        kg_line = f"\n有效关系三元组（核对基准）：{json.dumps(kg['triples'], ensure_ascii=False)[:1500]}\n"
    if outline:
        basis = f"学习要点：{outline}\n"
        rule = ""
    else:
        # open 模式：无课标，基准降级为 LLM 历史常识 + 多源互证
        basis = "本课题无预设学习要点，以确凿历史常识为基准。\n"
        rule = "开放模式：只剔除与公认史实明显矛盾或凭空虚构的内容，素材间可互证的观点分歧不剔除。\n"
    try:
        r = _json(
            "fact_check",
            loader.load("fact_check").format(basis=basis, payload=payload, kg_line=kg_line, rule=rule),
            spec={"verdict": str},
            system="你是历史学科审校。",
        )
        if r.get("verdict") not in ("pass", "reject"):
            raise ReviewRejected("史实核对", ["审核输出不可判定（fail closed）"])
        return [{"fragment": b} for b in (r.get("bad") or [])]
    except ReviewRejected:
        raise
    except Exception as e:
        raise ReviewRejected("史实核对", [f"审核执行失败（fail closed）: {e}"]) from e


def suitability_check(dims: list[dict], extra_text: str | None = None) -> None:
    payload = json.dumps({"facts": dims, "student_text": extra_text or ""},
                         ensure_ascii=False)[:3500]
    try:
        r = _json(
            "suitability",
            loader.load("suitability").format(payload=payload),
            spec={"verdict": str},
            system="你是历史教学审读员。你是底线闸门，不是润色编辑：只有硬性问题才 reject。",
        )
        if r.get("verdict") == "reject":
            raise ReviewRejected("适宜性审核", r.get("issues") or ["未说明"])
        if r.get("verdict") not in ("pass", "reject"):
            raise ReviewRejected("适宜性审核", ["审核输出不可判定（fail closed）"])
    except ReviewRejected:
        raise
    except Exception as e:
        raise ReviewRejected("适宜性审核", [f"审核执行失败（fail closed）: {e}"]) from e


# ---------- 剧本杀：S1 角色挖掘（候选 + 判别；代码守卫剔除在 pipeline/script_checks.audit_candidates）----------

_S1_SYS = "你是历史剧本杀的内容设计师。只依据给定素材与事实库设计，不虚构历史上不存在的人物或选项；每个候选必须挂素材依据。"


def script_dig_minor_figures(course: dict, sources: list[dict], kg: dict | None = None, facts: str = "",
                             feedback: str | None = None) -> dict:
    """S1：从事实库 + KG 实体 + 素材挖掘 3-5 位有据角色（层级不限；身份/处境/实际选择与结局/source_idx）"""
    kg_line = ""
    if kg and kg.get("entities"):
        people = [e["name"] for e in kg["entities"] if e.get("type") == "person"]
        if people:
            kg_line = f"\nKG 人物实体（优先从中找可扮演的有据人物，层级不限）：{('、'.join(people))[:200]}"
    listing = "\n".join(f"[{i}] 权威{s['authority_level']} 《{s['title']}》：{s['excerpt'][:500]}" for i, s in enumerate(sources))
    fb = f"\n本次修改要求（全局约束，选角时必须遵守）：\n{feedback[:600]}" if feedback else ""
    r = _json(
        "script_dig",
        loader.load("script_dig").format(
            topic=course["name"], facts=facts[:2000], kg_line=kg_line, listing=listing[:6000], fb=fb,
        ),
        spec={"candidates": list}, nonempty=("candidates",),
        system=_S1_SYS,
    )
    return {"candidates": r.get("candidates") or []}


def script_verify_figures(candidates: list[dict], sources: list[dict]) -> list[dict]:
    """S1 判别 Agent：逐个候选校验「史料有据、非架空」。输出 [{"index", "grounded", "reason"}]；
    自身故障按全否定处理（fail closed，宁缺毋假）。"""
    listing = "\n".join(
        f"[{i}] {json.dumps(c, ensure_ascii=False)[:400]}\n素材摘要：{sources[si]['excerpt'][:300] if isinstance(si, int) and 0 <= si < len(sources) else '（无）'}"
        for i, c in enumerate(candidates)
        for si in [next((x for x in (c.get("source_idx") or []) if isinstance(x, int)), None)]
    )
    try:
        r = _json(
            "script_verify",
            loader.load("script_verify").format(listing=listing[:6000]),
            spec={"verdicts": list},
            system="你是历史学科审校。判定标准：人物与其选择能在给定素材中找到依据才算有据；素材没提的人物一律判架空。",
        )
        out = [v for v in (r.get("verdicts") or []) if isinstance(v, dict)]
        if not out:
            raise ValueError("判别输出为空")
        return out
    except Exception:  # noqa: BLE001  fail closed：判别不可用 → 全部按无据处理
        return [{"index": i, "grounded": False, "reason": "判别 Agent 故障，按无据处理"} for i in range(len(candidates))]


# ---------- 剧本杀：S2 角色卡与幕次（timeline 为投影传入，LLM 只锚定不生成）----------

def _script_brief(script: dict | None, with_branches: bool = False) -> str:
    """当前剧本的紧凑 JSON（局部调整基底），限制长度避免挤占素材/时间线上下文。"""
    if not isinstance(script, dict) or not script:
        return ""
    brief = {
        "meta": script.get("meta") or {},
        "characters": [{k: c.get(k) for k in ("id", "name", "identity", "status", "situation", "knows",
                                              "facts", "real_choice", "source_idx") if k in c}
                       for c in (script.get("characters") or []) if isinstance(c, dict)],
        "acts": [{"character_id": a.get("character_id"), "no": a.get("no"), "title": a.get("title"),
                  "scene": a.get("scene"), "anchor_year": a.get("anchor_year"),
                  "choices": [{k: o.get(k) for k in ("label", "seal", "plausible", "outcome_hint",
                                                    "source_idx", "goto", "deltas") if k in o}
                              for o in (a.get("choices") or []) if isinstance(o, dict)]}
                 for a in (script.get("acts") or []) if isinstance(a, dict)],
    }
    if with_branches:
        brief["branches"] = script.get("branches") or {}
        brief["endings"] = script.get("endings") or []
    return json.dumps(brief, ensure_ascii=False)[:6000]


def script_plan_acts(course: dict, timeline: list[dict], characters: list[dict], sources: list[dict],
                     feedback: str | None = None, current: dict | None = None) -> dict:
    """S2：角色卡（含信息差）+ **按角色专属剧情线**（每角色 ≥3 幕，act 带 character_id，锚定共享时间线）
    + 每幕选择点（≥1 史料选项 + ≤2 推演选项）+ 按角色分组的结局池（每角色 3-4 个、恰好 1 real）。"""
    tl = json.dumps(timeline, ensure_ascii=False)[:2000]
    chs = json.dumps([{k: c.get(k) for k in ("id", "name", "identity", "situation", "real_choice", "source_idx")}
                      for c in characters], ensure_ascii=False)[:2000]
    listing = "\n".join(f"[{i}] 《{s['title']}》：{s['excerpt'][:160]}" for i, s in enumerate(sources))
    fb = ""
    if feedback:
        fb = f"\n全局修改要求（贯穿整个流水线，必须逐条落实；未点名的部分尽量保持原样）：\n{feedback[:800]}"
    cur = ""
    if current:
        cur = ("\n当前剧本（局部调整基底：修改要求未点名的角色、幕次、选项必须保持原样；"
               "输出完整 JSON，不要只输出改动片段）：\n" + _script_brief(current))
    r = _json(
        "script_plan",
        loader.load("script_plan").format(
            topic=course["name"], timeline=tl, characters=chs, listing=listing[:4000], fb=fb, current=cur,
        ),
        spec={"meta": dict, "characters": list, "acts": list}, nonempty=("characters", "acts"),
        system=_S1_SYS,
    )
    # endings 由 S3 分支工序生成；S2 不再产出结局池，避免两套结局冲突
    return {"meta": r.get("meta") or {}, "characters": r.get("characters") or [],
            "acts": r.get("acts") or []}


# ---------- 剧本杀：S3 分支演变与结局池（rule 复用沙盘语法；正史校准由代码守卫）----------

def script_branch_endings(course: dict, characters: list[dict], acts: list[dict], sources: list[dict],
                          feedback: list[str] | None = None, user_note: str | None = None,
                          current: dict | None = None) -> dict:
    """S3：branches（角色×幕×选择 → 演变文本）+ deltas（{"幕no:选项idx": {"fate": n}}，个人命运值，起点 50）
    + 按角色分组的结局池（rule 复用沙盘语法，指标 fate；每角色恰好 1 个 real = 该角色史料真实命运）。"""
    chs = json.dumps([{k: c.get(k) for k in ("id", "name", "real_choice")} for c in characters], ensure_ascii=False)[:1500]
    acs = json.dumps([{"character_id": a.get("character_id"), "no": a["no"], "title": a.get("title"),
                       "choices": [{k: o.get(k) for k in ("label", "plausible")} for o in a.get("choices") or []]}
                      for a in acts], ensure_ascii=False)[:2500]
    fb = ""
    if feedback:
        fb = "\n上一版校验未通过：\n- " + "\n- ".join(feedback) + "\n必须调整 deltas/endings 后重出全部数值。"
    usr = f"\n全局修改要求（必须贯彻到分支与结局）：\n{user_note[:800]}" if user_note else ""
    cur = ""
    if current:
        cur = ("\n当前剧本的分支与结局（局部调整基底：修改要求未点名的部分尽量保持原样；"
               "输出完整 JSON，不要只输出改动片段）：\n" + _script_brief(current, with_branches=True))
    r = _json(
        "script_branch",
        loader.load("script_branch").format(topic=course["name"], characters=chs, acts=acs,
                                            fate_start=50, fb=fb, user=usr, current=cur),
        spec={"branches": (dict, list), "deltas": dict, "endings": list}, nonempty=("endings",),
        system=_S1_SYS,
    )
    return {"branches": r.get("branches") or {}, "deltas": r.get("deltas") or {},
            "endings": r.get("endings") or [], "gotos": r.get("gotos") or {}}


# ---------- 剧本杀：S4 强化适宜性闸门（fail closed；重问反馈由 runner 控制）----------

def script_draft_branch_act(course: dict, character: dict, from_act: dict, intent: str,
                            timeline: list[dict], sources: list[dict]) -> dict:
    """画布 AI 分支幕草案（spec: add-script-branch-canvas）：起点幕 + 意图 → 单个可编辑草案。
    带角色卡/时间线投影/素材上下文；草案过剧本杀专用适宜性闸门（fail closed）后才返回。
    id/no 由画布保存端点统一分配，这里只产出内容。"""
    tl = json.dumps([{k: t.get(k) for k in ("year", "event")} for t in timeline or []], ensure_ascii=False)[:1200]
    ch = json.dumps({k: character.get(k) for k in ("id", "name", "identity", "situation", "knows", "real_choice")},
                    ensure_ascii=False)
    fa = json.dumps({"no": from_act.get("no"), "title": from_act.get("title"), "scene": from_act.get("scene"),
                     "choices": [{"label": o.get("label"), "plausible": o.get("plausible")}
                                 for o in from_act.get("choices") or []]}, ensure_ascii=False)[:900]
    listing = "\n".join(f"[{i}] 《{s['title']}》：{s['excerpt'][:200]}" for i, s in enumerate(sources))
    r = _json(
        "script_draft_act",
        loader.load("script_draft_act").format(
            topic=course["name"], character=ch, from_act=fa, intent=intent[:50],
            timeline=tl, listing=listing[:3000],
        ),
        spec={"title": str, "choices": list},
        system=_S1_SYS,
    )
    draft = {
        "title": str(r.get("title") or "分支幕")[:10],
        "scene": str(r.get("scene") or "")[:300],
        "anchor_year": str(r.get("anchor_year") or "")[:6],
        "choices": r.get("choices") or [],
        "branches": r.get("branches") or {},
    }
    script_suitability({  # 单幕迷你剧本形态过强化闸门（fail closed）
        "meta": {"title": f"分支幕草案·{draft['title']}"}, "timeline": timeline or [],
        "characters": [character], "acts": [draft], "endings": [],
    })
    return draft

def script_suitability(script: dict, feedback: list[str] | None = None) -> None:
    """剧本杀专用红线审核：美化叛乱屠杀/侮辱历史人物/超尺度暴力/推演改写正史走向。"""
    payload = json.dumps(script, ensure_ascii=False)[:5000]
    fb = ""
    if feedback:
        fb = "\n上一版被否决，问题：\n- " + "\n- ".join(feedback) + "\n（本次审核针对同一内容的整改版，请重新裁决）"
    try:
        r = _json(
            "script_suitability",
            loader.load("script_suitability").format(payload=payload, fb=fb),
            spec={"verdict": str},
            system="你是历史教学审读员。你是底线闸门：红线只拦「美化/宣扬/侮辱/超尺度」与篡改正史走向，史实描述与标注为推演的内容本身不属于问题。",
        )
        if r.get("verdict") == "reject":
            raise ReviewRejected("剧本适宜性审核", r.get("issues") or ["未说明"])
        if r.get("verdict") not in ("pass", "reject"):
            raise ReviewRejected("剧本适宜性审核", ["审核输出不可判定（fail closed）"])
    except ReviewRejected:
        raise
    except Exception as e:
        raise ReviewRejected("剧本适宜性审核", [f"审核执行失败（fail closed）: {e}"]) from e
