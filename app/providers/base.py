"""Provider base classes and shared HTTP helpers."""
from __future__ import annotations

import time
from dataclasses import dataclass, field

try:
    import requests  # type: ignore
    REQUESTS_OK = True
except Exception:  # pragma: no cover
    REQUESTS_OK = False

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/122.0.0.0 Safari/537.36"
)
HEADERS = {
    "User-Agent": UA,
    "Accept-Language": "zh-CN,zh;q=0.9,en-US;q=0.8,en;q=0.7",
}


@dataclass
class Hit:
    source: str
    type: str = "other"
    title: str = ""
    url: str = ""
    snippet: str = ""
    author: str = ""
    date: str = ""
    heat: float = 0.0
    meta: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "type": self.type,
            "title": self.title,
            "url": self.url,
            "snippet": self.snippet,
            "author": self.author,
            "date": self.date,
            "heat": round(float(self.heat), 4),
            "meta": self.meta,
        }


class Provider:
    id = "base"
    label = "Base"
    category = "web"
    supports = ("keyword",)
    weight = 1.0
    max_queries = 6

    def search(self, query: str, limit: int = 8) -> list:
        raise NotImplementedError


def http_get(url: str, params=None, headers=None, timeout: float = 15, retries: int = 1, **kw) -> object:
    if not REQUESTS_OK:
        raise RuntimeError("requests 未安装，请 pip install requests")
    h = dict(HEADERS)
    h.update(headers or {})
    last = None
    for attempt in range(retries + 1):
        try:
            resp = requests.get(url, params=params, headers=h, timeout=timeout, **kw)
            resp.raise_for_status()
            return resp
        except Exception as exc:
            last = exc
            if attempt < retries:
                time.sleep(0.4)
    raise last  # type: ignore[misc]


def http_post(url: str, json_body=None, data=None, headers=None, timeout: float = 15, retries: int = 1) -> object:
    if not REQUESTS_OK:
        raise RuntimeError("requests 未安装，请 pip install requests")
    h = dict(HEADERS)
    h.update(headers or {})
    last = None
    for attempt in range(retries + 1):
        try:
            resp = requests.post(url, json=json_body, data=data, headers=h, timeout=timeout)
            resp.raise_for_status()
            return resp
        except Exception as exc:
            last = exc
            if attempt < retries:
                time.sleep(0.4)
    raise last  # type: ignore[misc]


def clean(text: str, limit: int = 300) -> str:
    if not text:
        return ""
    t = " ".join(str(text).split())
    t = t.replace("\u200b", "").strip()
    return t[:limit]


def strip_html(text: str) -> str:
    if not text:
        return ""
    try:
        from bs4 import BeautifulSoup  # type: ignore

        return clean(BeautifulSoup(text, "lxml").get_text(" "))
    except Exception:
        import re

        return clean(re.sub(r"<[^>]+>", " ", text))