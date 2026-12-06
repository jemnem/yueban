"""剧本杀守卫（纯函数，可单测）：timeline 投影、候选溯源判别、script_json 结构守卫、正史路径校准。
哲学同 sandbox_checks/checks：提示词不可靠，代码可靠；坏数据剔除，不足 fail closed。
正史路径机制复用 sandbox_checks（单指标 fate：个人命运值，起点 50）。
"""
import re

from . import sandbox_checks as sc

_YEAR_RE = re.compile(r"(?<![0-9])([1-9]\d{2,3})(?![0-9])")  # 3-4 位数（含唐宋等公元 100-2099）；正文纯计数误判可接受（仅用于锚点归属）
FATE_START = 50
BARS = [{"id": "fate", "v": FATE_START}]  # 个人命运值：结局 rule 与校准器共用该指标


def act_id(a: dict) -> str:
    """幕稳定节点 id（goto 跳转锚点，spec: add-script-branch-canvas D1）：
    显式 id 优先，缺省按 {character_id}-a{no} 推导（存量剧本兼容，无迁移）。"""
    id_ = str(a.get("id") or "").strip()
    if id_:
        return id_
    return f"{a.get('character_id')}-a{a.get('no')}"


def ensure_act_ids(acts: list[dict]) -> list[dict]:
    """为 acts 补显式 id（落库/画布保存前调用；缺省推导规则见 act_id）。"""
    for a in acts or []:
        if not str(a.get("id") or "").strip():
            a["id"] = act_id(a)
    return acts


def check_branches(acts: list[dict], endings: list[dict]) -> tuple[list[str], list[str]]:
    """分支结构守卫（spec: add-script-branch-canvas D6）。返回 (issues, warnings)。
    fail-closed：① 幕 id 唯一 ② goto 目标存在（悬空指针）③ 无死路——act 出边图不得成环
    （有限无环图中每条路径必达终局：goto 结局或线尾缺省结算）。
    警告不阻断：孤儿幕（从各线首幕出发不可达）、goto 跨角色线跳转、goto 指向他角色结局。
    存量剧本（全无 goto）退化为线性链：无环且全可达 → 零 issue 零 warning。"""
    issues: list[str] = []
    warnings: list[str] = []
    ids = [act_id(a) for a in acts or []]
    dups = sorted({i for i in ids if ids.count(i) > 1})
    if dups:
        issues.append(f"幕 id 重复: {dups[:3]}")
    id_set = set(ids)
    char_of = {act_id(a): str(a.get("character_id") or "") for a in acts or []}
    ending_ids = {str(e.get("id") or "") for e in endings or []}
    ending_char = {str(e.get("id") or ""): str(e.get("character_id") or "") for e in endings or []}

    # 出边表：目标 ("act", id) / ("ending", id) / None=线尾缺省结算（终局）
    edges: dict[str, list[tuple[str, str] | None]] = {}
    lines: dict[str, list[dict]] = {}
    for a in acts or []:
        lines.setdefault(str(a.get("character_id") or ""), []).append(a)
    for cid, alist in lines.items():
        seq = sorted(alist, key=lambda a: a.get("no") or 0)
        for k, a in enumerate(seq):
            aid = act_id(a)
            out: list[tuple[str, str] | None] = []
            for o in a.get("choices") or []:
                g = str(o.get("goto") or "").strip()
                if not g:
                    # 缺省顺序后继：线尾缺省 = 进入结局结算（合法终局）
                    out.append(("act", act_id(seq[k + 1])) if k + 1 < len(seq) else None)
                elif g.startswith("ending:"):
                    eid = g[len("ending:"):]
                    if eid not in ending_ids:
                        issues.append(f"幕{aid} 选择 goto 悬空结局: {g}")
                    elif ending_char.get(eid) and ending_char[eid] != cid:
                        warnings.append(f"幕{aid} goto 指向他角色结局: {g}")
                    out.append(None)  # 目标存在与否已裁决；悬空边按终局参与图分析（issue 已拦保存）
                elif g in id_set:
                    if char_of.get(g) != cid:
                        warnings.append(f"幕{aid} goto 跨角色线跳转 → {g}")
                    out.append(("act", g))
                else:
                    issues.append(f"幕{aid} 选择 goto 目标不存在: {g}")
                    out.append(None)  # 悬空边按终局参与图分析（issue 已拦保存）
            edges[aid] = out

    # 无死路：act→act 出边图成环 = 存在永不终局路径
    color: dict[str, int] = {}  # 0=未访 1=在栈 2=完成

    def dfs(u: str) -> str | None:
        color[u] = 1
        for t in edges.get(u, []):
            if t is None or t[0] != "act":
                continue
            v = t[1]
            c = color.get(v, 0)
            if c == 1:
                return v
            if c == 0:
                cyc = dfs(v)
                if cyc:
                    return cyc
        color[u] = 2
        return None

    for aid in edges:
        if color.get(aid, 0) == 0:
            cyc = dfs(aid)
            if cyc:
                issues.append(f"死路：出边成环于幕{cyc}（存在永不抵达结局的路径）")
                break  # 报一次即可

    # 孤儿幕：从各线首幕（no 最小）出发不可达
    starts = [act_id(min(alist, key=lambda a: a.get("no") or 0)) for alist in lines.values()]
    seen: set[str] = set()
    stack = list(starts)
    while stack:
        u = stack.pop()
        if u in seen:
            continue
        seen.add(u)
        for t in edges.get(u, []):
            if t and t[0] == "act" and t[1] not in seen:
                stack.append(t[1])
    orphans = [aid for aid in ids if aid not in seen]
    if orphans:
        warnings.append(f"孤儿幕（不可达，仅提示不阻断）: {orphans[:4]}")
    return issues, warnings


def project_timeline(content_json: dict | None) -> list[dict]:
    """从课件 时间/经过 维度事实确定性投影共享时间线（不重新生成，结构性保证与沙盘/导读零矛盾）。
    无年份的事实无法锚定幕次，跳过（返回 [{"no", "year", "event", "source_idx"}]，year 升序）。"""
    out = []
    for sec in (content_json or {}).get("sections") or []:
        if sec.get("dim") not in ("时间", "经过"):
            continue
        for f in sec.get("fact") or []:
            m = _YEAR_RE.search(f.get("text") or "")
            if not m:
                continue
            out.append({"year": m.group(1), "event": f["text"][:90],
                        "source_idx": [s - 1 for s in (f.get("sources") or []) if isinstance(s, int)]})
    out.sort(key=lambda x: x["year"])
    return [{"no": i + 1, **t} for i, t in enumerate(out)]


def audit_candidates(candidates: list[dict], verdicts: list[dict], n_sources: int) -> tuple[list[dict], list[str]]:
    """S1 代码守卫：剔除无 source_idx/字段缺失/判别为架空的候选。返回 (入选, 剔除原因)。"""
    verdict_by_idx = {}
    for v in verdicts or []:
        if isinstance(v, dict) and isinstance(v.get("index"), int):
            verdict_by_idx[v["index"]] = v
    kept, reasons = [], []
    for i, c in enumerate(candidates or []):
        name = str(c.get("name") or "").strip()
        idxs = [j for j in (c.get("source_idx") or []) if isinstance(j, int) and 0 <= j < n_sources]
        if not name or not c.get("identity") or not c.get("real_choice"):
            reasons.append(f"候选{i} 字段缺失（身份/真实选择），剔除")
            continue
        if not idxs:
            reasons.append(f"候选「{name[:12]}」无素材依据，剔除")
            continue
        v = verdict_by_idx.get(i) or {}
        if v.get("grounded") is False:
            why = str(v.get("reason") or "素材不足以支撑").strip()[:60]
            reasons.append(f"候选「{name[:12]}」未通过有据校验：{why}")
            continue
        kept.append({**c, "source_idx": idxs})
    return kept, reasons


def check_lines(acts: list[dict], char_ids: list[str], names: dict[str, str] | None = None) -> list[str]:
    """剧情线结构守卫（S2 即调用，fail fast）：每 act 有 character_id 且属于角色列表、
    每角色专属剧情线 ≥3 幕、差异化——任两角色的剧情线（title + choice labels 拼接序列）不得完全相同。"""
    issues = []
    ids = set(char_ids)
    names = names or {}

    def label(cid: str) -> str:
        nm = names.get(cid)
        return f"「{nm}」" if nm else f"「{cid}」"

    lines: dict[str, list[dict]] = {}
    for a in acts:
        cid = str(a.get("character_id") or "")
        if cid not in ids:
            issues.append(f"第{a.get('no')}幕缺少角色归属，或角色不在角色列表中")
            continue
        lines.setdefault(cid, []).append(a)
    for cid in ids:
        n = len(lines.get(cid) or [])
        if n == 0:
            issues.append(f"角色{label(cid)}还没有专属剧情线（至少需要 3 幕）")
        elif n < 3:
            issues.append(f"角色{label(cid)}的剧情线只有 {n} 幕（至少需要 3 幕）")
    sigs: dict[str, str] = {}
    for cid, alist in lines.items():
        seq = sorted(alist, key=lambda a: a.get("no") or 0)
        sigs[cid] = "|".join(
            (str(a.get("title") or "") + "".join(str(o.get("label") or "") for o in a.get("choices") or []))
            for a in seq)
    seen: dict[str, str] = {}
    for cid, sig in sigs.items():
        if sig in seen:
            issues.append(f"角色{label(cid)}与角色{label(seen[sig])}的剧情线完全相同，需要做出差异")
        else:
            seen[sig] = cid
    return issues


def check_endings_by_char(endings: list[dict], char_ids: list[str]) -> list[str]:
    """结局按角色分组守卫：每个结局带合法 character_id、每角色 3-4 个且恰好 1 real、rule 可解析。"""
    issues = []
    ids = set(char_ids)
    groups: dict[str, list[dict]] = {}
    for e in endings:
        cid = str(e.get("character_id") or "")
        if cid not in ids:
            issues.append(f"结局「{e.get('title', '?')}」缺 character_id 或不属于角色列表")
            continue
        groups.setdefault(cid, []).append(e)
    for cid in sorted(ids):
        es = groups.get(cid) or []
        if not 3 <= len(es) <= 4:
            issues.append(f"角色{cid} 结局数 {len(es)} 不在 3-4")
        real = [e for e in es if e.get("real")]
        if len(real) != 1:
            issues.append(f"角色{cid} 真实结局标记数 {len(real)} != 1")
    for e in endings:
        try:
            sc.parse_rule(e.get("rule", ""), {"fate": FATE_START})
        except ValueError as err:
            issues.append(f"结局「{e.get('title', '?')}」rule 非法: {err}")
    return issues


def check_script(script: dict, timeline: list[dict], n_sources: int) -> list[str]:
    """script_json 结构守卫（D1 契约修订版）：角色 3-5 个、按角色专属剧情线（每角色 ≥3 幕、
    每幕 ≥1 史料选项 ≤2 推演、跨角色差异化）、结局按角色分组每角色 1 real、
    branches 覆盖每角色每幕每选项、幕锚点存在于 timeline 投影。"""
    issues = []
    chars = script.get("characters") or []
    if not 3 <= len(chars) <= 5:
        issues.append(f"角色数 {len(chars)} 个，要求 3-5 个")
    char_ids = set()
    names: dict[str, str] = {}
    for c in chars:
        cid = str(c.get("id") or "")
        if not cid:
            issues.append(f"角色「{c.get('name', '?')}」缺 id")
        elif cid in char_ids:
            issues.append(f"角色 id 重复: {cid}")
        char_ids.add(cid)
        if cid:
            names[cid] = str(c.get("name") or cid)
        if not c.get("identity") or not c.get("situation") or not c.get("knows") or not c.get("real_choice"):
            issues.append(f"角色「{c.get('name', '?')}」缺 身份/处境/信息差/真实选择")
        if not [i for i in (c.get("source_idx") or []) if isinstance(i, int) and 0 <= i < n_sources]:
            issues.append(f"角色「{c.get('name', '?')}」无有效 source_idx")
    if not char_ids:
        return issues

    acts = script.get("acts") or []
    issues += check_lines(acts, sorted(char_ids), names)
    years = {t["year"] for t in timeline}
    act_nos = []
    for a in acts:
        no = a.get("no")
        act_nos.append(no)
        if str(a.get("anchor_year") or "") not in years:
            issues.append(f"幕{no} 锚点 {a.get('anchor_year')} 不在共享时间线投影")
        choices = a.get("choices") or []
        real = [c for c in choices if c.get("plausible") is False]
        infer = [c for c in choices if c.get("plausible") is True]
        if len(real) < 1:
            issues.append(f"幕{no} 无史料记载选项（plausible=false）")
        elif not any(c.get("source_idx") and any(isinstance(i, int) and 0 <= i < n_sources for i in c["source_idx"]) for c in real):
            issues.append(f"幕{no} 史料选项无有效 source_idx")
        if len(infer) > 2:
            issues.append(f"幕{no} 推演选项 {len(infer)} > 2")
        if len(choices) < 2:
            issues.append(f"幕{no} 选项数 {len(choices)} < 2")
    if len(set(map(str, act_nos))) != len(act_nos):
        issues.append("幕 no 重复")

    # branches：每角色每幕每选择全组合覆盖（键 cX:幕:选项，cX = 该幕 character_id）
    branches = script.get("branches") or {}
    for a in acts:
        for i in range(len(a.get("choices") or [])):
            key = f"{a.get('character_id')}:{a.get('no')}:{i}"
            if not str(branches.get(key) or "").strip():
                issues.append(f"branches 缺演变后果: {key}")
                break  # 每幕报一次即可，避免刷屏

    # 分支结构守卫（spec: add-script-branch-canvas）：goto 悬空/死路 fail-closed（孤儿幕等警告由调用方直接调 check_branches 取）
    br_issues, _ = check_branches(acts, script.get("endings") or [])
    issues += br_issues

    issues += check_endings_by_char(script.get("endings") or [], sorted(char_ids))
    return issues


def _as_nodes(acts: list[dict]) -> list[dict]:
    """acts → sandbox 节点形（每幕首个 plausible=false 选项为正史路径选项），复用沙盘校准器。"""
    nodes = []
    for a in acts:
        opts = []
        for o in a.get("choices") or []:
            opts.append({"hist": o.get("plausible") is False and not any(x["hist"] for x in opts),
                         "deltas": {k: v for k, v in (o.get("deltas") or {}).items() if k == "fate"}})
        nodes.append({"id": f"A{a.get('no')}", "opts": opts})
    return nodes


def _hist_walk(acts: list[dict], cid: str) -> tuple[list[dict], str | None]:
    """正史路径分支化遍历（spec: add-script-branch-canvas D6）：从该角色首幕出发，每幕取首个
    plausible=false 选项；按其 goto 跳转（ending:x → 终局返回结局 id；act id → 继续遍历，
    跨线允许；缺省 → 线内顺序后继）。返回 (按访问序的幕列表, goto 指定结局 id 或 None)。
    访问集防环（结构校验已 fail-closed，这里兜底不死循环）。"""
    lines: dict[str, list[dict]] = {}
    for a in acts or []:
        lines.setdefault(str(a.get("character_id") or ""), []).append(a)
    seq = sorted(lines.get(cid) or [], key=lambda a: a.get("no") or 0)
    if not seq:
        return [], None
    by_id = {act_id(a): a for a in acts or []}
    visited: list[dict] = []
    seen: set[str] = set()
    cur: dict | None = seq[0]
    ending_id: str | None = None
    while cur is not None:
        visited.append(cur)
        seen.add(act_id(cur))
        hist = next((o for o in cur.get("choices") or [] if o.get("plausible") is False), None)
        g = str((hist or {}).get("goto") or "").strip()
        if g.startswith("ending:"):
            return visited, g[len("ending:"):]
        if g and g in by_id:
            cur = by_id[g] if act_id(by_id[g]) not in seen else None
            continue
        pos = next((i for i, a in enumerate(seq) if a is cur or act_id(a) == act_id(cur)), None)
        cur = seq[pos + 1] if pos is not None and pos + 1 < len(seq) else None
    return visited, ending_id


def apply_gotos(acts: list[dict], gotos: dict, endings: list[dict]) -> list[dict]:
    """把 S3 输出的 {"幕no:选项idx": "ending:eX"} 回填到 acts 选项 goto（spec: add-script-branch-canvas D2）。
    严格白名单：仅推演选项（plausible=true）且目标结局存在并属于该幕角色才落 goto；
    非法一律忽略——初稿宁可保持线性也不落悬空指针（结构校验 check_branches 兜底）。"""
    ending_ok = {(str(e.get("id") or ""), str(e.get("character_id") or "")) for e in endings or []}
    for a in acts or []:
        cid = str(a.get("character_id") or "")
        for i, o in enumerate(a.get("choices") or []):
            g = str((gotos or {}).get(f"{a.get('no')}:{i}") or "").strip()
            if not g:
                continue
            eid = g[len("ending:"):] if g.startswith("ending:") else g
            if o.get("plausible") is not True or (eid, cid) not in ending_ok:
                continue
            o["goto"] = f"ending:{eid}"
    return acts


def apply_deltas(acts: list[dict], deltas: dict) -> list[dict]:
    """把 S3 输出的 {"幕no:选项idx": {"fate": n}} 回填到 acts 选项（仅保留 fate 指标，非法值剔除）。
    LLM 可能回裸数值（真实运行实测 int/float）或 {"fate": n} 两种形态，统一归一。"""
    for a in acts:
        for i, o in enumerate(a.get("choices") or []):
            d = (deltas or {}).get(f"{a.get('no')}:{i}")
            if isinstance(d, (int, float)):
                v = d
            elif isinstance(d, dict):
                v = d.get("fate")
            else:
                v = None
            o["deltas"] = {"fate": int(v)} if isinstance(v, (int, float)) else {}
    return acts


def fill_missing_branches(acts: list[dict], branches: dict, endings: list[dict]) -> int:
    """LLM 常漏部分「角色×幕×选项」的演变文案。落库前按选项语义补全，避免整篇因文案缺口失败。
    返回补全数量；已有文案不覆盖。"""
    titles = {str(e.get("id") or ""): str(e.get("title") or "") for e in endings or []}
    n = 0
    for a in acts or []:
        for i, o in enumerate(a.get("choices") or []):
            key = f"{a.get('character_id')}:{a.get('no')}:{i}"
            if str(branches.get(key) or "").strip():
                continue
            label = str(o.get("label") or "这一选择").strip()[:16]
            g = str(o.get("goto") or "").strip()
            fate = (o.get("deltas") or {}).get("fate")
            if g.startswith("ending:") and titles.get(g[len("ending:"):]):
                text = f"「{label}」改变了你的处境，最终走向「{titles[g[len('ending:'):]]}」。"
            elif isinstance(fate, (int, float)) and fate > 0:
                text = f"「{label}」让局势稍稍转向有利的一面。"
            elif isinstance(fate, (int, float)) and fate < 0:
                text = f"「{label}」让局势开始向不利的方向滑落。"
            else:
                text = f"「{label}」暂时没有改变眼前的局面。"
            branches[key] = text[:40]
            n += 1
    return n


def check_choice_structure(acts: list[dict]) -> list[str]:
    """轻量选项结构守卫（S2 即调用）：每幕必须同时有史料选项（plausible=false）与推演选项（plausible=true）。"""
    issues = []
    for a in acts or []:
        choices = [c for c in (a.get("choices") or []) if isinstance(c, dict)]
        no = a.get("no")
        if not any(c.get("plausible") is False for c in choices):
            issues.append(f"第{no}幕缺少史料选项")
        if not any(c.get("plausible") is True for c in choices):
            issues.append(f"第{no}幕缺少推演选项")
    return issues


def _norm_idx_list(raw) -> list[int]:
    """宽松归一素材序号列表：str 数字/整值 float/bool 过滤 → int 去重（不做过界检查）。"""
    idxs: list[int] = []
    for i in (raw if isinstance(raw, list) else []):
        if isinstance(i, bool):
            continue
        if isinstance(i, int):
            v = i
        elif isinstance(i, float) and i.is_integer():
            v = int(i)
        elif isinstance(i, str) and i.strip().lstrip("-").isdigit():
            v = int(i.strip())
        else:
            continue
        if v not in idxs:
            idxs.append(v)
    return idxs


def normalize_choice_sources(acts: list[dict], n_sources: int) -> None:
    """幕选项 source_idx 确定性归一：str 数字/整值 float → int、过滤越界、去重、非列表置空。
    LLM 常输出 ["3"]、3.0 或漏给；角色卡在 S1 有 audit_candidates 归一，幕选项此前裸奔过守卫。"""
    for a in acts or []:
        for c in a.get("choices") or []:
            c["source_idx"] = [v for v in _norm_idx_list(c.get("source_idx")) if 0 <= v < n_sources]


def backfill_choice_sources(acts: list[dict], characters: list[dict], n_sources: int) -> int:
    """史料选项（plausible=false）归一后仍无有效 source_idx 时，回填同角色卡的有效素材序号
    （幕与角色卡同属一条角色线，素材依据语义一致；角色卡在 S1 已过 audit 归一）。
    背景：LLM 整本重生成（采纳洞察修订）时普遍漏给幕选项 source_idx，
    2026-12-06 赤壁之战重生成 6 幕全挂「史料选项无有效 source_idx」。
    返回回填的选项数。"""
    char_src: dict[str, list[int]] = {}
    for c in characters or []:
        cid = str(c.get("id") or "")
        idxs = [v for v in _norm_idx_list(c.get("source_idx")) if 0 <= v < n_sources]
        if cid and idxs:
            char_src[cid] = idxs
    filled = 0
    for a in acts or []:
        src = char_src.get(str(a.get("character_id") or ""))
        if not src:
            continue
        for ch in a.get("choices") or []:
            if ch.get("plausible") is False and not ch.get("source_idx"):
                ch["source_idx"] = list(src)
                filled += 1
    return filled


def clamp_choices(acts: list[dict], max_plausible: int = 2) -> None:
    """确定性归一：每幕推演选项（plausible=true）最多保留前 2 个，超出截断。
    史料选项（plausible=false）不数在推演额度内，不动。"""
    for a in acts or []:
        choices = a.get("choices") or []
        seen = 0
        keep = []
        for o in choices:
            if o.get("plausible"):
                seen += 1
                if seen > max_plausible:
                    continue
            keep.append(o)
        a["choices"] = keep


def check_real_path(acts: list[dict], endings: list[dict]) -> tuple[bool, str]:
    """正史路径回归（按角色分别校验，分支化）：每角色专属剧情线沿 goto 边全选史料选项 →
    必须命中**该角色** real 结局。goto 指定结局时直接结算（老师编排优先于 fate 规则），
    缺省线尾走 fate 阈值（复用 sandbox_checks）。"""
    lines = {}
    for a in acts:
        lines.setdefault(str(a.get("character_id") or ""), []).append(a)
    for cid, _alist in sorted(lines.items()):
        es = [e for e in endings if str(e.get("character_id") or "") == cid]
        if not es:
            return False, f"角色{cid} 无结局"
        real = next((e for e in es if e.get("real")), None)
        if not real:
            return False, f"角色{cid}: 缺少真实结局标记"
        visited, goto_eid = _hist_walk(acts, cid)
        if goto_eid:
            hit = next((e for e in endings if str(e.get("id") or "") == goto_eid), None)
            if hit is None or str(hit.get("character_id") or "") != cid:
                return False, f"角色{cid}: 正史路径 goto 结局 {goto_eid} 缺失或不属于该角色"
            if hit.get("id") != real.get("id"):
                return False, f"角色{cid}: 正史路径 goto 指定「{hit.get('title')}」而非「{real.get('title')}」，请在画布调整该史料选项的去向"
            continue
        if not visited:
            return False, f"角色{cid}: 正史路径为空"
        for a in visited:
            if not any(o.get("plausible") is False for o in a.get("choices") or []):
                return False, f"角色{cid}: 第{a.get('no')}幕缺少史料选项，无法回归正史路径"
        nodes = _as_nodes(visited)
        ok, why = sc.check_hist_path(nodes, BARS, es)
        if not ok:
            return False, f"角色{cid}: {why}"
    return True, ""


def calibrate_to_real(acts: list[dict], endings: list[dict]) -> list[str]:
    """确定性校准（按角色分别进行，复用 sandbox_checks.calibrate_to_real），把调整写回 acts 选项 deltas。
    分支化：只沿该角色正史路径**实际访问**的幕校准（goto 跳过的幕不参与）；正史选项被老师
    显式 goto 到非 real 结局时无法自动校准，返回说明交人工处理。"""
    lines = {}
    for a in acts:
        lines.setdefault(str(a.get("character_id") or ""), []).append(a)
    notes: list[str] = []
    for cid, _alist in sorted(lines.items()):
        es = [e for e in endings if str(e.get("character_id") or "") == cid]
        visited, goto_eid = _hist_walk(acts, cid)
        if goto_eid:
            hit = next((e for e in endings if str(e.get("id") or "") == goto_eid), None)
            real = next((e for e in es if e.get("real")), None)
            if not hit or not real or hit.get("id") != real.get("id"):
                notes.append(f"角色{cid} 正史路径 goto 指定非 real 结局，无法自动校准，请人工调整")
                continue
        if not visited:
            continue
        nodes = _as_nodes(visited)
        notes += [f"角色{cid} {n}" for n in sc.calibrate_to_real(nodes, BARS, es)]
        for a in visited:
            node = next((n for n in nodes if n["id"] == f"A{a.get('no')}"), None)
            if not node:
                continue
            for i, o in enumerate(a.get("choices") or []):
                if i < len(node["opts"]):
                    o["deltas"] = node["opts"][i].get("deltas") or o.get("deltas") or {}
    return notes


def judge_fate(acts: list[dict], endings: list[dict]) -> dict:
    """按当前走到的各幕选择（调用方以 deltas 累计 fate 值）判定结局——**单角色剧情线**结算用：
    acts/endings 传入同一角色的剧情线与结局组（演练端结算复用 endings rule，由 check_script 保证可解析）。"""
    values = {"fate": FATE_START}
    for a in sorted(acts, key=lambda a: a.get("no") or 0):
        for o in a.get("choices") or []:
            d = (o.get("deltas") or {}).get("fate")
            if o.get("chosen") and isinstance(d, (int, float)):
                values["fate"] += int(d)
    return sc.judge_ending(values, endings)
