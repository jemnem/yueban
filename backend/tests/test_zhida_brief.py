"""直答研读单测（tasks 2.1-2.3）：解析器样例全覆盖 + fast/thinking 参数透传"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

from app.config import settings  # noqa: E402
from app.pipeline.needs import NEEDS  # noqa: E402
from app.tools import zhihu_client  # noqa: E402

NORMAL = """【dims_basic】辛亥革命爆发于1911年10月，武昌起义由新军工程营发动。
【causation】起因是铁路国有化引发的保路运动，结果是清帝1912年退位。
【decision_points】清廷面临立宪与镇压的两难选择。
【参考文章】
- 辛亥革命始末 - 知乎：https://zhuanlan.zhihu.com/p/12345?utm_source=wechat&utm_medium=x
- 如何评价武昌起义？ - 知乎：https://www.zhihu.com/question/11111/answer/22222
- [保路运动始末](https://zhuanlan.zhihu.com/p/67890)
乱写的杂讯行，没有链接"""

MISSING_SECTION = """【dims_basic】只有一节内容。
【参考文章】
- 某文章 - 知乎：https://zhuanlan.zhihu.com/p/99999"""

NO_REFS = "【dims_basic】1911年武昌起义爆发。【causation】保路运动是导火索。毫无引用。"

LINKS_IN_BODY = "【dims_basic】参见 https://zhuanlan.zhihu.com/p/42 中的分析，另见 https://www.zhihu.com/question/7/answer/8 的讨论。"

BASE = "https://zhuanlan.zhihu.com/p/12345"


def _parse(text):
    return zhihu_client.parse_brief(text, NEEDS)


def test_parse_normal_sections_and_refs():
    r = _parse(NORMAL)
    assert r["sections"]["dims_basic"].startswith("辛亥革命爆发于1911年10月")
    assert r["sections"]["causation"].startswith("起因是")
    assert "decision_points" in r["sections"]
    assert len(r["refs"]) == 3
    assert r["refs"][0]["url"] == BASE + "?utm_source=wechat&utm_medium=x"  # 解析层原样保留，归一化在 verify_refs
    assert r["refs"][0]["title"] == "辛亥革命始末 - 知乎"
    assert r["refs"][2]["title"] == "保路运动始末"  # markdown 链接形式
    assert r["raw"] == NORMAL


def test_parse_missing_sections_tolerated():
    r = _parse(MISSING_SECTION)
    assert set(r["sections"]) == {"dims_basic"}
    assert len(r["refs"]) == 1


def test_parse_no_refs_returns_empty():
    r = _parse(NO_REFS)
    assert r["refs"] == []


def test_parse_links_mixed_in_body_fallback():
    r = _parse(LINKS_IN_BODY)
    assert {ref["url"] for ref in r["refs"]} == {"https://zhuanlan.zhihu.com/p/42",
                                                 "https://www.zhihu.com/question/7/answer/8"}


def test_parse_empty_text():
    r = _parse("")
    assert r["sections"] == {} and r["refs"] == []


def test_zhida_brief_model_passthrough(monkeypatch):
    from app.config import settings as _settings
    monkeypatch.setattr(_settings, "zhihu_access_secret", "test-secret")  # 不依赖真实 .env 密钥
    captured = {}

    class FakeResp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": NORMAL}}]}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["url"] = url
        captured["body"] = json
        return FakeResp()

    monkeypatch.setattr(httpx, "post", fake_post)
    for model in ("zhida-fast-1p5", "zhida-thinking-1p5"):
        r = zhihu_client.zhida_brief("辛亥革命", NEEDS, model=model)
        assert captured["url"].endswith("/v1/chat/completions")
        assert captured["body"]["model"] == model
        assert captured["body"]["messages"][0]["role"] == "user"
        assert r["sections"]["dims_basic"].startswith("辛亥革命爆发于")
        assert len(r["refs"]) == 3
    # prompt 含清单逐项要求
    content = captured["body"]["messages"][0]["content"]
    assert settings.zhihu_access_secret  # 复用既有认证配置
    for n in NEEDS:
        assert f"【{n.id}】" in content
