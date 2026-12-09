"""Fetch and extract readable text from a web page."""
from __future__ import annotations

from app.providers.base import clean, http_get


def fetch_page(url: str, timeout: float = 20.0) -> dict:
    from app.store import cache_page, get_cached_page

    cached = get_cached_page(url)
    if cached and cached.get("age", 1e9) < 3600:
        return {
            "url": url,
            "title": cached.get("title") or "",
            "text": cached.get("text") or "",
            "cached": True,
        }
    resp = http_get(url, timeout=timeout, retries=1)
    raw = resp.text
    title = ""
    text = ""
    try:
        from bs4 import BeautifulSoup  # type: ignore

        from app.config import HTML_PARSER

        soup = BeautifulSoup(raw, HTML_PARSER)
        if soup.title:
            title = clean(soup.title.get_text(), 200)
        for tag in soup(["script", "style", "noscript", "svg", "iframe", "form", "nav", "footer"]):
            tag.decompose()
        main = soup.find("article") or soup.find("main") or soup.body or soup
        text = clean(main.get_text(" "), 24000)
    except Exception:
        text = clean(raw, 12000)
    cache_page(url, title, text)
    blocked = ""
    low = (text or "").lower()
    if len(text or "") < 200 or any(k in low for k in ("just a moment", "please wait", "captcha", "enable javascript", "安全验证", "访问验证")):
        blocked = "该页面需要 JavaScript 渲染或存在反爬拦截，未能提取正文（可稍后重试或换用其它结果）"
    return {"url": url, "title": title, "text": text, "cached": False, "blocked": blocked}
