"""需求清单契约单测（tasks 1.1-1.2）"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.pipeline.needs import NEEDS, get, missing_query_for

EXPECTED_IDS = {"dims_basic", "causation", "decision_points", "factions", "stances",
                "minor_figures", "timeline_nodes", "concrete_details", "controversy"}
PRODUCTS = {"guide", "sandbox", "inquiry", "script"}


def test_nine_items_with_expected_ids():
    assert {n.id for n in NEEDS} == EXPECTED_IDS
    assert len(NEEDS) == 9


def test_fields_complete_and_ids_unique():
    ids = [n.id for n in NEEDS]
    assert len(ids) == len(set(ids))
    for n in NEEDS:
        assert n.desc.strip() and n.criteria.strip() and n.missing_query.strip()
        assert "{topic}" in n.missing_query, f"{n.id} 缺少定向检索 topic 占位符"


def test_products_enum_legal():
    for n in NEEDS:
        assert n.products and set(n.products) <= PRODUCTS, f"{n.id} 隶属产物非法"


def test_get_and_missing_query_format():
    assert get("minor_figures").products == ("script",)
    q = missing_query_for(get("minor_figures"), "辛亥革命")
    assert q == "辛亥革命 关键人物 选择 结局"
