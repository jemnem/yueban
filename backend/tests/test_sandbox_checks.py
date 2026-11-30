"""沙盘守卫单测：溯源剔除 / 结局规则解析 / 兜底覆盖 / 正史路径回归"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.pipeline import sandbox_checks as sc  # noqa: E402

SOURCES = [{"id": 0}, {"id": 1}, {"id": 2}]  # 长度即校验依据


def test_audit_nodes_drops_unsourced():
    nodes = [
        {"stage": 1, "owner": "a", "ownerName": "甲", "title": "关口一", "lead": "l",
         "opts": [{"label": "甲一", "hist": True, "source_idx": [0]},
                  {"label": "甲二", "source_idx": [9]},   # 越界 → 剔除
                  {"label": "甲三", "source_idx": []}]},  # 空 → 剔除
        {"stage": 2, "owner": "b", "ownerName": "乙", "title": "关口二", "lead": "l",
         "opts": [{"label": "乙一", "hist": False, "source_idx": [1]},
                  {"label": "乙二", "hist": True, "source_idx": [2]}]},
        {"stage": 3, "owner": "a", "ownerName": "甲", "title": "关口三", "lead": "l",
         "opts": [{"label": "丙一", "source_idx": [7]}]},  # 全无据 → 整关剔除
        {"stage": 4, "owner": "b", "ownerName": "乙", "title": "关口四", "lead": "l",
         "opts": [{"label": "丁一", "hist": True, "source_idx": [0]},
                  {"label": "丁二", "source_idx": [1]},
                  {"label": "丁三", "hist": True, "source_idx": [2]}]},  # 双 hist → 归一
    ]
    kept, reasons = sc.audit_nodes(nodes, SOURCES)
    assert [n["id"] for n in kept] == ["N1", "N2", "N4"], f"整关无据应剔除: {[n['id'] for n in kept]}"
    assert len(reasons) >= 3
    assert kept[0]["id"] == "N1" and len(kept[0]["opts"]) == 1
    assert [o["hist"] for o in kept[1]["opts"]] == [False, True], "hist 归一"
    assert kept[1]["opts"][0]["seal"] == "乙", "印章缺失回退 label 首字"


def test_audit_nodes_too_few_fails_closed_input():
    kept, _ = sc.audit_nodes([{"stage": 1, "opts": [{"label": "x", "source_idx": [0]}]}], SOURCES)
    assert len(kept) == 1
    # 调用方按 len(nodes)<3 判定不足 → 这里只验证守卫不抛错


def test_parse_rule_and_endings():
    vals = {"cao": 43, "sun": 50, "alliance": 62}
    assert sc.parse_rule("cao>=40&&cao<=62&&sun>=45", vals)
    assert not sc.parse_rule("cao>62", vals)
    assert sc.parse_rule("always", vals)
    try:
        sc.parse_rule("cao > __import__('os').system('x')", vals)
        assert False, "非白名单字符应被拒"
    except ValueError:
        pass
    try:
        sc.parse_rule("unknown_id>1", vals)
        assert False, "未知指标应被拒"
    except ValueError:
        pass


def test_judge_ending_order_and_fallback():
    endings = [
        {"id": "e1", "rule": "cao>=76"},
        {"id": "real", "rule": "cao>=40&&cao<=62", "real": True},
        {"id": "fallback", "rule": "always"},
    ]
    assert sc.judge_ending({"cao": 80}, endings)["id"] == "e1"
    assert sc.judge_ending({"cao": 43}, endings)["id"] == "real"
    assert sc.judge_ending({"cao": 5}, endings)["id"] == "fallback"


def test_hist_path_hit_real():
    bars = [{"id": "cao", "v": 75}, {"id": "sun", "v": 40}, {"id": "time", "v": 0}]
    nodes = [
        {"id": "N1", "opts": [{"hist": True, "deltas": {"cao": -3, "time": 15}},
                              {"hist": False, "deltas": {"cao": 8}}]},
        {"id": "N2", "opts": [{"hist": False, "deltas": {"cao": 30}},
                              {"hist": True, "deltas": {"cao": -25, "sun": 10, "time": 10}}]},
    ]
    endings = [
        {"id": "win", "rule": "cao>=76"},
        {"id": "real", "rule": "cao>=40&&cao<=62&&sun>=45", "real": True},
        {"id": "fb", "rule": "always"},
    ]
    ok, why = sc.check_hist_path(nodes, bars, endings)
    assert ok, why
    vals = sc.walk_hist_path(nodes, bars)
    assert vals["cao"] == 47 and vals["sun"] == 50
    # 偏离：改 N2 正史 deltas 让 cao 落入 win 区
    nodes[1]["opts"][1]["deltas"]["cao"] = 20
    ok, why = sc.check_hist_path(nodes, bars, endings)
    assert not ok and "偏离" in why or "而非" in why


def test_check_endings_structure():
    bar_ids = ["cao", "sun"]
    good = [{"id": "a", "rule": "cao>=76"}, {"id": "b", "rule": "sun<20", "real": True},
            {"id": "c", "rule": "cao>10&&sun>10"}, {"id": "d", "rule": "always"}]
    assert sc.check_endings(good, bar_ids) == []
    bad = [{"id": "a", "rule": "cao>??76"}, {"id": "b", "rule": "always"},
           {"id": "c", "rule": "always"}, {"id": "d", "rule": "always"}]
    issues = sc.check_endings(bad, bar_ids)
    assert any("非法" in i for i in issues) and any("!= 1" in i for i in issues)


def test_calibrate_to_real_fixes_miss():
    bars = [{"id": "cao", "v": 75}, {"id": "sun", "v": 40}]
    nodes = [
        {"id": "N1", "opts": [{"hist": True, "deltas": {"cao": -3, "sun": 10}},
                              {"hist": False, "deltas": {"cao": 8}}]},
        {"id": "N2", "opts": [{"hist": False, "deltas": {"cao": 30}},
                              {"hist": True, "deltas": {"cao": -4, "sun": 10}}]},
    ]
    endings = [
        {"id": "win", "rule": "cao>=76"},
        {"id": "real", "rule": "cao>=40&&cao<=62&&sun>=45", "real": True},
        {"id": "fb", "rule": "always"},
    ]
    ok, _ = sc.check_hist_path(nodes, bars, endings)
    assert not ok, "构造应先偏离（75-3-4=68 不在 40..62）"
    notes = sc.calibrate_to_real(nodes, bars, endings)
    ok, why = sc.check_hist_path(nodes, bars, endings)
    assert ok, f"校准后应命中: {why}"
    assert any("cao" in n for n in notes)
    # 非正史选项的 deltas 不应被改动
    assert nodes[1]["opts"][0]["deltas"]["cao"] == 30


def test_calibrate_or_rule_bails():
    nodes = [{"id": "N1", "opts": [{"hist": True, "deltas": {"cao": 0}}]}]
    bars = [{"id": "cao", "v": 75}]
    endings = [{"id": "real", "rule": "cao>=90||cao<=10", "real": True}, {"id": "fb", "rule": "always"}]
    notes = sc.calibrate_to_real(nodes, bars, endings)
    assert any("||" in n for n in notes)


if __name__ == "__main__":
    test_audit_nodes_drops_unsourced()
    test_parse_rule_and_endings()
    test_judge_ending_order_and_fallback()
    test_hist_path_hit_real()
    test_check_endings_structure()
    test_calibrate_to_real_fixes_miss()
    test_calibrate_or_rule_bails()
    print("sandbox_checks: 7/7 通过")
