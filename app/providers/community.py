"""Chinese communities and Q&A: Juejin, CSDN, Bilibili, Stack Overflow."""
from __future__ import annotations

import html
import math

from app.providers.base import Hit, Provider, clean, http_get, http_post, strip_html


def _num(value, default=0.0) -> float:
    """CSDN 数值字段可能是字符串，统一转成数字。"""
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).strip())
    except Exception:
        return default


class JuejinProvider(Provider):
    id = "juejin"
    label = "掘金"
    category = "community"
    supports = ("keyword",)
    weight = 1.1

    def search(self, query: str, limit: int = 8) -> list:
        body = {
            "key_word": query,
            "id_type": 0,
            "cursor": "0",
            "limit": max(1, min(limit, 20)),
            "search_type": 0,
            "sort_type": 0,
            "aid": 2608,
            "spider": 0,
        }
        resp = http_post("https://api.juejin.cn/search_api/v1/search", json_body=body, timeout=14, retries=0)
        payload = resp.json()
        hits = []
        for item in payload.get("data") or []:
            model = item.get("result_model") or {}
            info = model.get("article_info") or {}
            if not info:
                continue
            aid = info.get("article_id") or ""
            if not aid:
                continue
            title = strip_html(info.get("title") or "")
            if not title:
                continue
            hits.append(
                Hit(
                    source="juejin",
                    type="tutorial",
                    title=title,
                    url="https://juejin.cn/post/" + str(aid),
                    snippet=strip_html(info.get("brief_content") or "")[:260],
                    author=(info.get("author_user_info") or {}).get("user_name", ""),
                    date=clean(str(info.get("ctime") or "")),
                    heat=math.log10((info.get("view_count") or 0) + 1),
                    meta={
                        "views": info.get("view_count") or 0,
                        "likes": info.get("digg_count") or 0,
                        "collects": info.get("collect_count") or 0,
                        "comments": info.get("comment_count") or 0,
                    },
                )
            )
            if len(hits) >= limit:
                break
        return hits


class CsdnProvider(Provider):
    id = "csdn"
    label = "CSDN"
    category = "community"
    supports = ("keyword",)
    weight = 1.05

    def search(self, query: str, limit: int = 8) -> list:
        resp = http_get(
            "https://so.csdn.net/api/v3/search",
            params={
                "q": query, "t": "all", "p": 1, "s": 0, "tm": 0, "lv": -1,
                "ft": 0, "ct": -1, "platform": "pc",
            },
            timeout=15,
            retries=1,
        )
        payload = resp.json()
        items = payload.get("result_vos") or []
        hits = []
        seen = set()
        for node in items:
            if not isinstance(node, dict):
                continue
            title = strip_html(node.get("title") or node.get("title_read") or "")
            url = node.get("url_location") or node.get("url") or node.get("url_mobile") or ""
            if not title or not url:
                continue
            if not url.startswith("http"):
                url = "https://" + str(url).lstrip("/")
            if url in seen:
                continue
            seen.add(url)
            desc = node.get("description") or node.get("digest") or ""
            hits.append(
                Hit(
                    source="csdn",
                    type="tutorial",
                    title=title,
                    url=url,
                    snippet=strip_html(desc)[:260],
                    author=node.get("author") or node.get("author_label") or "",
                    date=clean(str(node.get("create_time") or ""))[:10],
                    heat=math.log10(_num(node.get("view")) + 1),
                    meta={
                        "views": int(_num(node.get("view"))),
                        "likes": int(_num(node.get("digg"))),
                        "type": node.get("type") or "",
                        "tags": [t.get("name") for t in (node.get("tags") or []) if isinstance(t, dict)][:6],
                    },
                )
            )
            if len(hits) >= limit:
                break
        return hits


class BilibiliProvider(Provider):
    id = "bilibili"
    label = "B站视频"
    category = "video"
    supports = ("keyword",)
    weight = 0.95

    def search(self, query: str, limit: int = 8) -> list:
        resp = http_get(
            "https://api.bilibili.com/x/web-interface/wbi/search/type",
            params={"search_type": "video", "keyword": query, "page": 1, "page_size": max(1, min(limit, 20))},
            headers={"Referer": "https://www.bilibili.com/"},
            timeout=14,
            retries=0,
        )
        payload = resp.json()
        if payload.get("code") != 0:
            return []
        results = ((payload.get("data") or {}).get("result")) or []
        hits = []
        for it in results[:limit]:
            bvid = it.get("bvid") or ""
            if not bvid:
                continue
            hits.append(
                Hit(
                    source="bilibili",
                    type="video",
                    title=strip_html(it.get("title") or ""),
                    url="https://www.bilibili.com/video/" + bvid,
                    snippet=clean(it.get("description") or "")[:240],
                    author=it.get("author") or "",
                    date=clean(str(it.get("pubdate") or ""))[:10],
                    heat=math.log10((it.get("play") or 0) + 1),
                    meta={
                        "play": it.get("play") or 0,
                        "danmaku": it.get("video_review") or 0,
                        "like": it.get("like") or 0,
                        "duration": it.get("duration") or 0,
                        "tags": [t.get("tag_name") for t in (it.get("tags") or []) if isinstance(t, dict)][:6],
                    },
                )
            )
        return hits


class StackOverflowProvider(Provider):
    id = "stackoverflow"
    label = "Stack Overflow"
    category = "qa"
    supports = ("keyword",)
    weight = 1.0

    def search(self, query: str, limit: int = 8) -> list:
        resp = http_get(
            "https://api.stackexchange.com/2.3/search/advanced",
            params={
                "site": "stackoverflow",
                "q": query,
                "pagesize": max(1, min(limit, 20)),
                "order": "desc",
                "sort": "relevance",
                "filter": "default",
            },
            timeout=14,
        )
        payload = resp.json()
        hits = []
        for it in payload.get("items", [])[:limit]:
            hits.append(
                Hit(
                    source="stackoverflow",
                    type="discussion",
                    title=html.unescape(it.get("title") or ""),
                    url=it.get("link") or "",
                    snippet=strip_html(it.get("body") or "")[:260],
                    author=(it.get("owner") or {}).get("display_name", ""),
                    date=clean(str(it.get("creation_date") or ""))[:10],
                    heat=math.log10((it.get("score") or 0) + 2) + 0.5 * bool(it.get("is_answered")),
                    meta={
                        "score": it.get("score") or 0,
                        "answers": it.get("answer_count") or 0,
                        "views": it.get("view_count") or 0,
                        "accepted": bool(it.get("is_answered")),
                        "tags": it.get("tags") or [],
                    },
                )
            )
        return hits


class HackerNewsProvider(Provider):
    """Hacker News（Algolia API）：开发者讨论与英文技术社区。"""

    id = "hackernews"
    label = "Hacker News"
    category = "qa"
    supports = ("keyword",)
    weight = 0.9

    def search(self, query: str, limit: int = 8) -> list:
        resp = http_get(
            "https://hn.algolia.com/api/v1/search",
            params={"query": query, "hitsPerPage": max(1, min(limit, 20))},
            timeout=14,
            retries=0,
        )
        payload = resp.json()
        hits = []
        for it in (payload.get("hits") or [])[:limit]:
            title = it.get("title") or it.get("story_title") or ""
            if not title:
                continue
            hn_url = "https://news.ycombinator.com/item?id=" + str(it.get("objectID"))
            url = it.get("url") or hn_url
            points = it.get("points") or 0
            comments = it.get("num_comments") or 0
            snippet = ""
            for key in ("story_text", "comment_text"):
                if it.get(key):
                    snippet = clean(it[key])[:240]
                    break
            hits.append(
                Hit(
                    source="hackernews",
                    type="discussion",
                    title=title,
                    url=url,
                    snippet=snippet,
                    author=it.get("author") or "",
                    date=clean(str(it.get("created_at") or ""))[:10],
                    heat=math.log10(points + 2) + 0.3 * math.log10(comments + 2),
                    meta={"points": points, "comments": comments, "hn_url": hn_url},
                )
            )
        return hits
