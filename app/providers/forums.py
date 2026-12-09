"""论坛站点：恩山无线 / 吾爱破解 / 宽带技术网 / ZNDS。

这几个都是 Discuz 论坛，检索走三层，逐层降级：
  1. 论坛自己的 search.php —— 需要登录态（恩山、吾爱破解对未登录请求直接 403）。
     用户在设置里配了 Cookie 之后走这条路，结果最准；
  2. 搜狗的站内定向检索（site: 语法）—— 返回直链，不用登录；
  3. 360 的站内定向检索 —— 兜底，它的链接是跳转链，要再解析一次。

"读页面"那一步由 app.reader 负责，会自动带上用户配置的站点 Cookie。
"""
from __future__ import annotations

import re
import time
from urllib.parse import quote, urlparse

from app.providers.base import Hit, Provider, clean, http_get

# 用户可能写成中文别名，这里统一到 id
ALIASES = {
    "恩山无线": "right",
    "恩山": "right",
    "吾爱破解": "pojie",
    "吾爱": "pojie",
    "52pojie": "pojie",
    "宽带技术网": "chinadsl",
    "chinadsl": "chinadsl",
    "znds": "znds",
    "znds智能电视": "znds",
}

BASE = {
    "right": "https://www.right.com.cn",
    "pojie": "https://www.52pojie.cn",
    "chinadsl": "https://www.chinadsl.net",
    "znds": "https://www.znds.com",
}


def _soup(html: str):
    from bs4 import BeautifulSoup  # type: ignore

    from app.config import HTML_PARSER

    return BeautifulSoup(html, HTML_PARSER)


class ForumSiteProvider(Provider):
    """按站点限定的论坛检索。"""

    id = "forum"
    label = "论坛"
    category = "community"
    site = ""
    base = ""
    supports = ("keyword", "query")
    weight = 1.05
    max_queries = 3

    # ---------- 论坛原生搜索（需要 Cookie） ----------
    def _discuz(self, query: str, limit: int) -> list:
        try:
            from app.reader import site_cookies
        except Exception:
            return []
        if not self.base:
            return []
        cookies = site_cookies(self.base)
        if not cookies:
            return []
        url = self.base + "/search.php?mod=forum&srchtxt=" + quote(query)
        try:
            resp = http_get(url, timeout=18, retries=0, cookies=cookies,
                            headers={"Referer": self.base + "/"})
        except Exception:
            return []
        try:
            soup = _soup(resp.text or "")
        except Exception:
            return []
        out = []
        seen = set()
        for a in soup.select("a.s.xst, h3 a, a[href*='thread-']"):
            href = (a.get("href") or "").strip()
            title = clean(a.get_text())
            if not title or not href:
                continue
            if href.startswith("/"):
                href = self.base + href
            if not href.startswith("http") or self.site not in urlparse(href).netloc:
                continue
            if href in seen:
                continue
            seen.add(href)
            out.append(
                Hit(
                    source=self.id,
                    type="community",
                    title=title,
                    url=href,
                    heat=1.2,
                    meta={"site": self.site, "display_url": self.site, "via": "forum-search"},
                )
            )
            if len(out) >= limit:
                break
        return out

    # ---------- 搜狗（直链） ----------
    def _sogou(self, q: str, limit: int) -> list:
        for attempt in range(2):
            try:
                resp = http_get(
                    "https://www.sogou.com/web",
                    params={"query": q},
                    timeout=16,
                    headers={"Referer": "https://www.sogou.com/"},
                )
            except Exception:
                resp = None
            if resp is not None:
                text = resp.text or ""
                # 搜狗的验证码页很短，歇一下再试
                if len(text) >= 20000:
                    return self._parse_sogou(text, limit)
            if attempt == 0:
                time.sleep(1.2)
        return []

    def _parse_sogou(self, text: str, limit: int) -> list:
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
            if not title or not href.startswith("http"):
                continue
            if self.site not in urlparse(href).netloc or href in seen:
                continue
            seen.add(href)
            sn = box.select_one("div.str-text-info, div.space-txt, p.str-info")
            out.append(
                Hit(
                    source=self.id,
                    type="community",
                    title=title,
                    url=href,
                    snippet=clean(sn.get_text(), 260) if sn else "",
                    heat=1.0,
                    meta={"site": self.site, "display_url": self.site, "via": "sogou"},
                )
            )
            if len(out) >= limit:
                break
        return out

    # ---------- 360（跳转链，需要解析） ----------
    def _so360(self, q: str, limit: int) -> list:
        try:
            resp = http_get(
                "https://www.so.com/s",
                params={"q": q},
                timeout=16,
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
                real = self._resolve360(href)
                if not real or self.site not in urlparse(real).netloc:
                    continue
                href = real
            elif self.site not in urlparse(href).netloc:
                continue
            if href in seen:
                continue
            seen.add(href)
            out.append(
                Hit(
                    source=self.id,
                    type="community",
                    title=title,
                    url=href,
                    heat=1.0,
                    meta={"site": self.site, "display_url": self.site, "via": "so360"},
                )
            )
            if len(out) >= limit:
                break
        return out

    def _resolve360(self, link: str) -> str:
        """把 360 的跳转链还原成真实地址。"""
        try:
            resp = http_get(link, timeout=12, retries=0)
        except Exception:
            return ""
        body = resp.text or ""
        m = re.search(r'URL=["\']?(https?://[^"\'>\s]+)', body, re.I)
        if m:
            return m.group(1)
        m = re.search(r'https?://[^\s"\'<>]*' + re.escape(self.site) + r'[^\s"\'<>]*', body)
        if m:
            return m.group(0)
        return ""

    # ---------- 入口 ----------
    def search(self, query: str, limit: int = 8) -> list:
        q = ("site:%s %s" % (self.site, query)).strip()
        if not q:
            return []
        hits = self._discuz(query, limit)
        if hits:
            return hits
        hits = self._sogou(q, limit)
        if hits:
            return hits
        return self._so360(q, limit)


class RightProvider(ForumSiteProvider):
    id = "right"
    label = "恩山无线"
    site = "right.com.cn"
    base = BASE["right"]


class PojieProvider(ForumSiteProvider):
    id = "pojie"
    label = "吾爱破解"
    site = "52pojie.cn"
    base = BASE["pojie"]


class ChinadslProvider(ForumSiteProvider):
    id = "chinadsl"
    label = "宽带技术网"
    site = "chinadsl.net"
    base = BASE["chinadsl"]


class ZndsProvider(ForumSiteProvider):
    id = "znds"
    label = "ZNDS 智能电视"
    site = "znds.com"
    base = BASE["znds"]
