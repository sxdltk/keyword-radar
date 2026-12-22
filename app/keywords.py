"""Text -> keyword extraction (jieba TF-IDF + POS + english tokens + phrase + weight tuning)."""
from __future__ import annotations

import math
import re
from collections import Counter

from app import content as content_mod

def _ensure_jieba():
    """jieba 词典约占 150MB 内存，按需加载：只有文本里真的出现中文时才载入。

    返回 (jieba, jieba.analyse) 或 False（不可用）。
    """
    global _JIEBA
    if _JIEBA is None:
        from app.config import LITE

        if LITE:
            _JIEBA = False
            return _JIEBA
        try:
            import jieba  # type: ignore
            import jieba.analyse  # type: ignore

            _JIEBA = (jieba, jieba.analyse)
        except Exception:  # pragma: no cover
            _JIEBA = False
    return _JIEBA


_JIEBA = None

STOP_ZH = set(
    "的 了 和 是 就 都 而 及 与 着 或 一个 没有 我们 你们 他们 这个 那个 什么 怎么 如何 为什么 可以 这样 因为 所以 但是 如果 需要 使用 进行 通过 已经 还有 一些 可能 应该 一直 就是 不是 我 你 他 她 它 们 个 种 些 上 下 中 内 外 时 后 前 里 边 对 把 被 让 从 到 给 很 最 更 太 又 再 才 只 还 也 等 呢 吗 吧 啊 呀 有 在 会 来 去 说 做 想 看 新 老 大家 现在 目前 这里 那里 时候 方式 问题 情况 内容 关于 以及 并且 或者 比如 例如 然后 最后 由于 因此 一直 更多 最好 不能 一定 自己 别人 它们 之间 以上 以下 其中 一种 出来 起来 下去 过来 的话 而已 看看 帮忙 请问 谢谢 导致 使得 具有 提供 支持 包括 相关 成为 进行 通过 使用 已经 还是 一部分 同时 另外 此外 因此 然而 我要 我们 咱们 想要 希望 麻烦 能不能 是不是 怎么办 如何解决 咋办".split()
)

STOP_EN = content_mod.STOP_EN

# 泛用词：出现再多也不该成为检索关键词，只给很低的权重
GENERIC_EN = content_mod.GENERIC_EN

TECH_HINTS = {
    "docker", "kubernetes", "k8s", "nginx", "redis", "mysql", "postgres", "postgresql", "mongodb", "elasticsearch",
    "opensearch", "kafka", "rabbitmq", "flink", "spark", "hadoop", "hdfs", "pytorch", "tensorflow", "keras",
    "paddlepaddle", "numpy", "pandas", "scikit-learn", "sklearn", "transformers", "huggingface", "fastapi", "flask",
    "django", "springboot", "spring", "springcloud", "vue", "react", "angular", "svelte", "next.js", "nuxt", "webpack",
    "vite", "tailwind", "node.js", "nodejs", "deno", "bun", "typescript", "javascript", "python", "golang", "rust",
    "java", "kotlin", "swift", "ruby", "php", "laravel", "rails", "celery", "openai", "anthropic", "minimax", "llm",
    "rag", "langchain", "llamaindex", "agent", "cuda", "nvidia", "jax", "vscode", "idea", "jenkins", "gitlab",
    "github", "gitee", "apache", "supabase", "firebase", "vercel", "netlify", "aws", "azure", "gcp", "alicloud",
    "qt", "electron", "flutter", "unity", "unreal", "ffmpeg", "sqlite", "psycopg2", "sqlalchemy", "pydantic",
    "gateway", "upstream", "proxy", "ingress", "cluster", "namespace", "middleware", "endpoint", "webhook",
    "kubectl", "helm", "compose", "pipeline", "workflow", "registry", "artifact", "certificate", "ssl", "tls",
    "gunicorn", "uvicorn", "celery", "httpx", "aiohttp", "websockets", "grpc", "protobuf", "graphql", "oauth",
    "jwt", "elasticsearch", "nginx", "tomcat", "systemd", "dockerfile", "pytest", "vitest", "playwright",
    "alembic", "gunicorn", "uvicorn", "memcached", "grafana", "prometheus", "nacos", "apollo", "seata", "dubbo",
    "shiro", "gradle", "maven", "npm", "pnpm", "yarn", "webpack5", "esbuild", "rollup", "vitepress", "docusaurus",
    "argparse", "requests", "httpx", "axios", "jquery", "element", "antd", "ant-design", "arco", "naive-ui",
    "tesseract", "paddleocr", "opencv", "numpy2", "cuda12", "cuda11", "pytorch2", "ros", "arduino", "esp32",
    "arduino-ide", "postgresql15", "mysql8", "redis7", "nginx1", "kafka3",
}

def is_generic_word(word: str) -> bool:
    """泛词 / 动词：只当意图信号，禁止单独拿去检索。

    中文泛词表在 content 模块里（那边也要用），英文泛词在这里。
    """
    t = (word or "").strip()
    if not t:
        return True
    low = t.lower()
    if low in GENERIC_EN:
        return True
    return content_mod.is_generic_word(t)


# 只在单词层面降权（出现在短语里时保留，例如 "Connection refused"）
WEAK_EN = set("connection connected connect name page content part number level line item bad good new old first last".split())

# OCR 噪声：末尾孤立大写字母，例如 rootG / prodG
OCR_NOISE_RE = re.compile(r"^[a-z]{3,}[A-Z]$")
CODE_FILE_RE = re.compile(r"\.(py|js|ts|tsx|jsx|go|java|rb|php|cs|rs|yml|yaml|json|sh|conf|log|txt)$", re.I)

INTENT_PATTERNS = [
    ("deployment", r"部署|deploy|deployment|上线|集群|k8s|kubernetes|helm|docker|compose|安装|install|搭建|构建|build"),
    ("source", r"源码|源代码|source ?code|repo|repository|代码实现|实现原理|原理"),
    ("tutorial", r"教程|入门|上手|教学|guide|tutorial|handbook|学习|crash course"),
    ("troubleshoot", r"报错|错误|异常|error|exception|traceback|failed|failure|bug|崩溃|crash|排查|debug|fix|修复|解决"),
    ("download", r"下载|download|获取|安装包|installer|release"),
    ("comparison", r"对比|比较|选型|vs|versus|区别|哪个好|alternatives|替代"),
    ("api", r"api|接口|sdk|集成|integration|调用"),
    ("job", r"岗位|职位|任职|招聘|投递简历|简历投递|岗位职能|岗位职责|薪资待遇|福利待遇|求职"),
    ("media", r"电影|剧集|电视剧|综艺|动漫|纪录片|解说|影视|在线观看|免费观看|全集|完整版|蓝光|"
               r"在线看|在哪看|哪里看|想看哪里|高清完整版|未删减|正版|追剧|片单|看片"),
    ("resource", r"下载资源|网盘资源|磁力链接|磁力搜索|magnet:|ed2k|种子下载|资源片源|片源|"
                 r"影视资源|资源下载|磁力|种子下载"),
    ("bank", r"银行|信用卡|储蓄卡|借记卡|贷款|理财|存款|汇款|转账|支行|开户|还款|"
             r"汇丰|hsbc|花旗|招商银行|工商银行|建设银行|中国银行"),
    ("life", r"菜谱|食谱|做饭|旅游|景点|天气|减肥|健身|育儿|婚礼|签证|攻略|生活"),
]

VERSION_RE = re.compile(r"^\d+(\.\d+){0,3}$")
EN_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9+#._-]{1,31}")
ERRCODE_RE = re.compile(r"^(?:[A-Z]{2,}[-_]?\d{2,}[A-Z0-9]*|E\d{3,}|\d{4,})$")
ZH_RANGE = ("\u4e00", "\u9fff")
SPLIT_RE = re.compile(r"[\n\r.;:,!?()\[\]{}|/\\]+")


def normalize(text: str) -> str:
    if not text:
        return ""
    t = text.replace("\u3000", " ").replace("\xa0", " ")
    out = []
    for ch in t:
        code = ord(ch)
        if code in (0xFF01, 0xFF0C, 0xFF1A, 0xFF1B, 0xFF1F):
            out.append(chr(code - 0xFEE0))
        elif code == 0xFF08:
            out.append("(")
        elif code == 0xFF09:
            out.append(")")
        else:
            out.append(ch)
    return "".join(out)


def detect_intents(text: str) -> list:
    t = (text or "").lower()
    hits = []
    for name, pat in INTENT_PATTERNS:
        if re.search(pat, t, flags=re.I):
            hits.append(name)
    # 「片名 + 下载/资源」是影视资源，不是软件安装
    if re.search(r"电影|剧集|电视剧|影视|在线观看|全集|完整版|纪录片|动漫|综艺", t) and \
            re.search(r"下载|资源|片源|网盘|磁力|种子", t):
        if "resource" not in hits:
            hits.append("resource")
    # 银行 / 岗位 / 生活类不是"下载软件"，去掉 download 意图
    if any(i in ("bank", "job", "life") for i in hits) and "download" in hits:
        hits.remove("download")
    return hits


def _en_tokens(text: str) -> list:
    toks = []
    for m in EN_TOKEN_RE.finditer(text):
        tok = m.group(0).strip("._-")
        if len(tok) < 2:
            continue
        low = tok.lower()
        if low in STOP_EN or low.isdigit():
            continue
        toks.append(tok)
    return toks


def _is_techy(token: str) -> bool:
    low = token.lower()
    if low in TECH_HINTS:
        return True
    if any(ch.isupper() for ch in token[1:]):
        return True
    if "." in token and not token.endswith("."):
        return True
    return False


# --- OCR 拉丁噪声过滤 -----------------------------------------------------
# 截图 OCR 经常把中文字形、图标、装饰字误认成拉丁字母，产出 "Sul"、"NE"、"GS"、
# "ill ull"、"My.aree" 这类碎片。它们搜不出东西，还会让同一次上传的 10 张不同主题
# 截图被揉成同一个事件。下面这套规则只对 OCR 文本生效（noisy=True），
# 用户手打的文字照常走老路。

# 已知技术词 / 品牌 / 常用短词：截图里出现这些拉丁词，基本都是真的内容
KNOWN_TERMS = set(TECH_HINTS) | {
    # 云 / 服务器 / 运维
    "cloudflare", "webmin", "php", "mariadb", "sqlite", "caddy", "traefik", "haproxy",
    "memcached", "minio", "nextcloud", "transmission", "qbittorrent", "deluge", "jellyfin",
    "plex", "emby", "alist", "portainer", "synology", "truenas", "opnsense", "mikrotik",
    "v2ray", "xray", "shadowsocks", "wireguard", "tailscale", "zerotier",
    # 应用 / 站点
    "ixibe", "apython", "translator", "deepl", "chatgpt", "gemini", "claude", "doubao",
    "cursor", "vscode", "webstorm", "pycharm", "postman", "insomnia", "obsidian", "notion",
    "typora", "logseq", "anki", "quasar", "affine", "appstore", "apkmirror", "f-droid",
    "github", "gitlab", "gitee", "readme", "license", "changelog", "dockerfile", "makefile",
    # 协议 / 格式 / 扩展
    "email", "http", "https", "tcp", "udp", "dns", "cdn", "vpn", "ssh", "sftp", "ftp",
    "smb", "nfs", "webdav", "ipv4", "ipv6", "ssl", "tls", "sql", "html", "css", "json",
    "yaml", "toml", "xml", "csv", "markdown", "pdf", "epub", "png", "jpg", "jpeg", "gif",
    "svg", "zip", "rar", "iso", "exe", "apk", "ipa", "crx", "wasm", "nvm", "nodejs",
    # 硬件 / 品牌
    "cpu", "gpu", "ram", "ssd", "hdd", "nvme", "nas", "san", "usb", "pcie", "router",
    "mate", "xiaomi", "huawei", "iphone", "ipad", "macbook", "thinkpad", "intel", "amd",
    # 金融 / 日常
    "hsbc", "bochk", "icbc", "cmb", "citic", "visa", "mastercard", "paypal", "alipay",
    "wechat", "weibo", "douyin", "bilibili", "zhihu", "xiaohongshu",
    # 具体产品
    "musicdl", "syncpilot", "crossdesk", "ifast", "bitwarden", "tailwind", "pip", "vue",
}

# 高频英文虚词 / 网页常见词：它们到处都有，不能用来判断"是不是同一件事"
COMMON_EN = set(
    "the a an and or of to in for on with is are was were be been being this that these those "
    "it its as at by from not no but if then than so such can could would should will shall may "
    "might must have has had do does did how what why when where which who whom i you he she "
    "they we me my your his her our us them use used using get got make made new all any some "
    "other more most very much many few own same too only also just like back even still way "
    "thing things full free best top one two three four five six seven eight nine ten first "
    "last next down over under out off up here there when which where whose why how that these "
    "those been being comes take give see look want like well yet already always often "
    "sometimes usually really quite very too so than then thus because since until unless while "
    "both each other another such own my your our their his her mine ours yours itself "
    "guide tips tricks review price cost buy sale discount offer deal order ship shipping "
    "delivery service support contact about home page site link click view watch read "
    "download upload share save edit delete add remove create update change set start stop "
    "install setup upgrade follow join group team account profile password email phone number "
    "address city country region world today yesterday tomorrow morning night weekend daily "
    "welcome thanks thank hello hi hey sorry ok okay yes yeah nope maybe probably really "
    "video video photo image music movie game app software hardware device program system "
    "company business project team member people friend family baby shop store market sale "
    "hot new best popular latest trending more less much many few"
    .split()
)

# 全大写缩写：截图里最容易被 OCR 切碎的一类，只有名单里的才留
ACRONYMS = {
    "api", "sdk", "cli", "gui", "ide", "ram", "rom", "gpu", "cpu", "ssd", "hdd",
    "nvme", "nas", "san", "usb", "lan", "wan", "vpn", "ssh", "ftp", "smb", "nfs", "cdn",
    "dns", "tcp", "udp", "ssl", "tls", "sql", "php", "html", "css", "ocr", "rss",
    "ipv4", "ipv6", "csv", "pdf", "png", "jpg", "svg", "zip", "rar", "iso", "exe", "apk", "ipa",
    "ppt", "doc", "xls", "txt", "yml", "env", "ios", "mac", "llm", "gpt", "wasm", "html5",
}

_DOMAIN_RE = re.compile(r"^[a-z0-9]+(?:\.[a-z0-9]+)+$")
_CAMEL_RE = re.compile(r"^[A-Z][a-z]{3,}$")
_CAMEL_MIX_RE = re.compile(r"^[A-Z][a-z]+[A-Z][A-Za-z]*$")
_CAMEL2_RE = re.compile(r"^[A-Z]{2}[a-z]{2,}$")


def _is_known_latin(token: str) -> bool:
    """这个拉丁词在已知词表里吗（品牌 / 技术名词 / 缩写）。"""
    low = re.sub(r"[^a-z0-9]", "", (token or "").lower())
    return bool(low) and (low in KNOWN_TERMS or low in ACRONYMS)


def is_keyword_noise(token: str) -> bool:
    """关键词层面的噪声判断：OCR 拉丁碎片 + 没有实义的英文短语。

    "wove Ovorviow"、"Sul GOs" 这类短语整体是 OCR 拼出来的假词组，没有已知词就不该留下。
    """
    t = (token or "").strip()
    if not t:
        return True
    if not re.search(r"[A-Za-z]", t):
        return False                     # 中文词不归这里管
    if is_latin_noise(t):
        return True
    parts = [p for p in t.split() if p]
    if len(parts) > 1:
        return not any(_is_known_latin(p) for p in parts)
    return False


def is_latin_noise(token: str) -> bool:
    """这个拉丁词是不是 OCR 噪声碎片？返回 True 表示应当丢掉。

    典型碎片：Sul / NE / GS / SII / BV / QD / ill ull / My.aree / ull COO
    典型保留：Cloudflare / Webmin / PHP / PPT / HSBC / musicdl / SyncPilot
    """
    t = (token or "").strip().strip(".,;:!?()[]{}\"'`~")
    if not t:
        return True
    if not re.search(r"[A-Za-z]", t):
        return False                     # 中文词不归这里管
    low = re.sub(r"[^a-z0-9]", "", t.lower())
    if not low:
        return True
    if low in KNOWN_TERMS or low in ACRONYMS:
        return False
    parts = [p for p in t.split() if p]
    if len(parts) > 1:
        # 多词短语：有一个词站得住就留，否则整条当碎片
        return not any(not is_latin_noise(p) for p in parts)
    if _DOMAIN_RE.match(t.lower()):
        labels = t.lower().split(".")
        return len(labels[0]) < 3 or len(labels[-1]) < 3
    if any(c.isdigit() for c in t):
        return True                      # 带数字的零碎（X5 / Gl9e / O1）
    if t.isupper():
        return True                      # 全大写碎片：NE / GS / SII / MATTHEW
    if _CAMEL_RE.match(t) or _CAMEL_MIX_RE.match(t) or _CAMEL2_RE.match(t):
        return False                     # Cloudflare / Webmin / SyncPilot / GBweb
    if t.islower():
        return len(t) < 4                 # 3 个字母以内的小写基本都是碎片（sul / oye）
    return True


COMMON_ZH = set(
    "部署 配置 教程 镜像 源码 代码 连接池 容器 集群 报错 异常 排查 优化 性能 数据库 服务器 网络 权限 "
    "证书 日志 监控 告警 网关 代理 缓存 队列 消息 任务 定时 脚本 依赖 版本 升级 回滚 灰度 发布 测试 "
    "单元 接口 请求 响应 参数 变量 内存 磁盘 带宽 负载均衡 反向代理 容器化 编排 拉取 推送 私有库 启动 "
    "停止 重启 安装 卸载 更新 修复 解决方案 环境变量 访问控制 身份认证 资源占用 安全漏洞 依赖冲突 版本冲突 "
    "内存泄漏 进程 线程 协程 异步 同步 缓存穿透 消息丢失 死锁 阻塞 超时 重试 熔断 限流 降级 灰度发布 "
    "健康检查 端口 防火墙 内网 外网 域名 证书链 密钥 账号 密码 令牌 白名单 审计 链路追踪 分布式 微服务 "
    "单体 架构 方案 最佳实践 踩坑 经验 总结 源码管理 仓库 分支 提交 合并 冲突 规范 检查 校验 格式化 "
    "存储 空间 共享 文件夹 容量 群晖 硬盘 阵列 备份 快照 同步 克隆 面板 控制台 状态 正常 已用 "
    "开放 平台 文档 计划 策略 调度 索引 主从 复制 分片 高可用 单机 集群化 故障 恢复 迁移 扩容"
    .split()
)

# 首尾虚词：兜底分词时裁掉，避免"在上部署""的接口"这类碎片
EDGE_CHARS = set("在上了和与或的了吧呢啊呀把被从到对给用以并且但因所以很最更太再又只就都这那其之而且如果虽然然后"
                 "个们地得着过来去让使等一二三四五六七八九十")


def _trim_gram(gram: str) -> str:
    """去掉首尾虚词，避免"在上部署""的接口"这类碎片。"""
    start, end = 0, len(gram)
    while start < end and gram[start] in EDGE_CHARS:
        start += 1
    while end > start and gram[end - 1] in EDGE_CHARS:
        end -= 1
    return gram[start:end]


def _fallback_cn_ngrams(text: str, topn: int = 30) -> list:
    """没有 jieba 时的兜底分词。

    顺序：内置常用词 > 出现两次以上的片段 > 单次出现的片段（优先 2 字，最长的反而是碎片）。
    这样"存储空间"会被拆成"存储""空间"而不是"存储空"，跨截图匹配也更稳。
    """
    zh = "".join(ch for ch in text if ZH_RANGE[0] <= ch <= ZH_RANGE[1])
    if not zh:
        return []
    scored = []
    for word in COMMON_ZH:
        if word in zh:
            scored.append((word, 10000 + len(word)))
    cnt: Counter = Counter()
    for n in (4, 3, 2):
        for i in range(len(zh) - n + 1):
            gram = _trim_gram(zh[i : i + n])
            if len(gram) < 2 or any(c in STOP_ZH for c in gram):
                continue
            cnt[gram] += 1
    for gram, c in cnt.items():
        if c >= 2:
            scored.append((gram, 5000 + c * len(gram)))
        else:
            # 只出现一次的片段：3-4 字更可能是完整词（"局域网" 不是 "局域"）
            scored.append((gram, {2: 1.5, 3: 1.9, 4: 1.7}.get(len(gram), 1.0)))
    scored.sort(key=lambda x: (-x[1], -len(x[0])))
    used = [False] * len(zh)
    out = []
    for gram, sc in scored:
        pos = zh.find(gram)
        while pos >= 0:
            if not any(used[pos : pos + len(gram)]):
                for i in range(pos, pos + len(gram)):
                    used[i] = True
                out.append((gram, sc))
                break
            pos = zh.find(gram, pos + 1)
        if len(out) >= topn:
            break
    return out[:topn]


def _position_weight(text: str, term: str) -> float:
    if not term:
        return 1.0
    idx = text.find(term)
    if idx < 0:
        low = term.lower()
        idx = text.lower().find(low)
    if idx < 0:
        return 0.0
    rel = idx / max(1, len(text))
    return 1.4 - 0.5 * rel


def classify_keyword(term: str, context: str = "") -> str:
    low = term.lower()
    if ERRCODE_RE.match(term):
        return "error_code"
    if re.match(r"^[a-z_]+ --?[a-z]", term) or term.startswith("$") or term.startswith("#"):
        return "command"
    if VERSION_RE.match(term):
        return "version"
    if any(k in low for k in ("error", "exception", "timeout", "refused", "failed", "cannot", "undefined", "unhealthy")):
        return "error_code"
    if low in TECH_HINTS or (term[:1].isupper() and any(c.isupper() for c in term[1:])) or "." in term:
        return "tech"
    if ZH_RANGE[0] <= term[:1] <= ZH_RANGE[1]:
        return "concept"
    return "term"


def extract_keywords(text: str, topn: int = 16, noisy: bool = False, subjects=None) -> list:
    """抽取关键词。

    noisy=True 表示文本来自 OCR（含识别噪声），此时会丢掉 "Sul"/"NE" 这类拉丁碎片；
    用户手打的文字不要传 noisy，保留原样。

    subjects：已经识别好的主体词（片名 / 产品名 / 专名），给它们最高权重，
    并跳过"分词碎片"过滤——「流浪地球2」被 jieba 切成 流浪/地球/2 是正常的，
    它是一个完整的片名，不该当成碎片丢掉。
    """
    text = normalize(text or "")
    if not text.strip():
        return []
    # 检索对象 ≠ 意图动作：先把"怎么安装/使用/在线观看"这类尾巴摘掉再分词，
    # 否则 jieba 会把它们切成"库怎""线观"这种碎片混进关键词。
    scan = content_mod.INTENT_TAIL_RE.sub(" ", text)
    if not scan.strip():
        scan = text
    scores: dict = {}
    display: dict = {}

    tokens = _en_tokens(scan)
    if noisy:
        tokens = [t for t in tokens if not is_latin_noise(t)]
    freq = Counter(t.lower() for t in tokens)
    if freq:
        top = max(freq.values())
        for tok in tokens:
            low = tok.lower()
            display.setdefault(low, tok)
        for tok, c in freq.items():
            base = 2.2 * (c / top)
            if tok in GENERIC_EN:
                base *= 0.28
            elif tok in WEAK_EN:
                base *= 0.45
            elif tok in TECH_HINTS:
                base *= 1.55
            elif _is_techy(display.get(tok, tok)):
                base *= 1.3
            scores[display.get(tok, tok)] = scores.get(display.get(tok, tok), 0.0) + base

    # 英文短语（docker compose / bad gateway / connection refused）
    for segment in SPLIT_RE.split(scan):
        toks = re.findall(r"[A-Za-z][A-Za-z0-9+#._-]{1,31}", segment)
        if noisy:
            # 噪声模式：短语里必须含有已知词，否则 "Sul GOs"、"wove Ovorviow" 这种会混进来
            toks = [t for t in toks if not is_latin_noise(t)]
            known_parts = [t for t in toks if _is_known_latin(t)]
            toks = known_parts
        for n in (2, 3):
            for i in range(len(toks) - n + 1):
                span = toks[i : i + n]
                lows = [t.lower() for t in span]
                if any(l in GENERIC_EN or l in STOP_EN for l in lows):
                    continue
                if len(set(lows)) != len(lows):
                    continue
                if n == 3 and not any(_is_techy(t) for t in span):
                    # 三词短语只在包含技术名词时保留，避免 "Gateway upstream prematurely" 这类碎片
                    continue
                phrase = " ".join(span)
                scores[phrase] = scores.get(phrase, 0.0) + 1.45

    has_zh = any(ZH_RANGE[0] <= ch <= ZH_RANGE[1] for ch in text)
    jieba_pair = _ensure_jieba() if has_zh else False
    if jieba_pair:
        jieba, jieba_analyse = jieba_pair
        try:
            for word, weight in jieba_analyse.extract_tags(scan, topK=80, withWeight=True):
                if not word or not word.strip():
                    continue
                w = float(weight)
                if w <= 0.5:
                    continue
                if word.isascii():
                    # 英文词跟中文一个量级：SyncPilot / requests 这类专名
                    # 原来被压到 0.35 系数，直接被中文泛词淹掉
                    scores[word] = scores.get(word, 0.0) + 1.7 * min(w, 3.0)
                else:
                    scores[word] = scores.get(word, 0.0) + 3.0 * min(w, 8.0)
        except Exception:
            pass
        try:
            import jieba.posseg as pseg

            for pair in pseg.cut(scan):  # noqa: F821
                word, flag = pair.word, pair.flag
                if len(word) < 2 or word.lower() in STOP_EN or word in STOP_ZH:
                    continue
                if word.isascii():
                    continue
                if flag in ("n", "nz", "vn", "j", "l", "s", "ns", "nt"):
                    scores[word] = scores.get(word, 0.0) + 1.2
        except Exception:
            pass
    else:
        # 兜底分词（轻量模式）：原始权重跨度很大（内置常用词 10000+，n-gram 1~n），
        # 直接用会让"部署/教程"这类泛用中文词压过 Docker / FastAPI 等技术实体，
        # 这里压到与英文通道可比的量级，让中英混排文本的技术词也能排上来。
        for gram, sc in _fallback_cn_ngrams(scan):
            if sc >= 10000:
                base = 2.6 + 0.10 * len(gram)
            else:
                base = 0.9 * math.log1p(sc)
            scores[gram] = scores.get(gram, 0.0) + base

    for m in re.finditer(r"[\u201c\u2018\"']([^\u201d\u2019\"']{2,30})[\u201d\u2019\"']", text):
        phrase = m.group(1).strip()
        low = phrase.lower()
        if len(phrase) >= 3 and low not in STOP_EN and low not in GENERIC_EN:
            scores[phrase] = scores.get(phrase, 0.0) + 2.6

    for m in re.finditer(r"(?:^|\n)\s*[$#>]\s*([\w./-]{2,40})", text):
        scores[m.group(1)] = scores.get(m.group(1), 0.0) + 2.0

    # 泛词 / 动词：只当意图信号，不许跟主体词抢检索位
    for term in list(scores.keys()):
        if is_generic_word(term):
            scores[term] *= 0.22

    # 主体词（片名 / 产品名 / 专名）：直接顶到最高分
    subject_words = set()
    for s in subjects or []:
        w = str((s.get("word") if isinstance(s, dict) else s) or "").strip()
        if not w:
            continue
        subject_words.add(w.lower())
    if subject_words:
        top = max(scores.values()) if scores else 1.0
        for s in subjects or []:
            w = str((s.get("word") if isinstance(s, dict) else s) or "").strip()
            if not w:
                continue
            scores[w] = max(scores.get(w, 0.0), top * 1.35)

    for term in list(scores.keys()):
        scores[term] *= 0.75 + 0.45 * _position_weight(text, term)

    cleaned = []
    seen_lower = {}
    for term, sc in scores.items():
        t = term.strip()
        if not t or len(t) < 2:
            continue
        if t.lower() in STOP_EN or t in STOP_ZH or t.isdigit():
            continue
        if re.search(r"\d{4,}", t):
            # 连续 4 位以上数字基本是 OCR 噪声
            continue
        if OCR_NOISE_RE.match(t):
            continue
        if content_mod.is_generic_fragment(t):
            # 泛词被切碎的碎片（"线观""装在"）：留着只会污染关键词
            continue
        if t in content_mod.UI_NOISE_ZH:
            # App 界面词（热点/直播/商城/全屏…）：出现再多也不是内容
            continue
        if noisy and content_mod.contains_ui_noise(t):
            # OCR 把界面词切碎了："全屏观""款免费""人观点" 这类碎片
            continue
        if noisy and is_latin_noise(t):
            continue
        low = t.lower()
        if low in seen_lower:
            continue
        if ZH_RANGE[0] <= t[:1] <= ZH_RANGE[1] and len(t) > 2 and low not in subject_words:
            # 分词碎片检测："找排查方" / "启动报" 这类切碎的候选直接丢弃
            # （主体词除外：「流浪地球2」被切成 流浪/地球/2 是正常的）
            jieba_pair = _ensure_jieba()
            if jieba_pair:
                try:
                    pieces = [p for p in jieba_pair[0].lcut(t) if p.strip()]
                    if pieces and len(pieces[-1]) == 1:
                        continue
                except Exception:
                    pass
        seen_lower[low] = t
        if t.startswith("/") or chr(92) in t:
            # 文件路径权重压低，但仍保留（有时它就是关键线索）
            sc *= 0.3
        elif CODE_FILE_RE.search(t):
            sc *= 0.4
        cleaned.append((t, sc))

    cleaned.sort(key=lambda x: (-x[1], -len(x[0])))
    kept = []
    phrase_count = 0
    for term, sc in cleaned:
        if any(term != other and term.lower() in other.lower() for other, _ in kept):
            continue
        if " " in term:
            phrase_count += 1
            if phrase_count > 4:
                # 短语最多保留 4 条，避免 "Gateway upstream" 这类碎片占位
                continue
        kept.append((term, sc))
        if len(kept) >= topn * 2:
            break

    kept = kept[:topn]
    if not kept:
        return []

    # 短语已经包含的单词，若分数更低则去掉（例如 "Bad Gateway" 出现时不再单独给 "Bad"）
    pruned = []
    for term, sc in kept:
        redundant = False
        for other, osc in kept:
            if other != term and len(other) > len(term) and term.lower() in other.lower() and osc >= sc:
                redundant = True
                break
        if not redundant:
            pruned.append((term, sc))
    kept = pruned or kept
    top = kept[0][1] or 1.0
    top = kept[0][1] or 1.0
    out = []
    for term, sc in kept:
        out.append(
            {
                "word": term,
                "score": round(sc / top, 4),
                "weight": round(sc, 4),
                "type": classify_keyword(term),
                "count": freq.get(term.lower(), 0),
            }
        )
    return out


QUERY_MODIFIERS = {
    "deployment": ["部署 教程", "install deploy guide"],
    "source": ["源码 github", "source code implementation"],
    "tutorial": ["教程 入门", "tutorial getting started"],
    "troubleshoot": ["报错 解决", "error how to fix"],
    "download": ["下载 安装包", "download release"],
    "comparison": ["对比 选型", "alternatives vs"],
    "api": ["api 文档 示例", "api documentation example"],
    "job": ["教程", "入门"],
    "media": ["在线观看 完整版", "下载 资源"],
    "resource": ["下载 资源", "在线观看"],
    "bank": ["官方 网点", "banking official site"],
    "life": ["攻略 实用", "guide tips"],
}
DEFAULT_MODIFIERS = ["教程 入门", "github 源码"]


def suggest_queries(keywords: list, intents: list, extra: list = None) -> list:
    mods = []
    for it in intents or []:
        mods.extend(QUERY_MODIFIERS.get(it, []))
    if not mods:
        mods = DEFAULT_MODIFIERS
    mods = mods[:2]
    words = []
    for k in keywords or []:
        words.append(k["word"] if isinstance(k, dict) else str(k))
    out = []
    for w in words[:6]:
        out.append(w)
        for m in mods:
            head = m.split()[0].lower() if m else ""
            if head and head == w.lower():
                continue
            out.append(w + " " + m)
    for e in extra or []:
        out.append(e)
    seen, uniq = set(), []
    for q in out:
        q = (q or "").strip()
        if q and q.lower() not in seen:
            seen.add(q.lower())
            uniq.append(q)
    return uniq[:40]
