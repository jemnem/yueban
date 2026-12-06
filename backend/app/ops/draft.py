"""AI 诊断与起草（ops-mvp1，design D6）：唯一 LLM 调用点。

- 系统提示词照搬方案文档 §14.1（AI 不判定、不创作新内容、不直接发布）；
- 输入：目标角色剧本切片（characters/acts/endings/branches，避免整本超长）+ 证据摘要；
- 输出严格校验四字段（title ≤30 / diagnosis ≤200 / revision_brief / expected_effect 非空字符串）；
- 校验失败或调用异常 → fail-closed 返回 None（降级纯数据卡）；
- 每轮最多 2 次调用（按角色差距降序，由调用方排好序后传入）。
"""
import json

from ..models import Lesson
from ..tools.llm_client import chat_json

_MAX_CARDS_PER_RUN = 2  # 每轮洞察最多 2 次 LLM

SYSTEM_TEMPLATE = """你是历史课题剧本杀内容的「主编助理」。规则引擎已完成判定：
- 课题《{topic}》完局率 {lesson_rate}%（同类课题中位数 {median}%，样本 {n} 局，≥10 局方有效）
- 角色 {char} 完局率 {char_rate}%，显著低于同课题对照组（{siblings}）

请通读下方《{topic}》角色 {char} 剧本全文，完成诊断并给出修订指令。

要求：
1. 读者是教研与运营人员，不是程序员：全文禁止出现剧本配置的内部
   字段名与技术标识（如 plausible、knows、facts、fate、acts/branches、
   幕次或结局的编号 id 等），一律用业务语言转述——如「该选项被标为
   不可信」「角色已知信息与选项矛盾」「抉择积分未达结局门槛」；
   幕次用「第 X 幕」指代，引用剧情时转述情节内容而非罗列属性值。
2. 诊断必须落到剧本文本的具体位置与具体问题（节奏 / 线索密度 /
   人物关系负荷 / 决策难度），并引用剧情原文作为依据；禁止泛泛评价。
   diagnosis 不得超过 200 字（硬上限，超限输出作废）：只引用 2-3 处
   关键剧情原文，其余从略，不逐项罗列。
3. 修订遵循最小修改原则：只复用剧本既有信息，不引入新史实、
   新人物、新线索；不得改变结局走向与历史结论。
4. 一张卡只针对一个主要问题；预期效果必须指向「该角色完局率回升」。
5. 输出严格为 JSON（schema 见下），不要输出任何其他内容。

输出 schema：
{{"title": "≤30字，说清对哪个角色做什么",
  "diagnosis": "≤200字（硬上限，超限作废）：问题定位 + 2-3 处关键剧情原文依据，不逐项罗列",
  "revision_brief": "修订指令：改哪几幕的什么选择/规则、怎么改，用业务语言描述并明确不做什么（只改目标角色，其余角色/结局/史实保持不变）",
  "expected_effect": "一句话预期（该角色完局率回升 → 带动课题完局率）"}}"""


def character_slice(script_json: dict | None, character_id: str) -> dict:
    """目标角色剧本切片：该角色的 characters/acts/endings + 相关 branches（design D6 防超长）"""
    d = script_json or {}
    acts = [a for a in (d.get("acts") or []) if isinstance(a, dict) and a.get("character_id") == character_id]
    act_ids = {a.get("id") or f"{character_id}-a{a.get('no')}" for a in acts}
    branches = {k: v for k, v in (d.get("branches") or {}).items() if k in act_ids}
    return {
        "meta": d.get("meta") or {},
        "timeline": d.get("timeline") or [],
        "characters": [c for c in (d.get("characters") or [])
                       if isinstance(c, dict) and c.get("id") == character_id],
        "acts": acts,
        "endings": [e for e in (d.get("endings") or [])
                    if isinstance(e, dict) and e.get("character_id") == character_id],
        "branches": branches,
    }


def _sibling_text(evidence: dict) -> str:
    sibs = evidence.get("siblings") or []
    return "、".join(f"{s.get('name') or s.get('id')} {s.get('rate')}%(n={s.get('n')})" for s in sibs) or "无"


def build_prompt(lesson: Lesson, character_id: str, char_name: str, evidence: dict) -> str:
    """系统提示词填充 + 角色剧本切片（系统词进 system，剧本全文进 prompt）"""
    system = SYSTEM_TEMPLATE.format(
        topic=lesson.topic, lesson_rate=evidence.get("lesson_rate"), median=evidence.get("median"),
        n=evidence.get("lesson_n"), char=char_name or character_id,
        char_rate=evidence.get("char_rate"), siblings=_sibling_text(evidence))
    script_slice = json.dumps(character_slice(lesson.script_json, character_id),
                              ensure_ascii=False)
    prompt = (f"[角色 {char_name or character_id} 剧本全文（证据窗口 "
              f"{evidence.get('window', {}).get('days')} 天，首次尝试口径）]\n{script_slice}")
    return system, prompt


def _valid_card(card: dict) -> dict | None:
    """严格校验四字段；不合规一律 fail-closed"""
    if not isinstance(card, dict):
        return None
    title, diagnosis = card.get("title"), card.get("diagnosis")
    brief, effect = card.get("revision_brief"), card.get("expected_effect")
    if not all(isinstance(v, str) and v.strip() for v in (title, diagnosis, brief, effect)):
        return None
    if len(title.strip()) > 30 or len(diagnosis.strip()) > 200:
        return None
    return {"title": title.strip(), "diagnosis": diagnosis.strip(),
            "revision_brief": brief.strip(), "expected_effect": effect.strip()}


def draft_card(lesson: Lesson, character_id: str, char_name: str, evidence: dict) -> tuple[dict | None, bool]:
    """单卡诊断：返回 (llm_card|None, called)。
    called = 实际发生了 LLM 调用（无论校验是否通过，供运行摘要与 llm_usage 对账）；
    llm_card 为 None 即 fail-closed 降级纯数据卡（design D6，此时调用方置 llm_used=False）。"""
    try:
        system, prompt = build_prompt(lesson, character_id, char_name, evidence)
        card = chat_json("ops_diagnose", prompt, lesson_id=lesson.id, system=system)
        return _valid_card(card), True
    except Exception:  # 网络/解析异常 → 降级纯数据卡
        return None, False


def draft_cards(lesson: Lesson, specs: list[dict], char_names: dict[str, str] | None = None,
                max_calls: int = _MAX_CARDS_PER_RUN) -> tuple[list[dict], int]:
    """为同一课题的命中规格起草（specs 已按差距降序排列）：最多 max_calls 次 LLM，其余只带证据。
    就地给 spec 填 llm_card / llm_used，返回 (specs, calls)（= 实际调用数，对账 llm_usage）。
    运行层用剩余预算控制跨课题全局 ≤2 次。"""
    names = char_names or {}
    calls = 0
    for sp in specs:
        if calls >= max_calls:
            sp["llm_card"], sp["llm_used"], sp["_called"] = None, False, False
            continue
        card, called = draft_card(lesson, sp["character_id"],
                                  names.get(sp["character_id"], sp["character_id"]),
                                  sp["evidence"])
        sp["llm_card"], sp["llm_used"], sp["_called"] = card, card is not None, called
        if called:
            calls += 1
    return specs, calls
