"""General web search: Bing（PC 与移动端均稳定，中英文覆盖好）。"""
from __future__ import annotations

import base64
from urllib.parse import urlparse, parse_qs, unquote

from app.providers.base import Hit, Provider, clean, http_get


def _soup(html: str):
    from bs4 import BeautifulSoup  # type: ignore

    from app.config import HTML_PARSER

    return BeautifulSoup(html, HTML_PARSER)


def _unbing(url: str) -> str:
    """Resolve Bing redirect links back to the real target."""
    if not url or "bing.com/ck/a" not in url:
        return url
    try:
        q = parse_qs(urlparse(url).query)
        raw = (q.get("u") or [""])[0]
        if raw.startswith("a1"):
            pad = raw[2:] + "=" * (-len(raw[2:]) % 4)
            return base64.urlsafe_b64decode(pad).decode("utf-8", "ignore")
        return unquote(raw)
    except Exception:
        return url


def bing_search(query: str, limit: int = 10, source: str = "bing",
              hit_type: str = "web") -> list:
    """跑一次 Bing 检索并解析成 Hit 列表（供其它 provider 复用）。"""
    resp = http_get(
        "https://www.bing.com/search",
        params={"q": query, "count": 20, "setlang": "zh-CN"},
        timeout=14,
    )
    soup = _soup(resp.text)
    hits = []
    for li in soup.select("li.b_algo"):
        a = li.select_one("h2 a")
        if not a:
            continue
        title = clean(a.get_text())
        url = _unbing(a.get("href") or "")
        if not title or not url.startswith("http"):
            continue
        sn = li.select_one(".b_caption p") or li.select_one("p.b_lineclamp_2") or li.select_one("p")
        snippet = clean(sn.get_text()) if sn else ""
        cite = li.select_one("cite")
        hits.append(
            Hit(
                source=source,
                type=hit_type,
                title=title,
                url=url,
                snippet=snippet[:280],
                date=clean(cite.get_text()) if cite else "",
                heat=1.0,
                meta={"display_url": clean(cite.get_text()) if cite else ""},
            )
        )
        if len(hits) >= limit:
            break
    return hits


class BingProvider(Provider):
    id = "bing"
    label = "Bing 网页"
    category = "web"
    supports = ("keyword", "query")
    weight = 1.15

    def search(self, query: str, limit: int = 10) -> list:
        return bing_search(query, limit=limit)
