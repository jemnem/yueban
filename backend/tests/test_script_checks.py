"""剧本杀守卫单测（tasks 1.3 + 修订契约）：timeline 投影 / 候选溯源判别 / 按角色剧情线结构守卫各拒绝路径 / 按角色正史路径校准"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from script_fixtures import make_script, make_timeline  # noqa: E402

from app.pipeline import script_checks as kc  # noqa: E402


def test_project_timeline_from_content():
    content = {"sections": [
        {"dim": "时间", "fact": [{"text": "755年安史之乱爆发", "sources": [1]}, {"text": "局势持续恶化", "sources": [1]}]},
        {"dim": "经过", "fact": [{"text": "756年叛军攻潼关", "sources": [2]}]},
        {"dim": "人物", "fact": [{"text": "757年某人做了什么", "sources": [1]}]},  # 非时间/经过维 → 不投影
    ]}
    tl = kc.project_timeline(content)
    assert [t["year"] for t in tl] == ["755", "756"], "年份升序、无年份事实跳过、其他维度不投影"
    assert tl[0]["source_idx"] == [0], "1-based sources → 0-based source_idx"


def test_project_timeline_empty():
    assert kc.project_timeline(None) == []
    assert kc.project_timeline({}) == []


def test_audit_candidates_guards():
    cands = [
        {"name": "颜杲卿", "identity": "常山太守", "real_choice": "起兵牵制", "source_idx": [0]},
        {"name": "无据者", "identity": "x", "real_choice": "y", "source_idx": [9]},      # 越界 → 剔除
        {"name": "架空者", "identity": "x", "real_choice": "y", "source_idx": [0]},      # 判别 false → 剔除
        {"name": "缺字段", "identity": "x", "source_idx": [0]},                          # 缺 real_choice → 剔除
    ]
    verdicts = [{"index": 2, "grounded": False, "reason": "主角级人物"}]
    kept, reasons = kc.audit_candidates(cands, verdicts, n_sources=3)
    assert [c["name"] for c in kept] == ["颜杲卿"]
    assert len(reasons) == 3
    assert any("主角级人物" in r for r in reasons)  # 保留判别 Agent 的真实原因


def test_check_script_happy():
    issues = kc.check_script(make_script(), make_timeline(), n_sources=3)
    assert issues == []


def test_fill_missing_branches_covers_every_choice():
    acts = [{"character_id": "c1", "no": 1, "choices": [
        {"label": "据城死守", "plausible": False, "deltas": {"fate": 5}},
        {"label": "弃城而走", "plausible": True, "deltas": {"fate": -8}, "goto": "ending:e2"},
    ]}]
    branches = {"c1:1:0": "已有文案"}
    filled = kc.fill_missing_branches(acts, branches, [{"id": "e2", "title": "败退"}])
    assert filled == 1
    assert branches["c1:1:0"] == "已有文案"
    assert "败退" in branches["c1:1:1"]


def test_check_choice_structure_requires_both_types():
    acts = [{"no": 1, "choices": [{"plausible": True}]},
            {"no": 2, "choices": [{"plausible": False}]}]
    issues = kc.check_choice_structure(acts)
    assert any("第1幕缺少史料选项" in i for i in issues)
    assert any("第2幕缺少推演选项" in i for i in issues)


def test_check_real_path_missing_hist_option_fails_cleanly():
    """某幕没有史料选项时应返回可读失败原因，而不是 NoneType 崩溃。"""
    s = make_script()
    s["acts"][0]["choices"] = [{"plausible": True, "label": "只有推演选项"}]
    ok, why = kc.check_real_path(s["acts"], s["endings"])
    assert ok is False
    assert "缺少史料选项" in why


def test_check_script_accepts_three_characters():
    assert kc.check_script(make_script(n_chars=3), make_timeline(), 3) == []


def test_check_script_rejections():
    s = make_script()
    s["characters"] = s["characters"][:2]
    assert any("角色数" in i for i in kc.check_script(s, make_timeline(), 3))

    s = make_script()
    del s["characters"][0]["real_choice"]
    assert any("缺 身份/处境/信息差/真实选择" in i for i in kc.check_script(s, make_timeline(), 3))

    s = make_script()
    s["characters"][0]["source_idx"] = []
    assert any("无有效 source_idx" in i for i in kc.check_script(s, make_timeline(), 3))

    s = make_script()
    c0_acts = [a for a in s["acts"] if a["character_id"] == "c0"]
    s["acts"].remove(c0_acts[-1])  # c0 剧情线只剩 2 幕
    assert any("角色「小人物0」的剧情线只有 2 幕" in i
               for i in kc.check_script(s, make_timeline(), 3))

    s = make_script()
    s["acts"][0]["anchor_year"] = "9999"
    assert any("不在共享时间线投影" in i for i in kc.check_script(s, make_timeline(), 3))

    s = make_script()
    for c in s["acts"][0]["choices"]:
        c["plausible"] = True
    assert any("无史料记载选项" in i for i in kc.check_script(s, make_timeline(), 3))

    s = make_script(choices_per_act=4)
    issues = kc.check_script(s, make_timeline(), 3)
    assert any("推演选项 3 > 2" in i for i in issues)

    s = make_script()
    del s["branches"][list(s["branches"])[0]]
    assert any("branches 缺演变后果" in i for i in kc.check_script(s, make_timeline(), 3))

    s = make_script()
    s["endings"][0]["rule"] = "fate > __import__('os').system('x')"
    assert any("rule 非法" in i for i in kc.check_script(s, make_timeline(), 3))


def test_check_script_rejects_act_without_character_id():
    s = make_script()
    del s["acts"][0]["character_id"]
    assert any("缺少角色归属" in i
               for i in kc.check_script(s, make_timeline(), 3))
    s2 = make_script()
    s2["acts"][0]["character_id"] = "c99"
    assert any("不在角色列表中" in i for i in kc.check_script(s2, make_timeline(), 3))


def test_check_script_rejects_identical_lines():
    """差异化校验：两名角色剧情线（title + 选项序列）完全相同 → fail"""
    s = make_script()
    c1_acts = [a for a in s["acts"] if a["character_id"] == "c1"]
    c0_acts = [a for a in s["acts"] if a["character_id"] == "c0"]
    for a0, a1 in zip(c0_acts, c1_acts, strict=False):
        a1["title"], a1["scene"] = a0["title"], a0["scene"]
        a1["choices"] = [dict(o) for o in a0["choices"]]
    assert any("剧情线完全相同" in i for i in kc.check_script(s, make_timeline(), 3))


def test_check_script_endings_by_character():
    s = make_script()
    s["endings"][1]["real"] = False  # c0 组失去 real
    assert any("角色c0 真实结局标记数 0 != 1" in i for i in kc.check_script(s, make_timeline(), 3))

    s = make_script()
    del s["endings"][0]["character_id"]
    assert any("结局「力挽狂澜」缺 character_id" in i for i in kc.check_script(s, make_timeline(), 3))

    s = make_script()
    s["endings"] = s["endings"][:3]  # 只剩 c0 组
    issues = kc.check_script(s, make_timeline(), 3)
    assert any("角色c1 结局数 0 不在 3-4" in i for i in issues)


def test_real_path_hits_real_ending():
    s = make_script()
    ok, why = kc.check_real_path(s["acts"], s["endings"])
    assert ok, why


def test_real_path_per_character_miss():
    """某角色的正史路径偏离其 real 结局 → 按角色报告"""
    s = make_script()
    for a in s["acts"]:
        if a["character_id"] == "c2":  # 只让 c2 偏离
            a["choices"][0]["deltas"] = {"fate": 20}
    ok, why = kc.check_real_path(s["acts"], s["endings"])
    assert not ok and "角色c2" in why


def test_real_path_miss_then_calibrate():
    s = make_script()
    for a in s["acts"]:  # 所有角色正史选项全给正 delta → fate=80 落入各角色 e1，偏离 real
        a["choices"][0]["deltas"] = {"fate": 10}
    ok, why = kc.check_real_path(s["acts"], s["endings"])
    assert not ok
    notes = kc.calibrate_to_real(s["acts"], s["endings"])
    ok, why = kc.check_real_path(s["acts"], s["endings"])
    assert ok, f"校准后应命中各角色 real: {why}; notes={notes}"
    # 校准结果写回 acts 的 deltas
    assert all("deltas" in a["choices"][0] for a in s["acts"])


def test_judge_fate_uses_chosen_deltas():
    s = make_script()
    acts = [a for a in s["acts"] if a["character_id"] == "c0"]  # 单角色剧情线结算
    endings = [e for e in s["endings"] if e["character_id"] == "c0"]
    for a in acts:
        a["choices"][0]["chosen"] = True   # fate 50-15=35 → real e02
        a["choices"][1]["chosen"] = False
    assert kc.judge_fate(acts, endings)["id"] == "e02"
    for a in acts:
        a["choices"][0]["chosen"] = False
        a["choices"][1]["chosen"] = True  # +10/幕 → fate 80 → e01
    assert kc.judge_fate(acts, endings)["id"] == "e01"


def test_act_id_derives_for_legacy_scripts():
    """存量剧本（无 id 字段）按 {character_id}-a{no} 推导；显式 id 优先。"""
    a = {"character_id": "c1", "no": 4}
    assert kc.act_id(a) == "c1-a4"
    a2 = {"id": "custom-node", "character_id": "c1", "no": 5}
    assert kc.act_id(a2) == "custom-node"


def test_ensure_act_ids_stamps_missing_only():
    s = make_script()
    acts = s["acts"]
    assert all("id" not in a for a in acts)
    kc.ensure_act_ids(acts)
    assert acts[0]["id"] == "c0-a1" and acts[3]["id"] == "c1-a4"
    # 显式 id 不被覆盖；幂等
    acts[0]["id"] = "keep-me"
    kc.ensure_act_ids(acts)
    assert acts[0]["id"] == "keep-me"


def _acts_of(s, cid):
    return [a for a in s["acts"] if a["character_id"] == cid]


def test_check_branches_legacy_linear_zero_noise():
    """存量剧本（全无 goto）退化为线性链：零 issue 零 warning。"""
    s = make_script()
    issues, warnings = kc.check_branches(s["acts"], s["endings"])
    assert issues == [] and warnings == []


def test_check_branches_dangling_targets_fail_closed():
    s = make_script()
    a = _acts_of(s, "c0")[0]
    a["choices"][0]["goto"] = "no-such-act"           # 悬空幕
    a["choices"][1]["goto"] = "ending:e999"           # 悬空结局
    issues, _ = kc.check_branches(s["acts"], s["endings"])
    assert any("goto 目标不存在" in i for i in issues)
    assert any("goto 悬空结局" in i for i in issues)


def test_check_branches_cycle_is_dead_end():
    s = make_script()
    a0 = _acts_of(s, "c0")[0]
    a0["choices"][0]["goto"] = kc.act_id(a0)          # 自环：永不终局
    issues, _ = kc.check_branches(s["acts"], s["endings"])
    assert any("死路" in i and "成环" in i for i in issues)


def test_check_branches_early_ending_ok():
    """退出型选项 goto 指定结局：合法（提前终局），无 issue。"""
    s = make_script()
    a0 = _acts_of(s, "c0")[0]
    a0["choices"][1]["goto"] = "ending:e03"           # c0 的兜底结局（always）
    issues, warnings = kc.check_branches(s["acts"], s["endings"])
    assert issues == [] and warnings == []


def test_check_branches_cross_line_and_orphan_warn_only():
    s = make_script()
    a0 = _acts_of(s, "c0")[0]
    a0["choices"][1]["goto"] = "c1-a4"                # 跨角色线跳转 → 警告
    extra = dict(_acts_of(s, "c2")[0])                # 复制一幕挂到 c3 线尾：前驱全终局 → 孤儿警告
    extra = {**extra, "no": 99, "id": "c3-a99", "character_id": "c3"}
    s["acts"] = s["acts"] + [extra]
    tail = _acts_of(s, "c3")[2]                       # c3 线原末幕：两个选择均显式终局，断开缺省链
    tail["choices"][0]["goto"] = "ending:e31"
    tail["choices"][1]["goto"] = "ending:e32"
    issues, warnings = kc.check_branches(s["acts"], s["endings"])
    assert issues == []
    assert any("跨角色线" in w for w in warnings)
    assert any("孤儿幕" in w and "c3-a99" in w for w in warnings)


def test_check_branches_duplicate_ids_fail_closed():
    s = make_script()
    acts = s["acts"]
    acts[0]["id"] = kc.act_id(acts[1])                # 显式 id 撞车
    issues, _ = kc.check_branches(acts, s["endings"])
    assert any("幕 id 重复" in i for i in issues)


def test_check_script_with_goto_happy_and_dead():
    s = make_script()
    a0 = _acts_of(s, "c0")[0]
    a0["choices"][1]["goto"] = "ending:e03"
    assert kc.check_script(s, make_timeline(), 3) == []
    s2 = make_script()
    _acts_of(s2, "c1")[0]["choices"][0]["goto"] = "ghost"
    assert any("goto 目标不存在" in i for i in kc.check_script(s2, make_timeline(), 3))


def test_real_path_follows_goto_edges():
    """正史路径沿 goto 走：史料选项 goto 指向 real 结局 → 通过；指向非 real → 拒绝。"""
    s = make_script()
    last = _acts_of(s, "c0")[2]
    last["choices"][0]["goto"] = "ending:e02"   # c0 的 real 结局（史实结局0）
    ok, why = kc.check_real_path(s["acts"], s["endings"])
    assert ok, why
    last["choices"][0]["goto"] = "ending:e01"   # 非 real（推演结局）
    ok, why = kc.check_real_path(s["acts"], s["endings"])
    assert not ok and "c0" in why


def test_real_path_default_successor_skips_via_goto():
    """史料选项 goto 跳到线内后续幕：校准只沿实际访问的幕走，跳过的幕 deltas 不参与。"""
    s = make_script()
    first = _acts_of(s, "c0")[0]
    first["choices"][0]["goto"] = kc.act_id(_acts_of(s, "c0")[2])  # 跳过中间幕
    ok, why = kc.check_real_path(s["acts"], s["endings"])
    # 50 + (-5)*2 = 40 → e02 real（未分支时也是 40，跳幕不改变两个幕的 deltas 和）
    assert ok, why
    kc.calibrate_to_real(s["acts"], s["endings"])
    visited_ids = {kc.act_id(a) for a in kc._hist_walk(s["acts"], "c0")[0]}
    assert kc.act_id(_acts_of(s, "c0")[1]) not in visited_ids, "被 goto 跳过的幕不参与正史路径"


def test_apply_gotos_whitelist():
    """S3 gotos 回填白名单：仅推演选项 + 目标结局存在且属于该幕角色；非法一律忽略。"""
    s = make_script()
    a0 = _acts_of(s, "c0")[0]
    a4 = _acts_of(s, "c1")[0]              # no=4
    kc.apply_gotos(s["acts"], {"1:0": "ending:e01",   # 史料选项 → 拒绝
                               "1:1": "ending:e11",   # 推演选项但目标属他角色 → 拒绝
                               "4:0": "ending:e13",   # 他角色线的史料选项 → 拒绝
                               "9:0": "ending:e01"},  # 不存在的幕 → 忽略
                   s["endings"])
    assert a0["choices"][0].get("goto") is None and a0["choices"][1].get("goto") is None
    assert a4["choices"][0].get("goto") is None
    # 合法：推演选项指向同角色结局（c0 线第一幕 no=1、c1 线第一幕 no=4）
    kc.apply_gotos(s["acts"], {"1:1": "ending:e03", "4:1": "ending:e13"}, s["endings"])
    assert a0["choices"][1]["goto"] == "ending:e03"
    assert a4["choices"][1]["goto"] == "ending:e13"


# ---------- normalize_choice_sources（回归：幕选项 source_idx 未归一致 404 fail closed） ----------

def test_normalize_choice_sources_coerces_and_filters():
    from app.pipeline import script_checks as kc

    acts = [{"no": 1, "choices": [
        {"plausible": False, "source_idx": ["2", 3.0, " 1 ", 9, True, "x", None]},   # → [2,3,1]
        {"plausible": True, "source_idx": "0"},                                       # 非列表 → []
        {"plausible": True, "source_idx": None},                                      # 缺 → []
        {"plausible": False, "source_idx": [0, 0, 2]},                                # 去重 → [0,2]
        {"plausible": False, "source_idx": [-1, 5]},                                  # 越界过滤 → [5]（n=6）
    ]}]
    kc.normalize_choice_sources(acts, 6)
    cs = acts[0]["choices"]
    assert cs[0]["source_idx"] == [2, 3, 1]
    assert cs[1]["source_idx"] == []
    assert cs[2]["source_idx"] == []
    assert cs[3]["source_idx"] == [0, 2]
    assert cs[4]["source_idx"] == [5]


def test_normalize_fixes_string_idx_in_full_script():
    """完整剧本里幕选项 source_idx 为字符串数字时，归一后 check_script 不再报 source_idx 问题"""
    s = make_script()
    for a in s["acts"]:
        for c in a.get("choices") or []:
            if c.get("plausible") is False and c.get("source_idx"):
                c["source_idx"] = [str(i) for i in c["source_idx"]]
    kc.normalize_choice_sources(s["acts"], 3)
    issues = [i for i in kc.check_script(s, make_timeline(), 3) if "source_idx" in i]
    assert issues == []


# ---------- backfill_choice_sources（回归：采纳洞察整本重生成漏给史料选项 source_idx 致守卫 fail） ----------

def test_backfill_choice_sources_from_character_card():
    from app.pipeline import script_checks as kc

    characters = [{"id": "c1", "source_idx": [0, 2]}, {"id": "c2", "source_idx": ["1", 9.0, 3]}]
    acts = [{"no": 1, "character_id": "c1", "choices": [
        {"label": "史料选项", "plausible": False, "source_idx": []},        # 空 → 回填 [0,2]
        {"label": "推演选项", "plausible": True, "source_idx": []},         # 推演不回填
        {"label": "已有依据", "plausible": False, "source_idx": [1]},       # 已有不动
    ]}, {"no": 2, "character_id": "c2", "choices": [
        {"label": "史料选项", "plausible": False, "source_idx": [7]},       # 先归一过滤越界后再回填 → ["1",3]→回填语义：7 越界清空后回填
    ]}, {"no": 3, "character_id": "c9", "choices": [                        # 未知角色 → 不回填
        {"label": "史料选项", "plausible": False, "source_idx": []},
    ]}]
    kc.normalize_choice_sources(acts, 3)
    n = kc.backfill_choice_sources(acts, characters, 3)
    assert n == 2
    cs1, cs2, cs3 = (a["choices"] for a in acts)
    assert cs1[0]["source_idx"] == [0, 2]
    assert cs1[1]["source_idx"] == []
    assert cs1[2]["source_idx"] == [1]
    assert cs2[0]["source_idx"] == [1]       # 角色卡 ["1",9.0,3] 归一越界过滤 → [1]
    assert cs3[0]["source_idx"] == []


def test_backfill_skips_when_character_card_has_no_valid_idx():
    from app.pipeline import script_checks as kc

    characters = [{"id": "c1", "source_idx": [9]}]   # 全部越界 → 角色卡无效
    acts = [{"no": 1, "character_id": "c1", "choices": [
        {"label": "史料选项", "plausible": False, "source_idx": []},
    ]}]
    kc.normalize_choice_sources(acts, 3)
    n = kc.backfill_choice_sources(acts, characters, 3)
    assert n == 0
    assert acts[0]["choices"][0]["source_idx"] == []  # 留给守卫报角色卡/选项问题
