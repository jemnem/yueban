"""双轨 schema 校验（P3）：cloudbase/migrations 与 SQLAlchemy 模型结构一致性。

真实校验逻辑在 scripts/check_schema_parity.py（可独立 CLI 运行）；
本测试把它钉进 pytest，防止「模型加列、CloudBase 建表漏列」的漂移合入。
"""
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from scripts.check_schema_parity import compare, parse_sql_migrations, parse_sqla_models


def test_dual_track_schema_parity():
    sqla = parse_sqla_models()
    cb = parse_sql_migrations()
    assert len(sqla) == len(cb) == 18, f"表数量不一致: SQLA={len(sqla)} CB={len(cb)}"
    errors, _ = compare(sqla, cb)
    assert not errors, f"双轨漂移 {len(errors)} 处（先跑 scripts/check_schema_parity.py 看明细）:\n" + "\n".join(errors)


def test_compare_catches_drift():
    """自检：compare 必须能抓出缺表/缺列/类型/可空性漂移（防校验逻辑自身失效）。"""
    sqla = parse_sqla_models()
    cb = parse_sql_migrations()
    # 缺表
    errors, _ = compare(sqla, {k: v for k, v in cb.items() if k != "lessons"})
    assert any("表缺失" in e for e in errors)
    # 缺列
    broken = {**cb, "lessons": {**cb["lessons"], "columns": {
        k: v for k, v in cb["lessons"]["columns"].items() if k != "facts_rev"}}}
    errors, _ = compare(sqla, broken)
    assert any("[lessons] 列缺失" in e for e in errors)
    # 类型漂移
    broken2 = {**cb, "lessons": {**cb["lessons"], "columns": {
        **cb["lessons"]["columns"],
        "topic": {**cb["lessons"]["columns"]["topic"], "type": "integer"}}}}
    errors, _ = compare(sqla, broken2)
    assert any("[lessons.topic] 类型不一致" in e for e in errors)
    # 可空性漂移
    broken3 = {**cb, "lessons": {**cb["lessons"], "columns": {
        **cb["lessons"]["columns"],
        "topic": {**cb["lessons"]["columns"]["topic"], "nullable": True}}}}
    errors, _ = compare(sqla, broken3)
    assert any("[lessons.topic] 可空性不一致" in e for e in errors)
