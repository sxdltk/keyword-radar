"""影视 / 资源检索：搜狗 → 360 → Bing 三级降级，命中后标出"能看/能下"的资源型链接。

用户要的是"这个电影的下载资源"，所以：
  * 检索式围绕片名 + 在线观看 / 下载 / 网盘 / 磁力；
  * 命中的链接按网盘、磁力、在线观看站点分类打标，报告里单列"资源链接"。
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

from app.providers.base import Hit, Provider
from app.providers.websearch import bing_search, so360_search, sogou_search

# 网盘 / 磁力：这些链接基本就是"资源本体"
PAN_HOSTS = (
    "pan.baidu.com", "yun.baidu.com", "aliyundrive.com", "alipans.com", "pan.quark.cn",
    "quark.cn", "115.com", "115cdn.com", "lanzou.com", "lanzoui.com", "lanzouv.com",
    "cowtransfer.com", "123pan.com", "ksyun.com", "weiyun.com", "jianguoyun.com",
)
MAGNET_RE = re.compile(r"(magnet:\?\w+:|\.torrent($|\?)|ed2k://)", re.I)
RESOURCE_TITLE_RE = re.compile(
    r"下载|网盘|磁力|资源|在线观看|免费观看|免费看|全集|完整版|蓝光|高清在线|"
    r"在线观看地址|观看地址|种子",
    re.I,
)
WATCH_SITE_RE = re.compile(
    r"(?:^|\.)(?:iqiyi|youku|v.qq|mgtv|youku\.com|bilibili|douyu|so\.com|pan\.)",
    re.I,
)


def looks_like_resource(url: str, title: str = "", snippet: str = "") -> bool:
    """这个链接是不是"能看 / 能下"的资源？"""
    low = (url or "").lower()
    host = (urlparse(low).netloc or "")
    if any(h in host for h in PAN_HOSTS):
        return True
    if MAGNET_RE.search(low):
        return True
    blob = "%s %s" % (title or "", snippet or "")
    if RESOURCE_TITLE_RE.search(blob):
        return True
    return False


class MediaProvider(Provider):
    """影视 / 资源搜索：搜狗 → 360 → Bing，哪个先给结果就用哪个。"""

    id = "media"
    label = "影视资源"
    category = "web"
    supports = ("query",)
    weight = 1.2
    max_queries = 6

    def search(self, query: str, limit: int = 8) -> list:
        q = (query or "").strip()
        if not q:
            return []
        hits = []
        for engine in (sogou_search, so360_search, bing_search):
            try:
                hits = engine(q, limit=limit, source=self.id) if engine is not bing_search else engine(
                    q, limit=limit, source=self.id, hit_type="web"
                )
            except Exception:
                hits = []
            if hits:
                break
        for h in hits:
            try:
                meta = h.meta or {}
                if looks_like_resource(h.url, h.title, h.snippet):
                    meta["resource"] = True
                h.meta = meta
            except Exception:
                pass
        return hits


class CnWebProvider(Provider):
    """中文网页搜索（搜狗 → 360 → Bing 降级）：找页面，不限定站点。"""

    id = "cnweb"
    label = "中文网页"
    category = "web"
    supports = ("keyword", "query")
    weight = 1.1
    max_queries = 4

    def search(self, query: str, limit: int = 8) -> list:
        q = (query or "").strip()
        if not q:
            return []
        for engine in (sogou_search, so360_search):
            try:
                hits = engine(q, limit=limit, source=self.id)
            except Exception:
                hits = []
            if hits:
                return hits
        try:
            return bing_search(q, limit=limit, source=self.id, hit_type="web")
        except Exception:
            return []
