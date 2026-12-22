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


# 平台名 / 开发工具名：看着像专名，其实是"在哪找"的泛词，不该当主体
# （截图里常出现"GitHub 开源""下载"这类文字，把 GitHub 提成主体就把内容搜偏了）
PLATFORM_WORDS = set(
    "github gitlab gitee bitbucket youtube openai huggingface huggingface pypi npm dockerhub "
    "jsdelivr vscode pycharm webstorm postman jira notion figma wordpress shopify aliyun "
    "tencent alibaba baidu google apple microsoft amazon netflix spotify paypal alipay "
    "wechat weixin douyin kuaishou zhihu bilibili xiaohongshu weibo taobao tmall jingdong "
    "facebook instagram linkedin dropbox stackoverflow jupyter tensorflow pytorch numpy pandas"
    .split()
)


def is_platform_word(word: str) -> bool:
    """平台名 / 通用工具名：不当主体。"""
    return (word or "").strip().lower() in PLATFORM_WORDS


# 手打文字里的主体角色：这些角色下，英文专名（requests / redis）也算数
SUBJECT_ROLES = ("subject", "work", "user", "channel", "series", "episode")


def _credible_subject(word: str, role: str = "") -> bool:
    """文字线索里的主体可不可信。

    中文（>=2 字）直接信；英文专名在 subject/work 角色下也信——
    「requests 库」「SyncPilot」「nginx」都是用户真正要找的东西，
    而 OCR 碎片（Sul / NE / GS）本来就不该出现在手打文字里。
    """
    w = (word or "").strip()
    if not w or _is_ui_noise(w):
        return False
    if len(CJK_RE.findall(w)) >= 2:
        return True
    if not w.isascii() or len(w) < 3:
        return False
    if w.lower() in KNOWN_LATIN:
        return True
    if role in ("subject", "work"):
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


# ===================== 文字线索的「主体」识别 =====================
# 手打一句「流浪地球2 在线观看」，真正的主体是"流浪地球2"，"在线观看"只是意图；
# 「Python requests 库怎么安装和使用」的主体是 requests（"库"是后缀，Python 是语境）。
# 主体找对了，检索式、渠道、打分才有着落。

# 英文停用词（虚词）
STOP_EN = set(
    "the a an and or of to in for on with is are was were be been being this that these those it its as at by from not no but if then than so such can could would should will shall may might must have has had do does did how what why when where which who whom i you he she they we me my your his her our their us them use used using get got make made new all any some other more most very much many few own same too only also just like back even still way thing things".split()
)

# 英文泛词：出现再多也不该成为检索关键词
GENERIC_EN = set(
    "api app apps var www com org net io web site page info null none true false nan def class return print import self str int bool dict list obj object config configuration environment env local global default example demo hello world foo bar baz ok yes data value values type types name names user users file files main index number string second seconds minute minutes hour hours day days line lines call calls last next code codes recent module modules server servers container containers service services exit exits root home ok error errors "
    "request response client address port host header body payload status message result example sample setting option system device state table column row field item key debug trace warning fatal panic cause reason detail context major minor patch release project package library function method variable parameter argument command script program instance operation process task job queue memory cpu disk network internet website link image photo folder directory path text size time date today now done success successful first prev right wrong each every both allow need must should would could will shall may might have has had does doing being been comes make take give see look want like well yet already always often sometimes usually really quite very more most less least enough another others "
    "response responses request client clients header headers payload payload".split()
)

# 泛词 / 动词：出现再多也不该成为检索词，只当"意图信号"
# （文件 / 传输 / 安装 / 在线 / 使用 / 公司 / 视频 …）
GENERIC_ZH = set(
    "文件 传输 安装 在线 使用 公司 视频 观看 下载 教程 方法 步骤 怎么 如何 完整版 免费 高清 资源 "
    "软件 工具 系统 平台 页面 资料 方案 情况 内容 需求 功能 支持 提供 进行 实现 相关 方面 操作 "
    "方式 办法 效果 性能 检索 查找 信息 东西 情况 这个 那个 一种"
    .split()
)

# 泛词的单字集合：两个单字都是泛词时，整个词也算泛词（"文件""安装""在线"）
GENERIC_ZH_CHARS = set("".join(GENERIC_ZH))


# 被切碎的泛词碎片（"线观""装在"）：留着只会污染关键词
GENERIC_FRAGMENT_CHARS = set(
    "在线观看使用文件传输安装下载教程公司视频办法情况方式资源软件工具系统页面进行实现相关操作步骤"
    "完整版免费高清需求功能支持提供检索查找东西这个那种方法"
)


def is_generic_fragment(word: str) -> bool:
    """这个词是不是泛词被切碎的碎片？是就丢掉。"""
    t = (word or "").strip()
    if not t or t in GENERIC_ZH:
        return False
    return all(c in GENERIC_FRAGMENT_CHARS for c in t)


def is_generic_word(word: str) -> bool:
    """这个词是不是泛词 / 动词？泛词只能当意图信号，不许单独拿去检索。"""
    t = (word or "").strip()
    if not t:
        return True
    if t in GENERIC_ZH:
        return True
    if len(t) >= 2 and all(c in GENERIC_ZH_CHARS for c in t):
        return True
    return False


INTENT_TAIL_RE = re.compile(
    r"(在线观看|在线看|免费观看|免费看|在哪看|哪里看|想看哪里|高清完整版|完整版|正版|蓝光|未删减|"
    r"怎么安装|如何安装|怎么用|如何使用|使用方法|使用教程|安装教程|安装方法|怎么下载|如何下载|"
    r"安装|下载|资源|片源|教程|怎么|如何|怎么办|报错|错误|异常|解决|排查|修复|"
    r"官网|官方|镜像|仓库|源码|文档|是什么|介绍|评价|推荐|区别|对比)"
)

# 英文词后面跟这些字，说明那个英文词才是主体（requests 库 → requests）
NOUN_SUFFIX = set(
    "库 包 插件 框架 工具 软件 客户端 应用 项目 服务 组件 模块 站点 教程 文档 源码 镜像"
    .split()
)

# 中文 + 数字：片名 / 产品型号（流浪地球2、唐探3、ChatGPT4）
SUBJECT_NUM_RE = re.compile(r"[\u4e00-\u9fff]{2,8}[0-9]{1,2}")
SUBJECT_NUM_BAD_PREFIX = set(
    "版本 第 高清 共 超 最 全 第几 更新 升级 适用 支持 兼容 剩余 倒数 前后 上下 2023 2024 2025"
    .split()
)

ASCII_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9+#._-]{1,31}")


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def detect_text_subject(text: str) -> dict:
    """从一段手打文字线索里找出主体（用户到底在问什么）。

    「流浪地球2 在线观看」→ 主体是 流浪地球2，「在线观看」只是意图；
    「Python requests 库怎么安装和使用」→ 主体是 requests，「库」是后缀提示。

    返回 {"subjects": [{"word","role","score","reason"}], "context": [词...], "head": str}
    """
    raw = _norm_ws(text)
    if not raw:
        return {"subjects": [], "context": [], "head": ""}
    # 先把"意图尾巴"摘掉：用户想干什么 ≠ 用户要找什么
    head = INTENT_TAIL_RE.sub(" ", raw)
    head = re.sub(r"[，,。.、:：;；!！?？]+", " ", head)
    head = re.sub(r"\s+", " ", head).strip()
    subjects = []
    seen = set()

    def add_sub(word: str, role: str, reason: str, score: float) -> None:
        w = _clean(word)
        if len(w) < 2 or not _credible_subject(w, role):
            return
        if w.lower() in seen:
            return
        seen.add(w.lower())
        subjects.append({"word": w, "role": role, "score": score, "reason": reason})

    # 1) 中文 + 数字：片名 / 产品型号（流浪地球2、唐探3）
    if len(head) <= 24:
        for mm in SUBJECT_NUM_RE.finditer(head):
            cand = mm.group(0)
            prefix = re.sub(r"[0-9]+$", "", cand)
            if prefix in SUBJECT_NUM_BAD_PREFIX:
                continue
            add_sub(cand, "work", "片名/产品名", 1.0)

    toks = ASCII_TOKEN_RE.findall(head)
    zh_tail = re.findall(r"[\u4e00-\u9fff]+", head)

    # 2) 英文词 + 中文后缀：requests 库 → requests
    if toks and zh_tail and zh_tail[-1] in NOUN_SUFFIX:
        add_sub(toks[-1], "subject", "专有名词", 0.98)
    # 3) 英文专名：SyncPilot / FastAPI
    if not subjects:
        for t in toks:
            if len(t) >= 3 and (t[:1].isupper() and any(c.isupper() for c in t[1:])):
                add_sub(t, "subject", "英文专名", 0.96)
                break
    # 3b) 全小写的专名：requests / redis（跟在"库/包"后面时由规则 2 兜住）
    if not subjects:
        for t in reversed(toks):
            low = t.lower()
            if len(t) >= 4 and t.islower() and low not in STOP_EN and low not in GENERIC_EN:
                add_sub(t, "subject", "专有名词", 0.9)
                break
    # 4) 头部第一个中文块：剪映 特效 → 剪映
    if not subjects:
        for chunk in re.split(r"[\s,，。、:：;；!！?？]+", head):
            chunk = chunk.strip()
            if len(chunk) < 2:
                continue
            if len(CJK_RE.findall(chunk)) < 2:
                continue
            if is_generic_word(chunk):
                continue
            add_sub(chunk, "subject", "主体词", 0.9)
            break
    # 语境词：头部里其余的英文词（Python 这种），当补充而不是主体
    context = []
    for t in toks:
        if not any(s["word"].lower() == t.lower() for s in subjects) and t.lower() not in context:
            context.append(t.lower())
    return {"subjects": subjects, "context": context, "head": head}

