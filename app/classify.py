"""Result classification, de-duplication and ranking."""
from __future__ import annotations

import difflib
import re
from urllib.parse import urlparse, urlunparse

TYPE_LABELS = {
    "source_code": "源码",
    "tutorial": "教程",
    "deployment": "部署",
    "package": "软件包",
    "software": "软件下载",
    "model": "模型/数据集",
    "video": "视频",
    "resource": "影视资源",
    "discussion": "问答讨论",
    "docs": "文档",
    "web": "网页",
    "other": "其他",
}

DEPLOY_RE = re.compile(
    r"部署|deploy|install|安装|搭建|上线|集群|cluster|helm|kubernetes|k8s|docker|compose|环境配置|运维|devops|ci/cd|pipeline|服务器配置",
    re.I,
)
TUTORIAL_RE = re.compile(
    r"教程|入门|上手|实战|教学|guide|tutorial|how to|handbook|cheatsheet|笔记|实践|quickstart|quick start|learn",
    re.I,
)
DOCS_RE = re.compile(r"文档|说明书|manual|reference|api ?doc|readme|官方文档", re.I)
TROUBLE_RE = re.compile(r"报错|错误|异常|解决|修复|排查|error|exception|traceback|fix|debug|issue", re.I)

INTENT_TYPE_BONUS = {
    "deployment": ("deployment", "source_code"),
    "source": ("source_code",),
    "tutorial": ("tutorial", "video"),
    "troubleshoot": ("discussion", "tutorial"),
    "download": ("software", "package"),
    "comparison": ("web", "discussion"),
    "api": ("docs", "source_code"),
    "media": ("resource", "video"),
    "resource": ("resource", "video"),
}


def classify(hit: dict, intents: list) -> str:
    source = hit.get("source", "")
    url = (hit.get("url") or "").lower()
    title = hit.get("title") or ""
    snippet = hit.get("snippet") or ""
    blob = f"{title} {snippet}"
    meta = hit.get("meta") or {}

    if meta.get("assets"):
        return "software"
    if meta.get("resource"):
        return "resource"
    if url.startswith("magnet:") or ".torrent" in url or "ed2k://" in url:
        return "resource"
    if any(h in (urlparse(url).netloc or "") for h in (
        "pan.baidu.com", "aliyundrive.com", "pan.quark.cn", "115.com", "lanzou",
        "123pan.com", "weiyun.com", "ksyun.com",
    )):
        return "resource"
    if source == "github" or "github.com" in url:
        if "/releases" in url or "/releases/" in url:
            return "software"
        return "source_code"
    if source in ("npm", "pypi", "dockerhub") or "npmjs.com" in url or "pypi.org" in url or "hub.docker.com" in url:
        return "package"
    if source == "huggingface" or "huggingface.co" in url:
        return "model"
    if source == "bilibili":
        return "video"
    if source == "stackoverflow":
        return "discussion"
    if source in ("juejin", "csdn"):
        if TROUBLE_RE.search(blob):
            return "discussion"
        if DEPLOY_RE.search(blob):
            return "deployment"
        return "tutorial"
    if DEPLOY_RE.search(blob):
        return "deployment"
    if TUTORIAL_RE.search(blob):
        return "tutorial"
    if DOCS_RE.search(blob):
        return "docs"
    if TROUBLE_RE.search(blob):
        return "discussion"
    return "web"


def canonical_url(url: str) -> str:
    try:
        p = urlparse(url)
    except Exception:
        return url
    host = (p.netloc or "").lower().replace("www.", "")
    path = (p.path or "").rstrip("/")
    return urlunparse((p.scheme or "https", host, path, "", "", ""))


def dedupe(hits: list) -> list:
    out = []
    by_url = {}
    for h in hits:
        cu = canonical_url(h.get("url") or "")
        if cu and cu in by_url:
            prev = by_url[cu]
            if (h.get("score") or 0) > (prev.get("score") or 0):
                out[out.index(prev)] = h
                by_url[cu] = h
            continue
        title = (h.get("title") or "").strip()
        dup = False
        for prev in out:
            if not title or not prev.get("title"):
                continue
            if difflib.SequenceMatcher(None, title, prev["title"]).ratio() > 0.93:
                if (h.get("score") or 0) > (prev.get("score") or 0):
                    out[out.index(prev)] = h
                dup = True
                break
        if dup:
            continue
        by_url[cu] = h
        out.append(h)
    return out


def score_hit(hit: dict, keywords: list, intents: list, provider_weight: float) -> float:
    blob = f"{hit.get('title','')} {hit.get('snippet','')}".lower()
    score = 1.0 * provider_weight
    matched = []
    kw_weight = 0.0
    for k in keywords:
        word = (k.get("word") if isinstance(k, dict) else str(k)).strip()
        if not word:
            continue
        wl = word.lower()
        if wl in blob:
            matched.append(word)
            kw_weight += 1.4 * float(k.get("score", 0.5) if isinstance(k, dict) else 0.5)
            if wl in (hit.get("title") or "").lower():
                kw_weight += 0.8
    score += kw_weight
    score += min(float(hit.get("heat") or 0), 4.0) * 0.55
    htype = hit.get("type") or "web"
    for it in intents or []:
        if htype in INTENT_TYPE_BONUS.get(it, ()):
            score += 1.1
            break
    if hit.get("meta", {}).get("accepted"):
        score += 0.8
    if htype in ("deployment", "tutorial", "source_code"):
        score += 0.5
    hit["matched"] = matched
    hit["score"] = round(score, 4)
    return hit