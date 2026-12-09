"""批量线索自动分组。

用户一周攒下一堆截图，一次性上传后，平台要回答两个问题：

1. 哪些截图是同一件事  -> 合并成一个事件（同一主题）
2. 哪些截图有关联但不是同一件事 -> 互相引用（双向）

判定思路：
* 词分三级
  - A 级「环境/上下文」：nas、群晖、server、docker、界面…… 只说明"在什么环境里"
  - B 级「平台/通用产品」：mysql、redis、nginx、java…… 常见，但也可能是主题本身
  - C 级「具体词」：bitmanage、minimax、fastapi…… 真正指向某件事的专有名词
* 只有 C 级词重合才算"同一件事" -> 合并
* 只重合 A/B 级词 -> 同一环境/背景，不是同一件事 -> 只建立关联
  （这正是"nas"与"在 nas 上部署 sql"的区别）
* 相似度用 Jaccard / 包含度做辅助度量，词形相近（"存储空" vs "存储空间"）按前缀软匹配
* 时间线索：OCR 里的日期/今天昨天，用来判断"是不是同一时段"，作为关联理由
"""
from __future__ import annotations

import math
import re
from collections import Counter

# A 级：环境 / 设备 / 界面 / 通用动作 —— 只描述环境，不描述主题
TIER_A = {
    # 设备与硬件
    "nas", "san", "server", "servers", "device", "devices", "router", "switch", "disk", "raid",
    "ssd", "hdd", "pc", "laptop", "desktop", "monitor", "display", "screen", "phone", "tablet",
    # 形态与界面
    "web", "webui", "gui", "cli", "ui", "ux", "app", "application", "browser", "chrome", "safari",
    "firefox", "edge", "html", "css", "json", "yaml", "toml", "http", "https", "api", "sdk",
    # 通用动作与名词
    "version", "update", "upgrade", "install", "setup", "config", "configuration", "settings",
    "log", "logs", "error", "errors", "issue", "problem", "question", "answer", "help", "support",
    "tutorial", "guide", "doc", "docs", "documentation", "tool", "tools", "project", "service",
    "user", "account", "data", "file", "files", "code", "source", "result", "results", "list",
    "network", "cloud", "vm", "vps", "container", "system", "platform", "hardware", "software",
    # 中文环境类
    "笔记本", "电脑", "服务器", "系统", "软件", "硬件", "设备", "网络", "界面", "页面", "截图",
    "工具", "项目", "版本", "安装", "配置", "设置", "日志", "教程", "文档", "资料", "视频",
    "文章", "内容", "问题", "答案", "需求", "方案", "方法", "步骤", "管理", "后台", "前台",
    "存储", "硬盘", "群晖", "阵列", "硬盘盒", "硬盘柜", "共享文件夹", "文件", "目录",
    "安装包", "源码", "源码库", "下载", "上传", "传输", "容量", "速度", "端口", "主机", "客户端",
    "测试", "任务", "列表", "界面截图", "窗口", "按钮", "菜单", "状态",
}

# B 级：平台 / 通用产品 —— 常常是"部署在什么上面"，但也可能就是主题本身
TIER_B = {
    "docker", "kubernetes", "k8s", "nginx", "apache", "tomcat", "systemd", "iptables", "crontab",
    "linux", "ubuntu", "debian", "centos", "windows", "macos", "mac", "android", "ios",
    "mysql", "postgres", "postgresql", "redis", "mongodb", "kafka", "rabbitmq", "elasticsearch",
    "grafana", "prometheus", "jenkins", "git", "svn", "python", "java", "javascript", "typescript",
    "node", "nodejs", "golang", "rust", "php", "ruby", "swift", "kotlin", "numpy", "pandas",
    "tensorflow", "pytorch", "flask", "django", "vue", "react", "svelte", "nextjs", "nuxt",
    "webpack", "vite", "terraform", "ansible", "synology", "qnap", "truenas", "unraid", "proxmox",
    "群晖", "威联通", "阿里云", "腾讯云", "百度云", "华为云",
}

CONTEXT_TOKENS = TIER_A | TIER_B

WEIGHT_A = 0.25
WEIGHT_B = 0.60
WEIGHT_C = 1.00

DATE_RE = re.compile(r"(20\d{2})\s*[-/年.]\s*(\d{1,2})\s*[-/月.]\s*(\d{1,2})")
COMPACT_DATE_RE = re.compile(r"(?<!\d)(20\d{2})(\d{2})(\d{2})(?!\d)")
MD_RE = re.compile(r"(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]")
TIME_RE = re.compile(r"(?<!\d)([01]?\d|2[0-3]):([0-5]\d)(?!\d)")
REL_DAY = {"今天": "今天", "今日": "今天", "昨天": "昨天", "昨日": "昨天", "前天": "前天"}
MERIDIEM = ("上午", "下午", "中午", "晚上", "早上", "夜里", "凌晨")


def norm_token(word: str) -> str:
    """归一化：英文小写、去空格与连字符；中文原样保留。"""
    t = (word or "").strip().lower()
    if not t:
        return ""
    if re.search(r"[\u4e00-\u9fff]", t):
        return re.sub(r"[^\u4e00-\u9fff0-9a-z]", "", t)
    t = re.sub(r"[^a-z0-9+#]", "", t)
    return t


def token_set(keywords) -> set:
    out = set()
    for k in keywords or []:
        w = k.get("word") if isinstance(k, dict) else str(k)
        n = norm_token(w)
        if n:
            out.add(n)
    return out


def word_list(keywords) -> list:
    return [(k.get("word") if isinstance(k, dict) else str(k)) for k in (keywords or [])]


def token_tier(t: str) -> str:
    if t in TIER_A:
        return "A"
    if t in TIER_B:
        return "B"
    return "C"


def _weights(items: list) -> dict:
    """批次内词权重：级别决定基数，出现次数越多越不特殊（1/sqrt(df)）。"""
    df = Counter()
    for it in items:
        for t in it["tokens"]:
            df[t] += 1
    out = {}
    for t, c in df.items():
        base = {"A": WEIGHT_A, "B": WEIGHT_B, "C": WEIGHT_C}[token_tier(t)]
        idf = 1.0 / math.sqrt(c) if c > 1 else 1.0
        out[t] = base * idf
    return out


def _soft_eq(a: str, b: str) -> bool:
    """词形软匹配：完全相同，或一个是另一个的前缀（"存储空" vs "存储空间"）。

    只认前缀不认任意包含，避免 sql 匹配上 mysql。
    """
    if a == b:
        return True
    if len(a) < 3 or len(b) < 3:
        return False
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    return long_.startswith(short)


def _match_pairs(a: set, b: set) -> list:
    pairs = []
    used = set()
    for x in sorted(a):
        for y in sorted(b):
            if y in used:
                continue
            if _soft_eq(x, y):
                pairs.append((x, y))
                used.add(y)
                break
    return pairs


def pair_metrics(a: set, b: set, wmap: dict) -> dict:
    pairs = _match_pairs(a, b)
    empty = {"inter": set(), "pairs": [], "containment": 0.0, "raw_containment": 0.0,
             "jaccard": 0.0, "evidence": False, "weight": 0.0, "tokens": []}
    if not pairs:
        return empty
    wa = sum(wmap.get(t, 1.0) for t in a)
    wb = sum(wmap.get(t, 1.0) for t in b)
    wi = sum(min(wmap.get(x, 1.0), wmap.get(y, 1.0)) for x, y in pairs)
    minw = min(wa, wb)
    union_w = wa + wb - wi
    evidence = any(token_tier(x) == "C" and token_tier(y) != "A" for x, y in pairs)
    return {
        "inter": {x for x, _ in pairs},
        "pairs": pairs,
        "containment": (wi / minw) if minw > 0 else 0.0,
        "raw_containment": len(pairs) / max(1, min(len(a), len(b))),
        "jaccard": (wi / union_w) if union_w > 0 else 0.0,
        "evidence": evidence,
        "weight": wi,
        "tokens": sorted({x for x, _ in pairs}),
    }


def should_merge(m: dict) -> bool:
    """合并判定。

    * 有 C 级具体词重合 -> 同一件事，合并
    * 只有环境/平台词重合 -> 同一背景，不合并（除非几乎整份重合，才算同一件事）
    """
    if not m["pairs"]:
        return False
    if m["evidence"]:
        return True
    return len(m["pairs"]) >= 3 and m["raw_containment"] >= 0.70


def extract_time_hint(text: str) -> dict:
    """从 OCR 文本里抠出时间线索：完整日期 / 月日 / 时分 / 今天昨天。"""
    text = text or ""
    out = {"date": "", "md": "", "time": "", "rel": "", "label": ""}
    m = DATE_RE.search(text)
    if m:
        out["date"] = "%04d-%02d-%02d" % (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    else:
        m = COMPACT_DATE_RE.search(text)
        if m:
            out["date"] = "%04d-%02d-%02d" % (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = MD_RE.search(text)
    if m and not out["date"]:
        out["md"] = "%02d-%02d" % (int(m.group(1)), int(m.group(2)))
    m = TIME_RE.search(text)
    if m:
        out["time"] = "%02d:%02d" % (int(m.group(1)), int(m.group(2)))
    for word in REL_DAY:
        if word in text:
            out["rel"] = REL_DAY[word]
            break
    if not out["time"]:
        for word in MERIDIEM:
            if word in text:
                out["time"] = word
                break
    parts = []
    if out["date"]:
        parts.append(out["date"])
    elif out["rel"]:
        parts.append(out["rel"])
    elif out["md"]:
        parts.append(out["md"])
    if out["time"]:
        parts.append(out["time"])
    out["label"] = " ".join(parts)
    return out


def day_key(hint: dict) -> str:
    if not hint:
        return ""
    if hint.get("date"):
        return hint["date"]
    if hint.get("rel"):
        return hint["rel"]
    return ""


def _merge_keywords(members: list, limit: int = 14) -> list:
    """合并一组里所有成员的关键词：取最高分，去重。"""
    best = {}
    for m in members:
        for k in m.get("keywords") or []:
            word = (k.get("word") if isinstance(k, dict) else str(k)) or ""
            if not word:
                continue
            score = float(k.get("score") or 0.5) if isinstance(k, dict) else 0.5
            cur = best.get(word)
            if cur is None:
                best[word] = {"word": word, "score": score,
                              "type": (k.get("type") if isinstance(k, dict) else None) or "term",
                              "count": (k.get("count") if isinstance(k, dict) else 0)}
            else:
                cur["score"] = max(cur["score"], score)
                if isinstance(k, dict) and k.get("type") and cur.get("type") == "term":
                    cur["type"] = k["type"]
    out = sorted(best.values(), key=lambda x: -float(x["score"]))
    return out[:limit]


def group_title(keywords: list, member_count: int = 1) -> str:
    words = [w for w in word_list(keywords) if w]
    spec = [w for w in words if token_tier(norm_token(w)) == "C"]
    picked = spec[:3] or words[:3]
    if not picked:
        return "未命名线索"
    return " / ".join(picked)[:70]


def group(items: list) -> dict:
    """把一批线索分成若干事件组，并算出组之间的关联。

    items: [{"index": int, "keywords": [...], "text": str}, ...]
    返回: {"groups": [...], "relations": [...]}
    """
    prepared = []
    for it in items:
        prepared.append({
            "index": it.get("index", len(prepared)),
            "keywords": it.get("keywords") or [],
            "tokens": token_set(it.get("keywords")),
            "text": it.get("text") or "",
            "time_hint": it.get("time_hint") or extract_time_hint(it.get("text") or ""),
        })
    wmap = _weights(prepared)

    # ---- 1. 合并：并查集 ----
    parent = list(range(len(prepared)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(x, y):
        rx, ry = find(x), find(y)
        if rx != ry:
            parent[max(rx, ry)] = min(rx, ry)

    for i in range(len(prepared)):
        for j in range(i + 1, len(prepared)):
            m = pair_metrics(prepared[i]["tokens"], prepared[j]["tokens"], wmap)
            if should_merge(m):
                union(i, j)

    buckets = {}
    for i in range(len(prepared)):
        buckets.setdefault(find(i), []).append(i)

    # ---- 2. 组内关键词与标题 ----
    groups = []
    for gi, (_, idxs) in enumerate(sorted(buckets.items(), key=lambda kv: min(kv[1]))):
        members = [prepared[i] for i in idxs]
        kws = _merge_keywords(members)
        hints = [m["time_hint"] for m in members if m["time_hint"]]
        time_label = ""
        day = ""
        for h in hints:
            if h.get("label") and not time_label:
                time_label = h["label"]
            dk = day_key(h)
            if dk and not day:
                day = dk
        groups.append({
            "index": gi,
            "members": idxs,
            "keywords": kws,
            "title": group_title(kws, len(members)),
            "time_hint": {"label": time_label, "day": day},
        })

    # ---- 3. 组间关联（双向引用） ----
    relations = []
    for gi in range(len(groups)):
        for gj in range(gi + 1, len(groups)):
            shared = set()
            evidence = False
            for a in groups[gi]["members"]:
                for b in groups[gj]["members"]:
                    m = pair_metrics(prepared[a]["tokens"], prepared[b]["tokens"], wmap)
                    if m["pairs"]:
                        shared |= m["inter"]
                        if m["evidence"]:
                            evidence = True
            day_a = groups[gi]["time_hint"]["day"]
            day_b = groups[gj]["time_hint"]["day"]
            same_day = bool(day_a) and day_a == day_b
            if not shared and not same_day:
                continue
            tokens = sorted(shared)
            if tokens:
                reason = "共享关键词：" + "、".join(tokens[:4])
                if not evidence:
                    reason += "（只是环境/平台词重合，算相关而不是同一件事）"
            else:
                reason = "同一时段截图（" + (day_a or "同一天") + "）"
            relations.append({
                "a": gi, "b": gj, "tokens": tokens,
                "reason": reason, "same_day": same_day, "specific": evidence,
            })
    return {"groups": groups, "relations": relations, "weights": wmap}
