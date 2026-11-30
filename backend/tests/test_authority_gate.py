"""Stage 10 防幻觉闸门：is_low_authority_ext 单测（低权威 zhihu_ext 事实一律丢弃）"""
from app.pipeline.checks import is_low_authority_ext


def _src(level: int) -> dict:
    return {"authority_level": level}


def test_zhihu_ext_low_authority_dropped():
    fact = {"track": "zhihu_ext", "source_idx": [0]}
    assert is_low_authority_ext(fact, [_src(2)]) is True


def test_zhihu_ext_high_authority_kept():
    fact = {"track": "zhihu_ext", "source_idx": [0]}
    assert is_low_authority_ext(fact, [_src(4)]) is False


def test_zhihu_ext_index_out_of_range_dropped():
    fact = {"track": "zhihu_ext", "source_idx": [3]}
    assert is_low_authority_ext(fact, [_src(4), _src(4), _src(4)]) is True


def test_textbook_track_not_gated():
    # 闸门只管 zhihu_ext，textbook 低权威引用不在本函数职责内
    fact = {"track": "textbook", "source_idx": [0]}
    assert is_low_authority_ext(fact, [_src(2)]) is False


def test_empty_source_idx_not_gated():
    # 空引用由 runner 的无引用分支处理，不在本函数职责内
    fact = {"track": "zhihu_ext", "source_idx": []}
    assert is_low_authority_ext(fact, [_src(2)]) is False
