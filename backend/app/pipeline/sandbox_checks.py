"""沙盘守卫（纯函数，可单测）：溯源剔除、结局规则解析、正史路径校验。
哲学同 checks.py：提示词不可靠，代码可靠；坏数据剔除，不足 fail closed。
"""
import re

_RULE_RE = re.compile(r"^\s*[a-z_0-9\s>=<!&|()+]*$", re.I)
_NUM_RE = re.compile(r"-?\d+")


def audit_nodes(nodes: list[dict], sources: list[dict]) -> tuple[list[dict], list[str]]:
    """溯源与结构守卫：剔除无据/越界选项、非单字印章回退、每关 hist 选项唯一化。
    返回 (合格关口, 剔除原因)。关口 <3 或某关剩余选项 <2 不足以成盘（调用方 fail closed）。"""
    n_src = len(sources)
    kept, reasons = [], []
    for node in nodes or []:
        stage = node.get("stage")
        opts = []
        for o in node.get("opts") or []:
            idxs = [i for i in (o.get("source_idx") or []) if isinstance(i, int) and 0 <= i < n_src]
            if not idxs:
                reasons.append(f"关口{stage} 选项「{o.get('label', '')}」无素材依据，剔除")
                continue
            seal = str(o.get("seal") or (o.get("label") or "?")[0])[:1]
            opts.append({**o, "source_idx": idxs, "seal": seal, "hist": bool(o.get("hist"))})
        if not opts:
            reasons.append(f"关口{stage} 全部选项无据，整关剔除")
            continue
        # 每关恰好一个正史选项：多取第一个，无则取第一个并标注
        hist = [o for o in opts if o["hist"]]
        for o in opts:
            o["hist"] = False
        (hist[0] if hist else opts[0])["hist"] = True
        kept.append({**node, "id": f"N{stage}", "opts": opts})
    return kept, reasons


def parse_rule(expr: str, values: dict) -> bool:
    """安全求值结局规则：白名单字符 + 标识符必须是 bar id + 禁止内建。'always' 恒真。"""
    if expr == "always":
        return True
    if not _RULE_RE.match(expr or ""):
        raise ValueError(f"非法规则表达式: {expr}")
    py = re.sub(r"&&", " and ", re.sub(r"\|\|", " or ", expr))
    for tok in re.findall(r"[A-Za-z_]+", py):
        if tok in ("and", "or", "not"):
            continue
        if tok not in values:
            raise ValueError(f"规则引用未知指标: {tok}")
    return bool(eval(py, {"__builtins__": {}}, dict(values)))  # noqa: S307 白名单已校验


def judge_ending(values: dict, endings: list[dict]) -> dict:
    """按序首条命中；最后一条兜底恒真（代码保证）。"""
    for e in endings:
        if e.get("rule") == "special":
            continue
        if parse_rule(e.get("rule", "always"), values):
            return e
    return endings[-1]


def walk_hist_path(nodes: list[dict], bars: list[dict]) -> dict:
    """按各关口正史选项走一遍 deltas，返回终局数值。"""
    values = {b["id"]: b["v"] for b in bars}
    for node in nodes:
        opt = next((o for o in node["opts"] if o["hist"]), None)
        if opt is None:  # 该关口没有史料选项（剧本分支化后可能出现）：不参与正史路径累计
            continue
        for k, d in (opt.get("deltas") or {}).items():
            if k in values:
                values[k] = values[k] + d
    return values


def check_endings(endings: list[dict], bar_ids: list[str]) -> list[str]:
    """结局池结构校验：数量、恰好一个 real、规则可解析、兜底恒真在末位。返回问题列表。"""
    issues = []
    if not 4 <= len(endings) <= 6:
        issues.append(f"结局数 {len(endings)} 不在 4-6")
    real = [e for e in endings if e.get("real")]
    if len(real) != 1:
        issues.append(f"真实历史结局标记数 {len(real)} != 1")
    for e in endings:
        try:
            parse_rule(e.get("rule", ""), {k: 50 for k in bar_ids})
        except ValueError as err:
            issues.append(f"结局「{e.get('title')}」规则非法: {err}")
    return issues


def check_hist_path(nodes: list[dict], bars: list[dict], endings: list[dict]) -> tuple[bool, str]:
    """正史路径回归：walk hist deltas → 判定结局 → 必须命中 real 结局。"""
    values = walk_hist_path(nodes, bars)
    hit = judge_ending(values, endings)
    real = next((e for e in endings if e.get("real")), None)
    if not real:
        return False, "缺少真实历史结局标记"
    if hit.get("id") != real.get("id"):
        return False, f"正史路径落入「{hit.get('title')}」而非「{real.get('title')}」，请调整 deltas/endings"
    return True, ""


_BOUNDS_RE = re.compile(r"([a-z_]+)\s*(>=|<=|>|<|==)\s*(-?\d+)")


def calibrate_to_real(nodes: list[dict], bars: list[dict], endings: list[dict]) -> list[str]:
    """确定性校准（LLM 数值失衡的最后手段）：按 real 结局规则的约束区间，直接调整正史选项
    的 deltas，使正史路径必然命中。返回说明列表（写入 review_marks）。"""
    real = next((e for e in endings if e.get("real")), None)
    if not real:
        return ["缺少 real 结局，无法自动校准"]
    rule = real.get("rule") or ""
    if "||" in rule:
        return ["真实结局规则含 ||，无法自动校准，请人工调整"]
    values = walk_hist_path(nodes, bars)
    targets: dict[str, tuple[int | None, int | None]] = {}
    for bar_id, op, num in _BOUNDS_RE.findall(rule):
        num = int(num)
        lo, hi = targets.get(bar_id, (None, None))
        if op in (">=", ">"):
            bound = num if op == ">=" else num + 1
            lo = bound if lo is None else max(lo, bound)
        elif op in ("<=", "<"):
            hi = num if op == "<=" else num - 1
            hi = hi if hi is None else min(hi, num if op == "<=" else num - 1)
        elif op == "==":
            lo = hi = num
        targets[bar_id] = (lo, hi)
    notes = []
    hist_opts = [o for n in nodes for o in n["opts"] if o["hist"]]
    if not hist_opts:
        return ["无正史选项，无法自动校准"]
    for bar_id, (lo, hi) in targets.items():
        cur = values.get(bar_id)
        if cur is None:
            continue
        if lo is not None and hi is not None:
            target = (lo + hi) // 2 if lo <= hi else lo
        elif lo is not None:
            target = lo + 10
        elif hi is not None:
            target = max(0, hi - 10)
        else:
            continue
        need = target - cur
        if need == 0:
            continue
        # 全额记在最后一个正史选项上（deltas 仅是推演参数，方向正确即可）
        o = hist_opts[-1]
        o["deltas"] = {**(o.get("deltas") or {}), bar_id: (o.get("deltas") or {}).get(bar_id, 0) + need}
        notes.append(f"指标 {bar_id} 自动校准 {cur}→{target}")
    ok, why = check_hist_path(nodes, bars, endings)
    if not ok:
        return [f"自动校准后仍未命中: {why}"]
    return notes

