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
    "bank": ("web", "docs"),
    "life": ("web", "discussion"),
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


# 主体角色：这些词命中说明结果真的在讲这件事
SUBJECT_ROLES = ("work", "subject", "user", "channel", "series", "episode")

# 泛词（意图信号）搜出来的结果降权
GENERIC_QUERY_PENALTY = 0.5


def _is_ascii_word(word: str) -> bool:
    return bool(word) and all(ord(c) < 128 for c in word)


def _word_hit(word: str, text: str, strict: bool = False) -> bool:
    """整词匹配：英文词别靠子串误伤（"cat" 不该命中 "catalog"）。

    strict=True 用于主体词：连字符、下划线也算词的一部分，
    所以 "BOCHK" 不会命中 "bochk-monitor" 这种衍生名。
    """
    if not word or not text:
        return False
    wl = word.lower()
    if _is_ascii_word(word):
        try:
            edge = r"a-z0-9_-" if strict else r"a-z0-9"
            pat = r"(?<![%s])" % edge + re.escape(wl) + r"(?![%s])" % edge
            # 注意：正则没命中就到此为止，不能再掉回子串判断
            # （原来这里漏了 return False，"BOCHK" 会命中 "bochk-monitor"）
            return bool(re.search(pat, text))
        except Exception:
            return wl in text
    return wl in text


def canonical_url(url: str) -> str:
    try:
        p = urlparse(url)
    except Exception:
        return url
    host = (p.netloc or "").lower().replace("www.", "")
    path = (p.path or "").rstrip("/")
    return urlunparse((p.scheme or "https", host, path, "", "", ""))


def _norm_title(t: str) -> str:
    """标题归一：去掉标点空格，方便判"是不是同一条"。"""
    return re.sub(r"[\s\-—_|｜·:：,，。.、!！?？【】\[\]()（）《》\"'’”“]+", "", (t or "")).lower()


def dedupe(hits: list) -> list:
    """去重：同一个 URL、或者标题几乎一样的，只留最相关的一条。

    阈值从 0.93 放宽到 0.86——"猫鼠游戏"出现 6 次、"地球科普"出现 8 次，
    这种近似标题以前能留下好几条，报告看起来就重复了。
    """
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
        nt = _norm_title(title)
        dup = False
        for prev in out:
            ptitle = (prev.get("title") or "").strip()
            if not title or not ptitle:
                continue
            pnorm = _norm_title(ptitle)
            same = bool(nt) and bool(pnorm) and (nt == pnorm or nt in pnorm or pnorm in nt)
            if not same:
                try:
                    same = difflib.SequenceMatcher(None, title, ptitle).ratio() > 0.86
                except Exception:
                    same = False
            if same:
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
    """给一条结果打分：主体词命中 > 泛词命中，热度只作微调。"""
    title = (hit.get("title") or "").lower()
    snippet = (hit.get("snippet") or "").lower()
    blob = title + " " + snippet
    score = 1.0 * provider_weight
    matched = []
    subject_matched = []
    kw_weight = 0.0
    for k in keywords or []:
        word = (k.get("word") if isinstance(k, dict) else str(k) or "").strip()
        if not word:
            continue
        role = (k.get("role") or "") if isinstance(k, dict) else ""
        try:
            wscore = float(k.get("score", 0.5)) if isinstance(k, dict) else 0.5
        except Exception:
            wscore = 0.5
        strict = role in SUBJECT_ROLES
        in_title = _word_hit(word, title, strict)
        in_blob = in_title or _word_hit(word, blob, strict)
        if not in_blob:
            continue
        matched.append(word)
        if strict:
            subject_matched.append(word)
        base = (2.0 if in_title else 0.5) * wscore
        if strict:
            base *= 1.5 if in_title else 1.2
        elif role == "intent":
            # 泛词 / 语境词：标题命中给得比之前多一些，
            # 用它做二次排序（同名项目之间，靠"文件/传输"这类语境词分先后）
            base *= 0.6 if in_title else 0.4
        kw_weight += base
    score += kw_weight
    # 热度只作微调，不许盖过关键词命中
    score += min(float(hit.get("heat") or 0), 4.0) * 0.15
    htype = hit.get("type") or "web"
    for it in intents or []:
        if htype in INTENT_TYPE_BONUS.get(it, ()):
            score += 0.8
            break
    # 影视 / 资源意图：能直接打开的资源链接排前面
    if any(i in ("media", "resource") for i in (intents or [])):
        if htype == "resource" or (hit.get("meta") or {}).get("resource"):
            score += 1.4
    # 只靠泛词搜出来的结果降权
    if hit.get("query_kind") == "intent":
        score -= GENERIC_QUERY_PENALTY
    if hit.get("meta", {}).get("accepted"):
        score += 0.8
    if htype in ("deployment", "tutorial", "source_code"):
        score += 0.5
    # URL 里就带主体词（github.com/xxx/syncpilot）：这页正是在讲它
    url_low = (hit.get("url") or "").lower()
    for w in subject_matched:
        if _word_hit(w, url_low, True):
            score += 0.8
            break
    # 官方仓库 / 官网加权，镜像与轮子副本降权
    src = hit.get("source") or ""
    if subject_matched:
        if src in ("github", "gitlab", "gitee"):
            score += 0.9          # 官方仓库：用户要的通常就是它
        elif src in ("huggingface", "npm", "dockerhub"):
            score -= 0.8          # 同名的镜像 / 轮子，不是正主
    hit["matched"] = matched
    hit["subject_matched"] = subject_matched
    hit["score"] = round(score, 4)
    return hit