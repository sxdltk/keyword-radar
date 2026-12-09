"""从截图 / 文字线索里抓「主要内容」，而不是把画面上的每个字都当成关键词。

短视频 App 的截图里，真正有信息量的通常只有几处：

    @坤仔电影                      → 谁发的（发布者）
    第3集 | 一口气看完精彩韩影      → 这条视频讲什么（单集标题）
    《嫌疑人》，项级特工为了复仇     → 讲的是哪部片子（作品）
    合集 猫鼠游戏电影系列           → 属于哪个系列

其余「热点 直播 商城 全屏 推荐 关注」是 App 界面文字，纯噪音，
按老办法平铺成关键词只会把调查带偏——用户要的是"主要内容"，不是"画面上所有字"。

三条铁律：
  1. 结构优先：@账号 / 《片名》 / 集数标题 / 合集 / 话题；
  2. 可信度校验：OCR 碎片（VUASe / Jll / Oryy）不算主体；
  3. 界面词永远不算内容。
"""
from __future__ import annotations

import re

# App 界面文字：出现再多也不是内容
UI_NOISE_ZH = set(
    "热点 直播 商城 推荐 关注 全屏 展开 消息 朋友 点赞 收藏 评论 转发 订阅 观看 播放 "
    "搜索 首页 我的 设置 登录 注册 清晰 智能 倍速 弹幕 举报 分享 主页 头像 粉丝 获赞 "
    "客服 隐私 版权 更多 稍后 取消 确定 完成 跳过 追剧 选集 演职员 剧照 预告 花絮 "
    "抢先 续集 独播 首播 完结 官宣 主演 导演 演员 表态 好评 热播 更新 免费 合集 全屏观看"
    .split()
)

# 影视 / 资源的信号词（要够硬，"观看/高清"这种太泛的词不算）
MEDIA_RE = re.compile(
    r"电影|剧集|电视剧|综艺|动漫|纪录片|影视|解说|在线观看|免费观看|全集|正片|片单|"
    r"第\s*[0-9一二三四五六七八九十]+\s*[集期话部]",
)
RESOURCE_RE = re.compile(r"网盘资源|磁力链接|磁力搜索|magnet:|ed2k|片源|影视资源|资源下载|种子下载")
GENRE_RE = re.compile(r"(韩影|美影|日剧|港剧|台剧|国剧|欧美剧|华语片|悬疑|犯罪|动作片|爱情片|喜剧|科幻片|战争片|纪录片)")

AT_RE = re.compile(r"@([\u4e00-\u9fffA-Za-z0-9_\u00b7-]{2,24})")
BOOK_RE = re.compile(r"《([^》\n]{1,40})》")
EPISODE_RE = re.compile(r"第\s*([0-9一二三四五六七八九十]+)\s*[集期话部]\s*[|丨]?\s*(.*)")
SERIES_RE = re.compile(r"(?:合集|专辑|全部系列)\s*[:：]?\s*([^\n|｜]{2,40})")
HASHTAG_RE = re.compile(r"#([^#\n]{2,30})#")

ROLE_SCORE = {
    "channel": 1.0,   # 发布者 / 账号
    "work": 0.95,     # 作品 / 片名
    "episode": 0.8,   # 单集标题
    "series": 0.72,   # 系列 / 合集
    "genre": 0.6,     # 类型 / 题材
    "topic": 0.45,    # 话题标签
}
STRONG_ROLES = ("channel", "work", "episode", "series")

CJK_RE = re.compile(r"[\u4e00-\u9fff]")
# 拉丁主体：只认已知品牌，或像 CrossDesk / SyncPilot 这种规范驼峰
KNOWN_LATIN = {
    "crossdesk", "syncpilot", "musicdl", "cloudflare", "webmin", "translator", "dockerhub",
    "huggingface", "kubernetes", "openai", "github", "gitlab", "gitee", "bilibili", "douyin",
    "xiaohongshu", "zhihu", "tailwind", "obsidian", "typora", "postman", "vscode", "syncthing",
}
CAMEL_TWO_RE = re.compile(r"^[A-Z][a-z]{2,}[A-Z][a-z]{1,}$")
CAMEL_ONE_RE = re.compile(r"^[A-Z][a-z]{3,}$")


def _clean(word: str) -> str:
    w = re.sub(r"\s+", "", (word or "").strip())
    w = w.strip("·.,，。、:：;；!！?？|｜")
    # 尾部粘着的 OCR 拉丁碎片（"...复仇es"）
    w = re.sub(r"[A-Za-z]{1,3}$", "", w) if len(CJK_RE.findall(w)) >= 2 else w
    return w


# 导航栏 / 播放器上的词：切碎后混进别的词里（"全屏观""人观点""播商城"），
# 这批词即使出现在词中间也一律当垃圾；但"登录/注册/更新/免费"这种可能是有意义的
# 技术词，所以只做整词匹配，不做包含匹配。
UI_STRONG = set(
    "全屏 商城 直播 热点 推荐 关注 点赞 评论 转发 收藏 弹幕 倍速 画质 投屏 截屏 团购 "
    "展开 收起 播放 观看 订阅 剧集 追剧 选集 预告 演职员 剧照 官宣 主演 热播 完结 "
    "独播 首播 续集 抢先 我的 首页 消息 朋友 隐私 版权 客服 稍后 跳过 举报 分享 "
    "搜索 扫码 切换 发送 复制 开通 会员 全屏观看"
    .split()
)


def contains_ui_noise(word: str) -> bool:
    """词里夹着界面词碎片（"全屏观""人观点""播商城"）——OCR 切碎后的垃圾。"""
    w = (word or "").strip()
    if not w:
        return True
    if w in UI_NOISE_ZH:
        return True
    for noise in UI_STRONG:
        if len(noise) >= 2 and noise in w:
            return True
    return False


def _is_ui_noise(word: str) -> bool:
    w = (word or "").strip()
    if w in UI_NOISE_ZH:
        return True
    for noise in UI_NOISE_ZH:
        if len(noise) >= 2 and w.startswith(noise) and len(w) <= len(noise) + 4:
            return True
    return False


def _credible(word: str, role: str = "") -> bool:
    """这个主体可信吗？OCR 碎片（VUASe / Jll / Oryy）不算数。"""
    w = (word or "").strip()
    if not w or _is_ui_noise(w):
        return False
    cjk = len(CJK_RE.findall(w))
    if cjk >= 2:
        return True
    if not w.isascii():
        return False
    low = w.lower()
    if low in KNOWN_LATIN:
        return True
    if role == "channel":
        # 账号名：规范驼峰（CrossDesk / SyncPilot）或纯小写长词（musicdl）
        if CAMEL_TWO_RE.match(w):
            return True
        if w.islower() and len(w) >= 5:
            return True
    return False


def detect_content(text: str) -> dict:
    """从文本里抽主要内容。

    返回:
        {"subjects": [{"word","role","score","reason"}], "intent": str,
         "title": str, "queries": list, "media": bool}
    """
    raw = (text or "")
    lines = [l.strip() for l in raw.splitlines() if l.strip()]
    subjects: list = []
    seen: set = set()

    def add(word: str, role: str, reason: str = "") -> None:
        w = _clean(word)
        if len(w) < 2 or not _credible(w, role):
            return
        low = w.lower()
        if low in seen:
            return
        seen.add(low)
        subjects.append({
            "word": w,
            "role": role,
            "score": ROLE_SCORE.get(role, 0.5),
            "reason": reason,
        })

    # 1) 发布者 @账号
    for m in AT_RE.finditer(raw):
        add(m.group(1), "channel", "@账号")

    # 2) 作品名《片名》
    for m in BOOK_RE.finditer(raw):
        add(m.group(1), "work", "书名号")

    # 3) 单集标题：第N集 后面那行（可能跨行）
    for i, line in enumerate(lines):
        m = EPISODE_RE.search(line)
        if not m:
            continue
        tail = (m.group(2) or "").strip()
        parts = [tail] if tail else []
        for nxt in lines[i + 1 : i + 3]:
            if len(nxt) > 40 or _is_ui_noise(nxt):
                break
            if EPISODE_RE.search(nxt) or AT_RE.search(nxt) or SERIES_RE.search(nxt):
                break
            parts.append(nxt)
        title = _clean("".join(parts))
        if title and len(title) <= 30 and len(CJK_RE.findall(title)) >= 2:
            add(title, "episode", "集数标题")
        break

    # 4) 系列 / 合集
    for m in SERIES_RE.finditer(raw):
        name = _clean(m.group(1))
        name = re.sub(r"(电影|电视剧|剧集)?系列$", "", name).strip()
        add(name or m.group(1), "series", "合集/系列")

    # 5) 题材
    for m in GENRE_RE.finditer(raw):
        add(m.group(1), "genre", "题材")

    # 6) 话题标签
    for m in HASHTAG_RE.finditer(raw):
        add(m.group(1), "topic", "话题")

    media = bool(MEDIA_RE.search(raw))
    intent = ""
    if media:
        intent = "media"
        if RESOURCE_RE.search(raw):
            intent = "resource"
    elif RESOURCE_RE.search(raw):
        intent = "resource"

    roles = {s["role"]: s["word"] for s in subjects}
    work = roles.get("work") or ""
    channel = roles.get("channel") or ""
    series = roles.get("series") or ""
    genre = roles.get("genre") or ""

    title = ""
    if channel and work:
        title = channel + " · " + work
    elif work:
        title = work
    elif channel:
        title = channel
    elif series:
        title = series

    queries = build_queries(work, channel, series, genre, intent)
    return {
        "subjects": subjects,
        "intent": intent,
        "title": title,
        "queries": queries,
        "media": media,
    }


def build_queries(work: str, channel: str, series: str, genre: str, intent: str) -> list:
    """按内容类型给检索式：影视/资源只要"哪里能看/能下"，不要"安装命令"。"""
    if intent not in ("media", "resource"):
        return []
    out = []
    if work:
        base = (work + " " + genre).strip() if genre else work
        out.append(base + " 在线观看 完整版")
        out.append(base + " 免费观看 高清")
        out.append(base + " 下载 资源")
    if channel and work:
        out.append(channel + " " + work)
    if channel:
        out.append(channel + " 合集 全集")
    if series:
        out.append(series + " 在线观看")
        out.append(series + " 下载")
    seen, uniq = set(), []
    for q in out:
        q = (q or "").strip()
        if q and q.lower() not in seen:
            seen.add(q.lower())
            uniq.append(q)
    return uniq[:8]


def subject_keywords(subjects: list, limit: int = 5) -> list:
    """把主体转成关键词列表（带 role，供调查阶段决定渠道与检索式）。"""
    out = []
    for s in sorted(subjects or [], key=lambda x: -float(x.get("score") or 0)):
        w = _clean(s.get("word") or "")
        if not w or len(w) > 24:
            continue
        out.append(
            {
                "word": w,
                "score": round(float(s.get("score") or 0.6), 4),
                "weight": round(float(s.get("score") or 0.6), 4),
                "type": "concept",
                "count": 1,
                "role": s.get("role") or "",
            }
        )
        if len(out) >= limit:
            break
    return out


def strong_subjects(subjects: list) -> list:
    """真正代表"主要内容"的主体（发布者 / 作品 / 单集 / 系列）。"""
    return [s for s in (subjects or []) if s.get("role") in STRONG_ROLES]
