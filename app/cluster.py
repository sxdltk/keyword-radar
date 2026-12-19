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

from app.keywords import (ACRONYMS, COMMON_EN, GENERIC_EN, KNOWN_TERMS,
                          is_keyword_noise, is_latin_noise)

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
    # App 界面/社交动作词：只说明"这是哪个 App 的哪个位置"，不说明内容主题
    "关注", "转发", "评论", "点赞", "收藏", "分享", "直播", "商城", "团购", "热点", "推荐",
    "搜索", "首页", "消息", "通知", "朋友", "动态", "话题", "超话", "博主", "粉丝", "正文",
    "展开", "收起", "全屏观看", "相关推荐", "相关搜索", "发布", "举报", "作者", "声明",
    "个人观点", "仅供参考", "下一篇", "上一篇", "更多", "返回", "关闭", "确定", "取消",
    "登录", "注册", "退出", "账号", "密码", "验证码", "客服", "帮助", "反馈", "选项",
    "参数", "开关", "输入", "输出", "结果", "内容摘要", "标签", "分类", "筛选", "排序",
    "复制", "粘贴", "保存", "提交", "刷新", "筛选条件", "排序方式", "简介", "详情", "评分",
    "浏览量", "阅读量", "点赞数", "收藏数", "转发数", "字数", "封面", "标题", "来源",
    "活动", "优惠", "订单", "物流", "地址", "电话", "联系", "咨询", "报名", "广场", "导航",
    # 通用描述词
    "开源", "免费版", "破解版", "绿色版", "笔记", "资源", "素材", "模板", "应用", "平台",
    "功能", "效果", "优点", "缺点", "体验", "感受", "评价", "总结", "手机", "平板", "浏览器",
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
    "github", "gitlab", "gitee", "vercel", "netlify", "cloudflare", "sourceforge",
    "群晖", "威联通", "阿里云", "腾讯云", "百度云", "华为云",
}

CONTEXT_TOKENS = TIER_A | TIER_B

# 高频英文词并进 A 级：到处都有的词不能当"同一件事"的证据
TIER_A = TIER_A | COMMON_EN

# 一个词在本次上传里出现在超过这个比例的图上，就是"到处都有的界面词"，不能用来判断同一主题
CHROME_RATIO = 0.6
# 标题里第三项至少要有第一项这么强的分数，否则宁可只写两项
TITLE_MIN_RATIO = 0.6
# 关系（互相引用）的门槛：只出现在两张图里的词才算有关系
REL_MAX_DF = 2

WEIGHT_A = 0.25
WEIGHT_B = 0.60
WEIGHT_C = 1.00

CJK_RE = re.compile(r"[\u4e00-\u9fff]")
DATE_RE = re.compile(r"(20\d{2})\s*[-/年.]\s*(\d{1,2})\s*[-/月.]\s*(\d{1,2})")
COMPACT_DATE_RE = re.compile(r"(?<!\d)(20\d{2})(\d{2})(\d{2})(?!\d)")
MD_RE = re.compile(r"(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]")
TIME_RE = re.compile(r"(?<!\d)([01]?\d|2[0-3]):([0-5]\d)(?!\d)")
REL_DAY = {"今天": "今天", "今日": "今天", "昨天": "昨天", "昨日": "昨天", "前天": "前天"}
MERIDIEM = ("上午", "下午", "中午", "晚上", "早上", "夜里", "凌晨")

# 品牌写法：Cloudflare / Webmin / SyncPilot / GBweb —— 真实产品名的典型样子
_BRANDISH_RE = re.compile(r"^[A-Z][a-z]{3,}$|^[A-Z][a-z]+[A-Z][A-Za-z]*$|^[A-Z]{2}[a-z]{2,}$")

# 适合当检索关键词，但当标题太干："README / CrossDesk" 不如 "CrossDesk / 官方网站"
TITLE_BLOCK = {
    "readme", "license", "changelog", "dockerfile", "makefile", "rss", "repository",
    "api", "sdk", "cli", "gui", "ide", "html", "css", "json", "yaml", "toml", "xml",
    "csv", "pdf", "png", "jpg", "jpeg", "svg", "zip", "rar", "iso", "exe", "apk", "ipa",
    "email", "opensource", "sourcecode", "documentation", "issues", "pullrequest",
}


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


def informative(t: str) -> bool:
    """这个词有信息量吗？中文至少 2 个字，英文至少 4 个字母。

    "Sul"、"GS"、"QD" 这种 OCR 碎片过不了这关，不该拿来判同一主题。
    """
    if CJK_RE.search(t):
        return len(t) >= 2
    return len(t) >= 4


# 连续重复字："四图国国"、"图图" 这种 OCR 碎片
CJK_REPEAT_RE = re.compile(r"(.)\1")


def strong_token(t: str) -> bool:
    """这个词能不能当"是同一件事"的硬证据？

    * 拉丁：非通用词就算（bitmanage / musicdl / compose / php）
    * 中文：至少 3 个字，且不能是 "四图国国" 这种重复字碎片
    两三个字的中文普通名词（工作 / 软件 / 银行 / 材料）太泛，
    只能用来建立"相关"关系，不能用来合并 —— 否则十张不同主题的截图会被揉成一团。
    """
    if not t or token_tier(t) != "C":
        return False
    if CJK_RE.search(t):
        if len(t) < 3:
            return False
        if re.search(r"[0-9]", t):
            return False
        if CJK_REPEAT_RE.search(t):
            return False
        return True
    if t in COMMON_EN or t in GENERIC_EN:
        return False
    if len(t) < 4:
        return t in KNOWN_TERMS or t in ACRONYMS
    return True


def _df_map(items: list) -> dict:
    df = Counter()
    for it in items:
        for t in it["tokens"]:
            df[t] += 1
    return df


def _chrome_set(df: dict, n_items: int) -> set:
    """出现在大多数图上的词 = 界面通用词（每个 App 导航栏都有的那些），不能用来判同一主题。

    至少要在 3 张图上出现过才算"到处都有"，否则只有两三张图时，
    两张图共有的正常关键词会被误当成界面词，害得本该合并的话题拆开。
    """
    if n_items <= 1:
        return set()
    limit = max(3.0, CHROME_RATIO * n_items)
    return {t for t, c in df.items() if c >= limit}


def _weights(items: list) -> tuple:
    """批次内词权重：级别决定基数，出现次数越多越不特殊（1/sqrt(df)）。"""
    df = _df_map(items)
    chrome = _chrome_set(df, len(items))
    out = {}
    for t, c in df.items():
        base = WEIGHT_A if t in chrome else {"A": WEIGHT_A, "B": WEIGHT_B, "C": WEIGHT_C}[token_tier(t)]
        idf = 1.0 / math.sqrt(c) if c > 1 else 1.0
        out[t] = base * idf
    return out, df, chrome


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


def pair_metrics(a: set, b: set, wmap: dict, df: dict = None, chrome: set = None) -> dict:
    df = df or {}
    chrome = chrome or set()
    pairs = _match_pairs(a, b)
    empty = {"inter": set(), "pairs": [], "containment": 0.0, "raw_containment": 0.0,
             "jaccard": 0.0, "evidence": False, "merge_evidence": False, "weight": 0.0,
             "tokens": [], "rel_tokens": []}
    if not pairs:
        return empty
    wa = sum(wmap.get(t, 1.0) for t in a)
    wb = sum(wmap.get(t, 1.0) for t in b)
    wi = sum(min(wmap.get(x, 1.0), wmap.get(y, 1.0)) for x, y in pairs)
    minw = min(wa, wb)
    union_w = wa + wb - wi
    # 合并证据：两边都是"硬证据词"（够具体、不是到处都有的界面词）
    merge_evidence = any(
        strong_token(x) and strong_token(y)
        and x not in chrome and y not in chrome
        for x, y in pairs
    )
    # 关联证据：只出现在两张图里的词（多了就是界面通用词），环境词也算数（nas 这种）
    rel_tokens = []
    for x, y in pairs:
        if x in chrome or y in chrome:
            continue
        if df.get(x, 1) > REL_MAX_DF or df.get(y, 1) > REL_MAX_DF:
            continue
        if not ((x in TIER_A or informative(x)) and (y in TIER_A or informative(y))):
            continue
        label = x if len(x) >= len(y) else y
        if label not in rel_tokens:
            rel_tokens.append(label)
    return {
        "inter": {x for x, _ in pairs},
        "pairs": pairs,
        "containment": (wi / minw) if minw > 0 else 0.0,
        "raw_containment": len(pairs) / max(1, min(len(a), len(b))),
        "jaccard": (wi / union_w) if union_w > 0 else 0.0,
        "evidence": merge_evidence,
        "merge_evidence": merge_evidence,
        "weight": wi,
        "tokens": sorted({x for x, _ in pairs}),
        "rel_tokens": rel_tokens,
    }


def should_merge(m: dict) -> bool:
    """合并判定。

    * 共享了"具体词"（不是 App 导航栏那种到处都有的词，也不是 OCR 碎片）-> 同一件事，合并
    * 只有环境/平台词重合 -> 同一背景，不合并（只建立关联）
    """
    if not m["pairs"]:
        return False
    if m.get("merge_evidence"):
        return True
    # 退一步：重合了 3 个以上"具体词"且覆盖率高，也算同一件事
    specific = [(x, y) for x, y in m["pairs"]
                 if token_tier(x) == "C" and token_tier(y) == "C"
                 and informative(x) and informative(y)]
    return len(specific) >= 3 and m["raw_containment"] >= 0.70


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
    """合并一组里所有成员的关键词：取最高分，去重，并丢掉 OCR 拉丁碎片。"""
    best = {}
    for m in members:
        for k in m.get("keywords") or []:
            word = (k.get("word") if isinstance(k, dict) else str(k)) or ""
            if not word:
                continue
            if is_keyword_noise(word):
                continue
            score = float(k.get("score") or 0.5) if isinstance(k, dict) else 0.5
            cur = best.get(word)
            if cur is None:
                best[word] = {"word": word, "score": score,
                              "type": (k.get("type") if isinstance(k, dict) else None) or "term",
                              "count": (k.get("count") if isinstance(k, dict) else 0),
                              "role": (k.get("role") if isinstance(k, dict) else "") or ""}
            else:
                cur["score"] = max(cur["score"], score)
                if isinstance(k, dict) and k.get("type") and cur.get("type") == "term":
                    cur["type"] = k["type"]
                if isinstance(k, dict) and k.get("role") and not cur.get("role"):
                    cur["role"] = k["role"]
    out = sorted(best.values(), key=lambda x: -float(x["score"]))
    return out[:limit]


def group_title(keywords: list, member_count: int = 1, chrome: set = None) -> str:
    """标题优先用真实品牌词 + 中文实词，避开 App 界面通用词和 OCR 碎片。"""
    chrome = chrome or set()
    entries = []
    for k in (keywords or []):
        w = (k.get("word") if isinstance(k, dict) else str(k)) or ""
        sc = float(k.get("score") or 0.0) if isinstance(k, dict) else 0.0
        if w:
            entries.append((w, sc))
    words = [w for w, _ in entries]
    brand = []   # 真实品牌 / 缩写：信息最硬，排前面
    cjk = []     # 中文实词
    for w, _ in entries:
        n = norm_token(w)
        if not n or n in chrome:
            continue
        if not CJK_RE.search(n):
            if is_latin_noise(w):
                continue
            if n in KNOWN_TERMS or n in ACRONYMS:
                if n in TITLE_BLOCK:
                    continue
                brand.append(w)
            continue
        if token_tier(n) == "C" and informative(n):
            # 排掉 OCR 碎片："四图国国"、"第3集"
            if CJK_REPEAT_RE.search(n) or re.search(r"[0-9]", n):
                continue
            cjk.append(w)
    picked = (brand + cjk)[:3]
    if picked:
        # 第三项太弱就砍掉："PPT / 中文 / 贡献" 比 "PPT / 中文" 干净
        sc_map = dict(entries)
        base = max((sc_map.get(w, 0.0) for w in picked), default=0.0)
        while len(picked) > 2 and base > 0 and sc_map.get(picked[-1], 0.0) < base * TITLE_MIN_RATIO:
            picked.pop()
    if not picked:
        picked = [w for w in words if norm_token(w) not in chrome][:3] or words[:3]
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
        # 先把 OCR 拉丁碎片剔掉，避免 "Sul"/"NE" 混进来把不同主题揉到一起
        kws = []
        for k in (it.get("keywords") or []):
            word = (k.get("word") if isinstance(k, dict) else str(k)) or ""
            if word and not is_keyword_noise(word):
                kws.append(k)
        prepared.append({
            "index": it.get("index", len(prepared)),
            "keywords": kws,
            "tokens": token_set(kws),
            "text": it.get("text") or "",
            "time_hint": it.get("time_hint") or extract_time_hint(it.get("text") or ""),
        })
    wmap, df, chrome = _weights(prepared)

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
            m = pair_metrics(prepared[i]["tokens"], prepared[j]["tokens"], wmap, df, chrome)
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
        # 界面通用词不进搜索关键词（到处都是的词搜不出东西）；
        # 但用户自己指定的词一律留着——他说了算。
        kws_clean = [k for k in kws
                     if (k.get("role") or "") == "user"
                     or norm_token(k.get("word") or "") not in chrome] or kws
        groups.append({
            "index": gi,
            "members": idxs,
            "keywords": kws_clean,
            "title": group_title(kws, len(members), chrome),
            "time_hint": {"label": time_label, "day": day},
        })

    # ---- 3. 组间关联（双向引用） ----
    relations = []
    for gi in range(len(groups)):
        for gj in range(gi + 1, len(groups)):
            shared = set()
            rel_tokens = []
            evidence = False
            for a in groups[gi]["members"]:
                for b in groups[gj]["members"]:
                    m = pair_metrics(prepared[a]["tokens"], prepared[b]["tokens"], wmap, df, chrome)
                    if m["pairs"]:
                        shared |= m["inter"]
                        if m["merge_evidence"]:
                            evidence = True
                        for t in m.get("rel_tokens") or []:
                            if t not in rel_tokens:
                                rel_tokens.append(t)
            day_a = groups[gi]["time_hint"]["day"]
            day_b = groups[gj]["time_hint"]["day"]
            same_day = bool(day_a) and day_a == day_b
            # 只有"只出现在两张图里的词"才算关联证据；同一天只是背景，不单独成关联
            if not rel_tokens:
                continue
            tokens = sorted(rel_tokens)
            reason = "共享关键词：" + "、".join(tokens[:4])
            if not evidence:
                reason += "（环境/界面词重合，算相关而不是同一件事）"
            if same_day:
                reason += "；同一时段拍摄"
            relations.append({
                "a": gi, "b": gj, "tokens": tokens,
                "reason": reason, "same_day": same_day, "specific": evidence,
            })
    return {"groups": groups, "relations": relations, "weights": wmap}
