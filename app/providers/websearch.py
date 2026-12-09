"""通用网页搜索：Bing（PC 与移动端均稳定）+ 搜狗 / 360（中文覆盖好）。"""
from __future__ import annotations

import base64
import re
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
        retries=0,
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


# ---------- 搜狗（中文覆盖好，但会对共享 IP 限流） ----------

def sogou_search(query: str, limit: int = 10, source: str = "cnweb") -> list:
    """跑一次搜狗检索。限流时会返回很短的验证页，这里直接当作"没结果"。"""
    try:
        resp = http_get(
            "https://www.sogou.com/web",
            params={"query": query},
            timeout=14,
            retries=0,
            headers={"Referer": "https://www.sogou.com/"},
        )
    except Exception:
        return []
    text = resp.text or ""
    if len(text) < 20000:
        return []                      # 验证页 / 限流页
    try:
        soup = _soup(text)
    except Exception:
        return []
    out = []
    seen = set()
    for box in soup.select("div.vrwrap, div.rb")[: limit * 3]:
        h3 = box.select_one("h3")
        if not h3:
            continue
        a = h3.find("a")
        if not a:
            continue
        href = (a.get("href") or "").strip()
        title = clean(a.get_text())
        if not title or not href.startswith("http") or href in seen:
            continue
        seen.add(href)
        sn = box.select_one("div.str-text-info, div.space-txt, p.str-info")
        out.append(
            Hit(
                source=source,
                type="web",
                title=title,
                url=href,
                snippet=clean(sn.get_text(), 280) if sn else "",
                heat=1.0,
                meta={"display_url": urlparse(href).netloc, "via": "sogou"},
            )
        )
        if len(out) >= limit:
            break
    return out


# ---------- 360（兜底，链接是跳转链要再解析一次） ----------

def resolve_360(link: str) -> str:
    """把 360 的跳转链还原成真实地址。"""
    try:
        resp = http_get(link, timeout=12, retries=0)
    except Exception:
        return ""
    body = resp.text or ""
    m = re.search(r'URL=["\']?(https?://[^"\'>\s]+)', body, re.I)
    if m:
        return m.group(1)
    m = re.search(r'https?://[^\s"\'<>]+', body)
    if m and "so.com" not in m.group(0):
        return m.group(0)
    return ""


def so360_search(query: str, limit: int = 10, source: str = "cnweb") -> list:
    try:
        resp = http_get(
            "https://www.so.com/s",
            params={"q": query},
            timeout=12,
            retries=0,
            headers={"Referer": "https://www.so.com/"},
        )
    except Exception:
        return []
    text = resp.text or ""
    if len(text) < 20000:
        return []
    try:
        soup = _soup(text)
    except Exception:
        return []
    out = []
    seen = set()
    for h3 in soup.select("h3")[: limit * 3]:
        a = h3.find("a")
        if not a:
            continue
        title = clean(a.get_text())
        href = (a.get("href") or "").strip()
        if not title or not href or href.startswith("javascript"):
            continue
        if href.startswith("/"):
            href = "https://www.so.com" + href
        if "so.com/link" in href:
            real = resolve_360(href)
            if not real:
                continue
            href = real
        if href in seen:
            continue
        seen.add(href)
        out.append(
            Hit(
                source=source,
                type="web",
                title=title,
                url=href,
                heat=1.0,
                meta={"display_url": urlparse(href).netloc, "via": "so360"},
            )
        )
        if len(out) >= limit:
            break
    return out


class BingProvider(Provider):
    id = "bing"
    label = "Bing 网页"
    category = "web"
    supports = ("keyword", "query")
    weight = 1.15

    def search(self, query: str, limit: int = 10) -> list:
        return bing_search(query, limit=limit)
