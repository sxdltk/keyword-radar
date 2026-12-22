"""抓取网页正文：编码自适应 + 反爬识别 + 站点 Cookie + 失败原因可读。

之前两个老毛病：
  * 乱码 —— requests 的 resp.text 按响应头猜编码，国内论坛大量用 GBK/GB2312，猜错就满屏乱码
  * 反爬 —— 403/503、"安全验证"、Cloudflare 拦截都只抛一个看不懂的异常

这里改成：先按 HTTP 头 → meta charset → utf-8/gb18030/big5 依次试，挑中文最多的那种解码；
再识别常见反爬特征，给出人能看懂的原因；并支持按站点配置 Cookie（用你自己的账号登录）。
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

from app.providers.base import clean, http_get

CJK_RE = re.compile(r"[\u4e00-\u9fff]")

# 反爬/人机校验的典型特征
BLOCK_MARKERS = (
    "just a moment", "checking your browser", "please wait", "captcha",
    "enable javascript", "cloudflare", "access denied", "forbidden",
    "安全验证", "访问验证", "人机验证", "滑动验证", "请开启javascript",
    "登录后查看", "需要登录", "请先登录", "验证码", "禁止访问", "过于频繁",
)


def _detect_charset(resp) -> str:
    """按 HTTP 头 → HTML meta → 空 的顺序判断编码。"""
    ct = str(resp.headers.get("Content-Type") or "").lower()
    m = re.search(r"charset=[\"']?([\w-]+)", ct)
    if m:
        return m.group(1).lower()
    raw = (resp.content or b"")[:4096]
    m = re.search(rb"charset=[\"']?([\w-]+)", raw, re.I)
    if m:
        return m.group(1).decode("ascii", "ignore").lower()
    return ""


def decode_html(resp) -> str:
    """把响应体按最可能的编码解出来（中文站点常是 GBK，解错就是乱码）。"""
    data = resp.content or b""
    enc = _detect_charset(resp)
    cands = []
    if enc:
        cands.append(enc)
    cands += ["utf-8", "gb18030", "big5"]
    best = ""
    best_score = -1
    for e in cands:
        try:
            text = data.decode(e, errors="strict")
        except Exception:
            continue
        score = len(CJK_RE.findall(text)) * 2 - text.count("\ufffd")
        if score > best_score:
            best, best_score = text, score
    if not best:
        best = data.decode("utf-8", errors="replace")
    return best


def _parse_cookie(raw: str) -> dict:
    jar = {}
    for part in str(raw or "").split(";"):
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        k = k.strip()
        if k:
            jar[k] = v.strip()
    return jar


def site_cookies(url: str) -> dict:
    """按域名取用户配置的 Cookie（登录后的恩山/吾爱破解等站点需要）。"""
    try:
        from app.config import get_settings

        conf = get_settings().get("site_cookies") or {}
    except Exception:
        return {}
    if not isinstance(conf, dict):
        return {}
    host = urlparse(url or "").netloc.lower()
    out = {}
    for domain, raw in conf.items():
        if not raw:
            continue
        d = str(domain).lower().lstrip(".")
        if host == d or host.endswith("." + d):
            out.update(_parse_cookie(raw))
    return out


def fetch_page(url: str, timeout: float = 20.0) -> dict:
    from app.store import add_history, cache_page, get_cached_page

    cached = get_cached_page(url)
    if cached and cached.get("age", 1e9) < 3600:
        return {
            "url": url,
            "title": cached.get("title") or "",
            "text": cached.get("text") or "",
            "cached": True,
            "blocked": "",
            "error": "",
        }
    cookies = site_cookies(url)
    try:
        resp = http_get(url, timeout=timeout, retries=1, cookies=cookies or None)
    except Exception as exc:
        from app import errors as errors_mod

        raw = ("抓取失败：%s: %s" % (type(exc).__name__, exc)).strip()[:220]
        # 历史里给人看的是中文提示，原始异常写服务端日志
        msg = errors_mod.friendly(raw, "这个页面没抓到，稍后再试一次")
        add_history("read_fail", url, url=url, detail=msg)
        print("[reader] %s" % raw)
        return {"url": url, "title": "", "text": "", "cached": False, "blocked": "", "error": msg}

    raw = decode_html(resp)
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

    low = (text or "").lower()
    blocked = ""
    if any(k in low for k in BLOCK_MARKERS):
        blocked = "这个站点有反爬拦截（需要登录 / 人机校验 / JS 渲染），正文没抓下来"
    elif len(text or "") < 120:
        blocked = "页面正文太短，可能是跳转页或需要 JS 渲染"
    if blocked:
        add_history("read_fail", title or url, url=url, detail=blocked)
    else:
        add_history("read", title or url, url=url, detail=("%d 字" % len(text or "")))
    return {"url": url, "title": title, "text": text, "cached": False,
            "blocked": blocked, "error": ""}
