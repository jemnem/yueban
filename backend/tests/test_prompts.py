"""Prompt 模板化一致性：覆盖检查 + 可 format 检查 + 逐字节回归 + per-agent 模型映射。"""
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

from app.agents import roles  # noqa: E402
from app.config import settings  # noqa: E402
from app.prompts import loader  # noqa: E402
from app.tools import llm_client  # noqa: E402

# llm_client 全部已知 agent 名（chat_json/chat_stream 第一参数）
AGENTS = [
    "source_audit", "fact_extract", "kg_extract", "cluster", "question_gen", "question_select",
    "figure_plan", "inquiry_package", "deep_analysis", "argument_check",
    "sandbox_points", "sandbox_situation", "sandbox_review",
    "fact_check", "suitability", "theme_select", "coverage_check",
]

_SRC = [{"title": "t", "excerpt": "e", "authority_level": 4}]
_DIMS = [{"dim": "时间", "facts": [{"text": "洋务运动起于1861年", "track": "zhihu_ext", "source_idx": [0]}]}]


def test_all_agents_have_template():
    for a in AGENTS:
        assert loader.load(a), f"缺模板: prompts/{a}.md"


def test_every_template_is_formattable():
    for a in AGENTS:
        tpl = loader.load(a)
        assert tpl.format_map(defaultdict(lambda: "X")) is not None, f"{a} 不可 format"


def _old_fact_extract(open_mode: bool) -> str:
    course = {"name": "辛亥革命", "outline": ["要点一", "要点二"], "era": (1894, 1912) if not open_mode else None}
    outline = "；".join(course["outline"]) or "（无预设学习要点，纯知乎素材课外拓展）"
    era = course.get("era")
    era_line = f"\n- 时代范围 {era[0]}-{era[1]}：只抽取该范围内的史实，凡日期在范围外的内容（含当代新闻/展览/纪念报道）一律不得作为事实" if era else ""
    listing = "\n".join(f"[{i}] 权威{s['authority_level']} 《{s['title']}》：{s['excerpt'][:900]}" for i, s in enumerate(_SRC))
    track_rule = ("- 每条 <=90 字，只写事实不评价（禁止 因此/所以/这说明/可见/我们应该）\n"
                  "- 优先挑素材里最出人意料的具体细节：数字、天数、金额、人物关系、反常做法——不写教科书式概括\n"
                  "- 每条必须标注引用的素材序号（至少 1 个），track 一律填 zhihu_ext\n"
                  "- 素材之间互相矛盾的，取多数素材或权威更高素材的说法，不写存疑内容") if open_mode else \
                 ("- 每条 <=90 字，只写事实不评价（禁止 因此/所以/这说明/可见/我们应该）\n"
                  "- 优先挑素材里最出人意料的具体细节：数字、天数、金额、人物关系、反常做法——不写教科书式概括\n"
                  "- 每条必须标注引用的素材序号（至少 1 个）\n"
                  "- 与学习要点一致的标 textbook，纯知乎扩展且仅当所有引用素材权威等级>=3 才标 zhihu_ext")
    # 有意变更基准（提案 lesson-dimensions-narrative：维度扩为 7 维、按维度分节要求；后放宽各维条数上限；
    # 2026-12-06 时间/经过维度强制公元纪年——年号纪年（如建安十三年）无法被幕次锚点投影 _YEAR_RE 识别，
    # 赤壁之战曾因此 fail closed「素材缺少年份事实」）
    return f"""课题《{course['name']}》学习要点：{outline}

素材（含权威等级）：
{listing}

任务：按 时间/地点/人物/事件/起因/经过/结果 七个维度抽取关键**历史**事实。要求：{era_line}
- 只写史实，排除当代新闻、展览、纪念活动、影视作品等非历史内容
- 排除假设性推演：素材中的"如果/假如/假设"类问答是观点游戏，不是史实，不得作为事实抽取（哪怕听起来像真的）
- 时间：3-6 条，覆盖相关事件的时间节点（酝酿/爆发/关键转折/余波均可列）；年号/干支等纪年一律换算成公元年份，并以阿拉伯数字写入事实文本（如「建安十三年（公元208年）…」），换算以通行史学结论为准
- 人物：3-6 条，多位相关人物各一行关键事实（含执行层人物）
- 地点：2-4 条
- 事件：2-4 条（此维不上屏，但仍是 KG/沙盘下游数据源，须正常抽取）
- 条数宁多勿缺：宁可条目多但每条都须有素材依据，不得凑数编造
- 起因：结构性背景（制度/经济/矛盾积累）与直接导火索各 1 条
- 经过：按阶段推进的关键转折 1-2 条，须含标志性事件或日期，日期年份用公元阿拉伯数字
- 结果：直接后果与深远影响各 1 条，含具体数字优先
{track_rule}

只输出 JSON：{{"dims": [{{"dim": "时间", "facts": [{{"text": "...", "track": "textbook|zhihu_ext", "source_idx": [0]}}]}}]}}"""


def _new_fact_extract(open_mode: bool) -> str:
    course = {"name": "辛亥革命", "outline": ["要点一", "要点二"], "era": (1894, 1912) if not open_mode else None}
    outline = "；".join(course["outline"]) or "（无预设学习要点，纯知乎素材课外拓展）"
    era = course.get("era")
    era_line = f"\n- 时代范围 {era[0]}-{era[1]}：只抽取该范围内的史实，凡日期在范围外的内容（含当代新闻/展览/纪念报道）一律不得作为事实" if era else ""
    listing = "\n".join(f"[{i}] 权威{s['authority_level']} 《{s['title']}》：{s['excerpt'][:900]}" for i, s in enumerate(_SRC))
    track_rule = ("- 每条 <=90 字，只写事实不评价（禁止 因此/所以/这说明/可见/我们应该）\n"
                  "- 优先挑素材里最出人意料的具体细节：数字、天数、金额、人物关系、反常做法——不写教科书式概括\n"
                  "- 每条必须标注引用的素材序号（至少 1 个），track 一律填 zhihu_ext\n"
                  "- 素材之间互相矛盾的，取多数素材或权威更高素材的说法，不写存疑内容") if open_mode else \
                 ("- 每条 <=90 字，只写事实不评价（禁止 因此/所以/这说明/可见/我们应该）\n"
                  "- 优先挑素材里最出人意料的具体细节：数字、天数、金额、人物关系、反常做法——不写教科书式概括\n"
                  "- 每条必须标注引用的素材序号（至少 1 个）\n"
                  "- 与学习要点一致的标 textbook，纯知乎扩展且仅当所有引用素材权威等级>=3 才标 zhihu_ext")
    return loader.load("fact_extract").format(
        topic=course["name"], outline=outline, listing=listing, era_line=era_line, track_rule=track_rule
    )


def test_fact_extract_byte_identical_with_and_without_era():
    for open_mode in (False, True):
        assert _new_fact_extract(open_mode) == _old_fact_extract(open_mode)


def _old_fact_check(payload: str, outline: list[str], kg_line: str) -> str:
    basis = f"学习要点：{'；'.join(outline)}\n" if outline else "本课题无预设学习要点，以确凿历史常识为基准。\n"
    rule = "" if outline else "开放模式：只剔除与公认史实明显矛盾或凭空虚构的内容，素材间可互证的观点分歧不剔除。\n"
    return (f"逐条核对事实是否与学习要点冲突或属明显史实错误。只输出确有硬伤的（时间错、地点错、人物错、虚构事件）。"
            f"对每个硬伤，引用该事实原文中连续的 6-12 个字作为 bad 片段。\n"
            f"{basis}事实：{payload}{kg_line}\n{rule}"
            f"若提供三元组，须核对人物与事件的对应关系及年代是否与三元组矛盾（张冠李戴、年代错配）。"
            f"三元组与学习要点冲突时以学习要点为准。\n"
            f'只输出 JSON：{{"verdict": "pass|reject", "bad": ["原文片段", ...], "issues": ["..."]}}')


def test_fact_check_byte_identical_kg_and_open_mode(monkeypatch):
    captured = {}
    for outline, kg in ((["要点"], {"triples": [{"s": "s", "p": "p", "o": "o", "source_idx": [0]}]}),
                        (["要点"], None), ([], None)):
        monkeypatch.setattr(roles, "chat_json", lambda a, p, captured=captured, **k: captured.update(prompt=p) or {"verdict": "pass", "bad": []})
        roles.fact_check({"name": "x", "outline": outline}, _DIMS, kg=kg)
        kg_line = f"\n有效关系三元组（核对基准）：{__import__('json').dumps(kg['triples'], ensure_ascii=False)[:1500]}\n" if kg else ""
        payload = __import__("json").dumps(_DIMS, ensure_ascii=False)[:4500]
        assert captured["prompt"] == _old_fact_check(payload, outline, kg_line)


def test_suitability_byte_identical(monkeypatch):
    captured = {}
    monkeypatch.setattr(roles, "chat_json", lambda a, p, **k: captured.update(prompt=p) or {"verdict": "pass", "issues": []})
    roles.suitability_check(_DIMS, extra_text="学生的话")
    payload = __import__("json").dumps(
        {"facts": _DIMS, "student_text": "学生的话"},
        ensure_ascii=False)[:3500]
    old = (f"审核以下面向学习者的历史课件内容与学习者自由表达，只拦截**硬性**问题：美化侵略、违背公序良俗、"
           f"与公认史实或主流史学共识相悖的政治性评价、侮辱性表述。判断以公认史实与主流史学共识为准：史料中出现的"
           f"表述（如同盟会纲领原文、历史人物活动）不属于问题；对表述方式有改进空间的，"
           f"verdict 仍为 pass 并把建议写入 issues（后续转人工标注）。\n内容：{payload}\n"
           f'只输出 JSON：{{"verdict": "pass|reject", "issues": ["..."]}}')
    assert captured["prompt"] == old


def test_per_agent_model_mapping(monkeypatch):
    captured = {}

    class FakeResp:
        status_code = 200  # 新契约：chat 走状态码分派（429/5xx 可重试，其余 4xx 直接抛）

        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": "{}"}}], "usage": {}}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["body"] = json
        return FakeResp()

    monkeypatch.setattr(httpx, "post", fake_post)
    monkeypatch.setattr(llm_client, "_record", lambda *a, **k: None)
    monkeypatch.setattr(settings, "llm_models_json", '{"fact_check": "m2"}')
    llm_client.chat("fact_check", "p")
    assert captured["body"]["model"] == "m2"
    llm_client.chat("source_audit", "p")
    assert captured["body"]["model"] == settings.llm_model


def test_model_for_falls_back_to_default(monkeypatch):
    monkeypatch.setattr(settings, "llm_models_json", '{"a": "m1"}')
    assert llm_client._model_for("a") == "m1"
    assert llm_client._model_for("b") == settings.llm_model
