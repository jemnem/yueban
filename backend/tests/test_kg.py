"""KG 回验与关系图投影的纯函数单测（python3 -m pytest tests/test_kg.py 或直接运行）"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.pipeline.checks import audit_kg, project_relation_map

SOURCES = [{"authority_level": 4}, {"authority_level": 3}, {"authority_level": 1}]

KG = {
    "entities": [
        {"name": "康有为", "type": "person"},
        {"name": "梁启超", "type": "person"},
        {"name": "公车上书", "type": "event"},
    ],
    "triples": [
        {"s": "康有为", "p": "领导", "o": "公车上书", "source_idx": [0, 1]},
        {"s": "康有为", "p": "培养", "o": "梁启超", "source_idx": [0]},
        {"s": "梁启超", "p": "参与", "o": "公车上书", "source_idx": [1]},
    ],
}


def test_audit_drops_no_source_and_out_of_range():
    triples = [
        {"s": "a", "p": "x", "o": "b", "source_idx": []},
        {"s": "a", "p": "y", "o": "b", "source_idx": [99]},
        {"s": "a", "p": "w", "o": "b", "source_idx": ["0"]},
        {"s": "a", "p": "z", "o": "b", "source_idx": [0]},
    ]
    valid, degraded = audit_kg(triples, SOURCES)
    assert [t["p"] for t in valid] == ["z"]
    assert degraded  # 1 < 5


def test_audit_drops_all_low_authority():
    valid, _ = audit_kg([{"s": "a", "p": "q", "o": "b", "source_idx": [2]}], SOURCES)
    assert valid == []


def test_audit_keeps_valid_and_not_degraded():
    valid, degraded = audit_kg(KG["triples"] + [{"s": "康有为", "p": "发起", "o": "强学会", "source_idx": [0]},
                                               {"s": "梁启超", "p": "主笔", "o": "时务报", "source_idx": [1]},
                                               {"s": "公车上书", "p": "发生在", "o": "北京", "source_idx": [0]}], SOURCES)
    assert len(valid) == 6 and not degraded


def test_projection_center_highest_degree():
    fig = project_relation_map(KG, SOURCES)
    assert fig["center"]["name"] == "康有为"  # 度数 2 > 梁启超 1
    assert {n["name"] for n in fig["nodes"]} == {"公车上书", "梁启超"}
    assert all(n["dashed"] is False for n in fig["nodes"])


def test_projection_no_outside_person():
    # 照抄事故回归：图中人物只能来自 KG 实体
    fig = project_relation_map(KG, SOURCES)
    names = {fig["center"]["name"]} | {n["name"] for n in fig["nodes"]}
    assert "孙中山" not in names


def test_projection_none_when_center_degree_lt_2():
    kg = {"entities": [{"name": "康有为", "type": "person"}, {"name": "梁启超", "type": "person"}],
          "triples": [{"s": "康有为", "p": "培养", "o": "梁启超", "source_idx": [0]}]}
    assert project_relation_map(kg, SOURCES) is None


def test_projection_none_when_no_person():
    kg = {"entities": [{"name": "公车上书", "type": "event"}],
          "triples": [{"s": "公车上书", "p": "发生在", "o": "北京", "source_idx": [0]}]}
    assert project_relation_map(kg, SOURCES) is None


def test_projection_tie_breaks_by_authority():
    # 康/梁各 2 度并列：康的中心三元组权威更高（4）→ 康当选
    kg = {"entities": [{"name": "康有为", "type": "person"}, {"name": "梁启超", "type": "person"},
                       {"name": "强学会", "type": "institution"}, {"name": "时务报", "type": "institution"}],
          "triples": [
              {"s": "梁启超", "p": "主笔", "o": "时务报", "source_idx": [1]},
              {"s": "梁启超", "p": "参与", "o": "强学会", "source_idx": [1]},
              {"s": "康有为", "p": "创办", "o": "强学会", "source_idx": [0]},
              {"s": "康有为", "p": "领导", "o": "时务报", "source_idx": [0]}]}
    fig = project_relation_map(kg, SOURCES)
    assert fig["center"]["name"] == "康有为"


def test_audit_drops_malformed_triples():
    valid, _ = audit_kg([
        {"s": "a", "p": "x", "source_idx": [0]},            # 缺 o
        {"s": "a", "p": "", "o": "b", "source_idx": [0]},   # 空 p
        {"s": "a", "o": "b", "source_idx": [0]},            # 缺 p
        {"s": "a", "p": "z", "o": "b", "source_idx": [0]},
    ], SOURCES)
    assert [t["p"] for t in valid] == ["z"]


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"PASS {name}")
