"""知乎开放平台检索（spec: zhihu-ingestion）
zhihu_search：GET {base}/api/v1/content/zhihu_search（仅站内）
global_search：GET {base}/api/v1/content/global_search（站内+全网，站内素材不足时兜底）
两者共用 Bearer + X-Request-Timestamp、同一返回结构；AuthorityLevel 1-4（缺失/非法按 1）；
额度计数超限拒绝。
直答研读（zhida_brief）：按需求清单研读课题并输出【】分节综述 + 参考文章列表；
直答端点不支持 response_format JSON 模式，故输出为纯文本，由 parse_brief（纯函数）解析。
"""
import hashlib
import re
from datetime import datetime, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from ..config_store import get_config
from ..db import SessionLocal
from ..models import QuotaCounter


class QuotaExceeded(Exception):
    pass


_QUOTA_KEY = "zhihu_search"


def quota_left() -> int:
    """剩余额度（只读，供状态展示/测试断言；扣减判断走 _consume_checked 的原子口径）"""
    from ..config import settings
    if settings.db_driver == "cloudbase":
        from ..storage_cb import client as cb_client
        rows = cb_client.select("quota_counters", filters={"key": f"eq.{_QUOTA_KEY}"},
                                columns="count", limit=1)
        used = rows[0]["count"] if rows else 0
        return max(0, get_config("zhihu_quota") - (used or 0))
    with SessionLocal() as s:
        used = s.get(QuotaCounter, _QUOTA_KEY)
        return max(0, get_config("zhihu_quota") - (used.count if used else 0))


def _increment(n: int = 1) -> int:
    """原子自增+回读（cloudbase: quota_increment RPC；SQLA: upsert，多 worker 安全）"""
    from ..config import settings
    if settings.db_driver == "cloudbase":
        from ..storage_cb.quota import quota_increment
        return quota_increment(_QUOTA_KEY, n)
    with SessionLocal() as s:
        s.execute(
            pg_insert(QuotaCounter)
            .values(key=_QUOTA_KEY, count=n)
            .on_conflict_do_update(index_elements=["key"], set_={"count": QuotaCounter.count + n})
        )
        count = s.scalar(select(QuotaCounter.count).where(QuotaCounter.key == _QUOTA_KEY))
        s.commit()
    return int(count or 0)


def _consume(n: int = 1) -> None:
    """无检查扣减（测试铺垫/内部复用）"""
    _increment(n)


def _consume_checked(n: int = 1) -> None:
    """原子「先扣后查」配额扣减（与 play._check_analyze_quota 同口径，多 worker 一致）。

    单语句自增+回读：并发请求各拿到唯一序号，超额者在发起外部调用前即被拒——
    消除旧版「先查后扣」在并发下同时通过检查的超扣窗口。
    代价是调用失败也会计入已扣额度（偏保守方向，安全侧取舍）。
    """
    if _increment(n) > get_config("zhihu_quota"):
        raise QuotaExceeded("知乎 API 额度已用尽，请等待重置或调整 ZHIHU_QUOTA")


def _norm_level(v) -> int:
    try:
        n = int(v)
        return n if 1 <= n <= 4 else 1
    except (TypeError, ValueError):
        return 1


def zhida_answer(query: str, model: str = "zhida-fast-1p5") -> str:
    """知乎直答：基于社区内容生成综合回答（Chat Completions 格式）。
    默认快速模型（秒级）；深度思考 zhida-thinking-1p5 需 1-2 分钟，按需传 model。失败抛异常。"""
    resp = httpx.post(
        f"{get_config('zhihu_api_base_url').rstrip('/')}/v1/chat/completions",
        json={"model": model, "messages": [{"role": "user", "content": query}], "stream": False},
        headers={
            "Authorization": f"Bearer {get_config('zhihu_access_secret')}",
            "X-Request-Timestamp": str(int(datetime.now(timezone.utc).timestamp())),
        },
        timeout=180,
    )
    resp.raise_for_status()
    return ((resp.json().get("choices") or [{}])[0].get("message") or {}).get("content") or ""


# ---------- 直答研读（design D2：1 次调用、两段输出，文本解析）----------

_URL_RE = re.compile(r"https?://[^\s)】」』\"'<>]+")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^\s)]+)\)")
_SECTION_RE = re.compile(r"【([^】]{1,60})】")


def _needs_block(needs) -> str:
    """needs 为 pipeline.needs.Need 列表；duck-typing 避免循环依赖"""
    return "\n".join(f"【{n.id}】{n.desc}。作答要点：{n.criteria}" for n in needs)


def zhida_brief(topic: str, needs, model: str = "zhida-fast-1p5") -> dict:
    """直答研读：按需求清单逐项输出综述（【】分节）+ 参考文章列表，model 透传
    （fast 秒级 / thinking 1-2 分钟）。失败抛异常，由调用方降级纯检索路径。"""
    from ..prompts import loader

    prompt = loader.load("zhida_brief").format(topic=topic, needs_block=_needs_block(needs))
    text = zhida_answer(prompt, model)
    return parse_brief(text, needs)


def parse_brief(text: str, needs) -> dict:
    """纯函数：解析直答纯文本 → {"sections": {need_id: 综述}, "refs": [{"title","url"}], "raw": text}。
    容错：缺节不补、无引用返回空列表、链接混在正文时兜底从全文行提取。"""
    sections: dict[str, str] = {}
    refs_section: list[str] = []
    matches = list(_SECTION_RE.finditer(text))
    if matches:
        spans = []
        for i, m in enumerate(matches):
            end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            spans.append((m.group(1).strip(), text[m.end():end].strip()))
        for header, body in spans:
            need = next((n for n in needs if n.id in header), None)
            if need:
                sections[need.id] = body
            elif "参考" in header:
                refs_section = body.splitlines()
    refs = _extract_refs(refs_section)
    if not refs:  # 兜底：模型未按要求单独列参考节 → 从全文行提取（混在正文/杂讯容忍）
        refs = _extract_refs(text.splitlines())
    return {"sections": sections, "refs": refs, "raw": text}


def _extract_refs(lines: list[str]) -> list[dict]:
    out, seen = [], set()

    def add(title: str, url: str) -> None:
        url = url.rstrip("。，；,;.！")
        title = re.sub(r"^【[^】]*】", "", title or "").strip()
        title = re.sub(r"^[-*•\d.、\s]+", "", title).strip("：: \t——-")
        if url in seen:
            return
        seen.add(url)
        out.append({"title": title[:100], "url": url})

    for line in lines:
        md = list(_MD_LINK_RE.finditer(line))
        if md:
            for m in md:
                add(m.group(1), m.group(2))
            continue
        urls = list(_URL_RE.finditer(line))
        for i, u in enumerate(urls):  # 一行混多个链接：取相邻两链接之间的文字做标题
            seg = line[urls[i - 1].end() if i else 0:u.start()]
            if i == len(urls) - 1:
                seg += line[u.end():]
            add(seg, u.group(0))
    return out


_EM_RE = re.compile(r"</?em>")


def _norm_item(it: dict) -> dict:
    """统一两种搜索的返回结构：ContentText 可能带 <em> 高亮标签，入库前剥掉。"""
    return {
        "external_id": str(it.get("ContentID", "")),
        "title": _EM_RE.sub("", str(it.get("Title") or "")),
        "author": it.get("AuthorName", ""),
        "url": it.get("Url", ""),
        "excerpt": _EM_RE.sub("", str(it.get("ContentText") or "")),  # 官方无全文端点，摘要即最长可得
        "voteup": int(it.get("VoteUpCount") or 0),
        "authority_level": _norm_level(it.get("AuthorityLevel")),
    }


def _search_api(path: str, query: str, count: int) -> list[dict]:
    _consume_checked()  # 原子先扣后查：超额请求在调用外部 API 前即被拒
    resp = httpx.get(
        f"{get_config('zhihu_api_base_url').rstrip('/')}{path}",
        params={"Query": query, "Count": count},
        headers={
            "Authorization": f"Bearer {get_config('zhihu_access_secret')}",
            "X-Request-Timestamp": str(int(datetime.now(timezone.utc).timestamp())),
        },
        timeout=30,
    )
    resp.raise_for_status()
    items = (resp.json().get("Data") or {}).get("Items") or []
    return [_norm_item(it) for it in items]


def search(query: str, count: int = 20) -> list[dict]:
    """知乎站内搜索（zhihu_search，仅站内），返回规范化素材列表（不落库）"""
    return _search_api("/api/v1/content/zhihu_search", query, count)


def global_search(query: str, count: int = 20) -> list[dict]:
    """知乎全网搜索（global_search，站内+全网权威信源），素材不足时的兜底补检。"""
    return _search_api("/api/v1/content/global_search", query, count)


def save_sources(lesson_id: str, items: list[dict]) -> list[dict]:
    """落库（POC 不去重，每次检索结果均为独立行），返回新增记录（含 id 供溯源引用）。

    驱动无关：cloudbase 走 REST；SQLA 原样。统一返回 list[dict]。"""
    from ..config import settings
    from ..pipeline.store import insert_source_row

    saved: list[dict] = []
    for it in items:
        payload = {
            "lesson_id": lesson_id,
            "content_hash": hashlib.sha256(f"{it['url']}|{it['title']}".encode()).hexdigest(),
            "fetched_at": datetime.now(timezone.utc),
            **{k: it[k] for k in ("external_id", "url", "author", "title", "excerpt",
                                  "voteup", "authority_level")},
        }
        if settings.db_driver == "cloudbase":
            payload["fetched_at"] = payload["fetched_at"].isoformat()
        saved.append(insert_source_row(payload))
    return saved


def fetch_full_text(url: str) -> str | None:
    """服务端抓取知乎原页并提取正文纯文本（浏览器跨域限制不适用于服务端）。
    知乎页面正文内嵌于 <script id="js-initialData"> 的 JSON（含 HTML 富文本），
    提取全部 content 字段后剥标签。失败返回 None（调用方回退 500 字摘录 + 原文链接）。
    仅供学习场景按需抓取并缓存，勿高频调用。
    实测（2026-11-23）：无登录态请求 question/answer/zhuanlan 页均被反爬 403，
    本函数对知乎站内链接实际不可用；知乎开放平台也无全文端点，API 摘要（ContentText）
    即最长可得。如需真实全文只能带用户 Cookie（脆弱且合规存疑），当前未启用。"""
    import json as _json
    import re as _re

    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
        "Referer": "https://www.zhihu.com/",
    }
    try:
        resp = httpx.get(url, headers=headers, timeout=12, follow_redirects=True)
        html = resp.text
    except Exception:  # noqa: BLE001
        return None
    m = _re.search(r'<script id="js-initialData"[^>]*>(.*?)</script>', html, _re.S)
    if not m:
        return None
    try:
        data = _json.loads(m.group(1))
    except Exception:  # noqa: BLE001
        return None
    parts: list[str] = []

    def walk(node):  # 深度收集所有 content 字段（富文本 HTML）
        if isinstance(node, dict):
            for k, v in node.items():
                if k == "content" and isinstance(v, str) and len(v) > 40:
                    parts.append(v)
                else:
                    walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(data)
    if not parts:
        return None
    text = "\n\n".join(parts)
    text = _re.sub(r"<[^>]+>", "", text)          # 剥 HTML 标签
    text = _re.sub(r"\n{3,}", "\n\n", text)
    return text.strip() or None
