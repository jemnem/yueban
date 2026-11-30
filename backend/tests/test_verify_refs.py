"""引用反查单测（tasks 3.1-3.3）：归一化等价类 / 命中未命中分流 / 检索次数上限 / 未验证不进候选"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.pipeline.verify_refs import normalize_url, verify_references  # noqa: E402

ZH_P = "https://zhuanlan.zhihu.com/p/12345?utm_source=wechat&utm_campaign=x"
ANSWER = "https://www.zhihu.com/question/111/answer/222?utm_medium=x"


def test_norm_utm_case_slash_equivalence():
    a = normalize_url("HTTPS://WWW.Zhuanlan.Zhihu.com/p/12345/?utm_source=abc&utm_medium=2")
    b = normalize_url(ZH_P)
    assert a == b == "zhuanlan.zhihu.com/p/12345"
    c = normalize_url("https://zhihu.com/question/111/answer/222/")
    assert c == normalize_url(ANSWER) == "zhihu.com/question/111/answer/222"


def test_norm_keeps_non_utm_params_and_other_hosts():
    assert normalize_url("https://example.com/a/?sort=hot") == "https://example.com/a?sort=hot"
    assert normalize_url("https://example.com/a/?utm=x") == "https://example.com/a"
    assert normalize_url("https://zhuanlan.zhihu.com/p/1?sort=hot") == "zhuanlan.zhihu.com/p/1"  # zhuanlan 按 id 全等，参数不参与


def test_norm_answer_with_prefix_path():
    # 真 question id + 夹带中间段（实测直答链接出现的形态）仍归一到 question/answer 全等
    assert normalize_url("https://www.zhihu.com/tardis/zm/question/111/answer/222") == \
        normalize_url(ANSWER) == "zhihu.com/question/111/answer/222"


def _fake_search(items_by_call):
    calls = []

    def search(query, count=20):
        calls.append(query)
        return items_by_call[min(len(calls) - 1, len(items_by_call) - 1)]

    return search, calls


def test_hit_verified_with_metadata_miss_unverified():
    search, _ = _fake_search([[
        {"external_id": "1", "title": "辛亥革命始末", "author": "张三", "url": ZH_P,
         "excerpt": "e", "voteup": 88, "authority_level": 4},
        {"external_id": "2", "title": "无关文章", "author": "李四", "url": "https://zhuanlan.zhihu.com/p/999",
         "excerpt": "", "voteup": 1, "authority_level": 1},
    ]])
    refs = [{"title": "辛亥革命始末 - 知乎", "url": "https://zhuanlan.zhihu.com/p/12345?utm_source=x"},
            {"title": "查无此文的引用", "url": "https://zhuanlan.zhihu.com/p/404"}]
    verified, unverified = verify_references(refs, "辛亥革命", search=search)
    assert len(verified) == 1
    assert verified[0]["origin"] == "zhida_verified"
    assert verified[0]["title"] == "辛亥革命始末" and verified[0]["voteup"] == 88
    assert verified[0]["authority_level"] == 4
    assert unverified == [{"title": "查无此文的引用", "url": "https://zhuanlan.zhihu.com/p/404"}]


def test_search_call_cap():
    search, calls = _fake_search([[{"external_id": "x", "title": "t", "author": "", "url": "https://zhuanlan.zhihu.com/p/1",
                                    "excerpt": "", "voteup": 0, "authority_level": 1}]])
    refs = [{"title": f"引用{i}", "url": f"https://zhuanlan.zhihu.com/p/{100+i}"} for i in range(6)]
    verified, unverified = verify_references(refs, "课题", search=search)
    assert len(calls) <= 2
    assert verified == [] and len(unverified) == 6  # 未命中不产生候选


def test_search_failure_degrades_all_unverified():
    def boom(query, count=20):
        raise RuntimeError("quota")
    verified, unverified = verify_references([{"title": "a", "url": "https://zhuanlan.zhihu.com/p/7"}], "t", search=boom)
    assert verified == [] and len(unverified) == 1


def test_title_fallback_match():
    # URL 对不上但标题精确相等 → 命中（直答改写链接形态的兜底）
    search, _ = _fake_search([[
        {"external_id": "9", "title": "保路运动始末", "author": "", "url": "https://zhuanlan.zhihu.com/p/777",
         "excerpt": "", "voteup": 2, "authority_level": 3},
    ]])
    verified, unverified = verify_references(
        [{"title": "保路运动始末", "url": "https://zhuanlan.zhihu.com/p/555"}], "保路运动", search=search)
    assert len(verified) == 1 and verified[0]["origin"] == "zhida_verified" and unverified == []
