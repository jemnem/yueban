"""引用反查（design D3）：直答引用的链接/标题经检索 API 反查核对。
命中 → 带全套元数据候选（origin=zhida_verified）；未命中 → 不产生候选（宁可少不可假）。
批量 ≤2 次检索（不逐条反查），匹配走 URL 归一化 + 标题兜底。
"""
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from ..tools import zhihu_client

_MAX_SEARCHES = 2


def normalize_url(url: str) -> str:
    """URL 归一化：域名小写、剥 utm_* 参数、剥尾斜杠与锚点；
    zhuanlan 按 /p/<id> 全等、answer 按 question/<qid>/answer/<aid> 全等归一。"""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return url.strip()
    if not parts.netloc:
        return url.strip()
    host = parts.netloc.lower().removeprefix("www.")
    q = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not k.lower().startswith("utm")]
    path = parts.path.rstrip("/") or "/"
    norm = urlunsplit((parts.scheme.lower() or "https", host, path, urlencode(q), ""))
    if host == "zhuanlan.zhihu.com":
        m = _ZH_P.search(path)
        return f"zhuanlan.zhihu.com/p/{m.group(1)}" if m else norm
    m = _QA_RE.search(path)
    if m:
        return f"zhihu.com/question/{m.group(1)}/answer/{m.group(2)}"
    return norm


_ZH_P = re.compile(r"/p/(\d+)")
_QA_RE = re.compile(r"/question/(\d+)(?:/[^/]+)*/answer/(\d+)")


def _keywords(ref: dict) -> str:
    title = (ref.get("title") or "").replace(" - 知乎", "").strip()
    return title[:20]


def verify_references(refs: list[dict], topic: str, search=None,
                      pool_items: list[dict] | None = None) -> tuple[list[dict], list[dict]]:
    """反查：≤2 次检索（主检索 topic + 未命中引用标题关键词补检一次），
    引用与检索结果按归一化 URL 匹配（标题完全相等兜底）。
    pool_items 可复用采集主检索的结果，避免同一 topic 重复检索。
    返回 (verified, unverified)：verified 为带元数据候选（origin=zhida_verified，按 URL 去重），
    unverified 只进研读报告展示，不进候选池。检索失败降级为全部未验证。"""
    search = search or zhihu_client.search
    pool: dict[str, dict] = {}
    try:
        items = pool_items if pool_items is not None else search(topic, count=30)
        for it in items:
            pool.setdefault(normalize_url(it["url"]), it)
    except Exception:  # noqa: BLE001  反查失败不造假：全部按未验证处理
        return [], list(refs)
    verified, unverified = [], []
    for ref in refs:
        hit = pool.get(normalize_url(ref["url"])) or next(
            (it for it in pool.values() if ref.get("title") and it["title"] == ref["title"]), None)
        if hit:
            entry = {**hit, "origin": "zhida_verified"}
            if not any(v["url"] == entry["url"] for v in verified):
                verified.append(entry)
        else:
            unverified.append(ref)
    if unverified and len(pool) < 100:  # 第二次检索：用未命中引用的标题关键词补召回（≤2 次封顶）
        try:
            kw = " ".join(_keywords(r) for r in unverified[:3])
            for it in search(f"{topic} {kw}", count=30):
                pool.setdefault(normalize_url(it["url"]), it)
            for ref in list(unverified):
                hit = pool.get(normalize_url(ref["url"]))
                if hit:
                    unverified.remove(ref)
                    entry = {**hit, "origin": "zhida_verified"}
                    if not any(v["url"] == entry["url"] for v in verified):
                        verified.append(entry)
        except Exception:  # noqa: BLE001
            pass
    return verified, unverified
