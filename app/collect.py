"""Collection orchestration: plan queries, run providers in parallel, rank and package."""
from __future__ import annotations

import concurrent.futures as cf
import re
from urllib.parse import urlparse

from app.classify import TYPE_LABELS, classify, dedupe, score_hit
from app.config import get_settings
from app.providers import PROVIDERS
from app.providers.github import latest_release

RAW_PREFIX_RE = re.compile(r"^@([A-Za-z0-9_]+)\s+(.*)$")

# 安装命令的中文说明：告诉用户每条命令到底在干什么
TOOL_DESC = {
    "docker": "容器运行时：把应用和依赖打包成镜像，一致地跑在任意机器上",
    "node": "Node.js 运行时：跑 JavaScript / TypeScript 服务端和前端构建",
    "nodejs": "Node.js 运行时：跑 JavaScript / TypeScript 服务端和前端构建",
    "python": "Python 解释器：跑后端脚本、数据处理与 AI 应用",
    "ffmpeg": "音视频处理工具：转码、剪辑、抽帧、混流",
    "git": "版本控制工具：拉代码、看历史、回滚",
    "redis": "内存数据库：做缓存、队列、限流计数",
    "mysql": "关系型数据库：存业务数据",
    "postgresql": "关系型数据库：存业务数据，生态更完整",
    "nginx": "反向代理与静态服务器：域名入口、负载均衡、托管前端",
    "mongodb": "文档数据库：存半结构化文档",
    "java": "Java 运行时：跑 Spring Boot 等后端服务",
    "go": "Go 工具链：编译与运行 Go 程序",
    "rust": "Rust 工具链：编译与运行 Rust 程序",
    "jq": "命令行 JSON 处理器：管道里过滤和格式化 JSON",
    "curl": "命令行下载工具：发 HTTP 请求、下载文件",
    "wget": "命令行下载工具：下载文件",
    "sqlite": "嵌入式数据库：单文件存储，无需单独部署",
    "kubernetes": "容器编排：自动调度、扩缩容、自愈容器",
    "terraform": "基础设施即代码：声明式管理云资源和 K8s 资源",
    "vscode": "代码编辑器：写代码、装插件、调试",
    "postman": "API 调试工具：发请求、调接口、写用例",
    "obsidian": "本地 Markdown 笔记软件：知识库管理",
    "typora": "Markdown 编辑器：写文档",
    "vs": "代码编辑器：写代码、装插件、调试",
}

CMD_RULES = [
    (r"^npm install -g\s+(.+)$", "全局安装 npm 包「{0}」，装完命令行可以直接调用"),
    (r"^npm (?:i|install|add)\s+(.+)$", "把 npm 包「{0}」装进当前项目（Node.js 生态）"),
    (r"^pnpm add\s+(.+)$", "用 pnpm 把「{0}」加进当前项目"),
    (r"^yarn add\s+(.+)$", "用 yarn 把「{0}」加进当前项目"),
    (r"^uv pip install\s+(.+)$", "用 uv（更快）安装 Python 包「{0}」"),
    (r"^pip3? install\s+(.+)$", "用 pip 安装 Python 包「{0}」"),
    (r"^poetry add\s+(.+)$", "用 Poetry 把「{0}」加进项目依赖"),
    (r"^pipx install\s+(.+)$", "用 pipx 把「{0}」装成独立的命令行工具"),
    (r"^cargo install\s+(.+)$", "用 Cargo 编译安装 Rust 程序「{0}」"),
    (r"^go install\s+(.+)$", "用 Go 安装命令行工具「{0}」"),
    (r"^brew install --cask\s+(.+)$", "用 Homebrew 安装 macOS 图形应用「{0}」"),
    (r"^brew install\s+(.+)$", "用 Homebrew 安装「{0}」（macOS / Linuxbrew）"),
    (r"^apt(?:-get)? install\s+(.+)$", "用 apt 安装系统包「{0}」（Debian/Ubuntu，需要 root）"),
    (r"^(?:yum|dnf) install\s+(.+)$", "用 yum/dnf 安装系统包「{0}」（需要 root）"),
    (r"^apk add\s+(.+)$", "用 apk 安装「{0}」（Alpine）"),
    (r"^winget install\s+(.+)$", "用 winget 安装「{0}」（Windows）"),
    (r"^choco install\s+(.+)$", "用 Chocolatey 安装「{0}」（Windows）"),
    (r"^nvm install\s+(.+)$", "用 nvm 装上 Node.js {0} 并切换过去"),
    (r"^uv python install\s+(.+)$", "用 uv 安装 Python {0}（自带多版本管理）"),
    (r"^docker pull\s+(.+)$", "从镜像仓库拉取镜像「{0}」到本地，之后就能 docker run"),
    (r"^docker push\s+(.+)$", "把本地镜像「{0}」推送到镜像仓库"),
    (r"^docker compose up(.+)$", "用 compose 把整套服务拉起来{0}（依赖都在同一个网络里互相直连）"),
    (r"^docker-compose up(.+)$", "用 compose 把整套服务拉起来{0}"),
    (r"^docker run\s+(.+)$", "启动一个容器跑「{0}」"),
    (r"^docker build\s+(.+)$", "把代码构建成镜像{0}"),
    (r"^git clone\s+(.+)$", "把源码仓库「{0}」克隆到本地"),
    (r"^git checkout\s+(.+)$", "切换到分支或提交 {0}"),
    (r"^helm install\s+(.+)$", "用 Helm 把 chart「{0}」装进 K8s 集群"),
    (r"^kubectl apply\s+(.+)$", "把 K8s 清单 {0} 应用到集群"),
    (r"^terraform init", "初始化 Terraform，下载对应云厂商的 provider 插件"),
    (r"^curl .*\|\s*(?:ba)?sh", "官方一键安装脚本（联网直接执行）"),
    (r"^wget\s+(.+)$", "下载「{0}」"),
    (r"^python3? -m venv\s+(.+)$", "创建 Python 虚拟环境 {0}，把依赖隔离开"),
    (r"^source\s+(.+)$", "激活虚拟环境 {0}，之后的 python/pip 只影响这个环境"),
    (r"^chmod\s+(?:\+x\s+)?(.+)$", "给「{0}」加上可执行权限"),
    (r"^make$", "执行 Makefile 的默认目标，编译项目"),
    (r"^make\s+(.+)$", "编译：make {0}"),
    (r"^psql\b", "连上 PostgreSQL 进命令行"),
    (r"^mysql\b", "连上 MySQL 进命令行"),
    (r"^systemctl\s+(.+)$", "systemctl {0}（服务启停与状态）"),
    (r"^export\s+(.+)$", "设置环境变量 {0}，让后面的命令找得到"),
    (r"^cd\s+(.+)$", "切换到目录 {0}"),
    (r"^mkdir\s+(.+)$", "新建目录 {0}"),
    (r"^rm\s+(.+)$", "删除 {0}（不可恢复，慎用）"),
    (r"^tar\s+(.+)$", "打包或解包 {0}"),
    (r"^unzip\s+(.+)$", "解压 zip 包 {0}"),
]


def explain_command(cmd: str, title: str = "", source: str = "") -> str:
    """给一条安装/获取命令生成中文说明。"""
    c = (cmd or "").strip()
    base = ""
    for pat, tpl in CMD_RULES:
        m = re.match(pat, c)
        if m:
            try:
                base = tpl.format(*[g if g is not None else "" for g in m.groups()])
            except Exception:
                base = tpl
            break
    if source == "system" and title:
        desc = TOOL_DESC.get((title or "").lower())
        if desc:
            base = (base + "。" + desc).strip("。")
    if not base:
        base = "获取并安装「%s」" % ((title or c).strip()[:40])
    if "| sh" in c or "| bash" in c or "|sh" in c:
        base += "。⚠️ 联网脚本直接执行，来源不明前先看一眼脚本内容"
    return base

TOOL_INSTALLERS = {
    "docker": [
        "curl -fsSL https://get.docker.com | sh",
        "brew install --cask docker",
        "winget install Docker.DockerDesktop",
    ],
    "node": ["nvm install 22", "brew install node", "apt install nodejs npm"],
    "nodejs": ["nvm install 22", "brew install node", "apt install nodejs npm"],
    "python": ["uv python install 3.12", "brew install python@3.12", "apt install python3 python3-pip"],
    "ffmpeg": ["brew install ffmpeg", "apt install ffmpeg", "winget install Gyan.FFmpeg"],
    "git": ["apt install git", "brew install git"],
    "redis": ["docker pull redis:7", "apt install redis-server", "brew install redis"],
    "mysql": ["docker pull mysql:8", "apt install mysql-server", "brew install mysql"],
    "postgresql": ["docker pull postgres:16", "apt install postgresql", "brew install postgresql"],
    "nginx": ["docker pull nginx:alpine", "apt install nginx", "brew install nginx"],
    "mongodb": ["docker pull mongo:7", "brew install mongodb-community"],
    "java": ["apt install openjdk-17-jdk", "brew install openjdk@17"],
    "go": ["brew install go", "apt install golang-go"],
    "rust": ["curl --proto =https --tlsv1.2 -sSf https://sh.rustup.rs | sh"],
    "jq": ["apt install jq", "brew install jq"],
    "curl": ["apt install curl", "brew install curl"],
    "wget": ["apt install wget", "brew install wget"],
    "sqlite": ["apt install sqlite3", "brew install sqlite"],
    "kubernetes": ["brew install kubectl", "apt install kubernetes-client"],
    "terraform": ["brew install terraform", "apt install terraform"],
    "vscode": ["winget install Microsoft.VisualStudioCode", "brew install --cask visual-studio-code"],
    "postman": ["winget install Postman.Postman", "brew install --cask postman"],
    "obsidian": ["brew install --cask obsidian", "winget install Obsidian.Obsidian"],
    "typora": ["brew install --cask typora"],
    "vs": [],
}


def parse_custom_inputs(text: str):
    """Split user free-text into extra keywords, raw queries and provider-pinned queries."""
    extra_keywords, raw_queries, forced = [], [], {}
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = RAW_PREFIX_RE.match(line)
        if m:
            pid = m.group(1).lower().strip()
            q = m.group(2).strip()
            if pid in PROVIDERS and q:
                forced.setdefault(pid, []).append(q)
                continue
        if " " in line or ":" in line:
            raw_queries.append(line)
        else:
            extra_keywords.append(line)
    return extra_keywords, raw_queries, forced


def _mods(intents: list) -> list:
    from app.keywords import DEFAULT_MODIFIERS, QUERY_MODIFIERS

    mods = []
    for it in intents or []:
        mods.extend(QUERY_MODIFIERS.get(it, []))
    if not mods:
        mods = DEFAULT_MODIFIERS
    seen, out = set(), []
    for m in mods:
        if m not in seen:
            seen.add(m)
            out.append(m)
    return out[:2]


# 影视 / 资源类调查：只查网页类渠道，软件源（GitHub/npm/PyPI…）跟找片源毫无关系
MEDIA_SOURCES = ("media", "bing", "cnweb", "bilibili")

# 主体角色：这些词才是"用户真正要找的东西"
SUBJECT_ROLES = ("work", "subject", "user", "channel", "series", "episode")

# 影视 / 资源意图要屏蔽的渠道：软件源、代码社区跟找片源没关系
MEDIA_BLOCK_SOURCES = (
    "npm", "pypi", "dockerhub", "github", "gitee", "juejin", "csdn", "huggingface",
    "pojie", "right", "chinadsl", "stackoverflow", "hackernews", "znds",
)
# 银行 / 岗位 / 生活类：软件包和镜像仓库没有意义
NO_PACKAGE_SOURCES = ("npm", "pypi", "dockerhub")
# 银行 / 生活类：代码仓库和模型站只会搜出同名项目（bochk-monitor 这类），也挡掉
BANK_BLOCK_SOURCES = ("github", "gitee", "huggingface")
# 软件 / 技术类：影视站和智能电视论坛无关
TECH_BLOCK_SOURCES = ("media", "znds")
# 这些意图不给安装命令
NO_INSTALL_INTENTS = ("media", "resource", "bank", "job", "life")

# 默认展示最相关的这么多条，其余折叠在"更多结果"里
DISPLAY_LIMIT = 30


def allowed_sources(sources: list, intents: list) -> list:
    """按意图筛渠道：影视类只查影视渠道，技术类躲开影视站，银行/岗位/生活类不查包仓库。"""
    intents = list(intents or [])
    out = [s for s in (sources or []) if s]
    if any(i in ("media", "resource") for i in intents):
        out = [s for s in out if s not in MEDIA_BLOCK_SOURCES]
        if not out:
            out = [s for s in MEDIA_SOURCES if s in PROVIDERS]
    else:
        out = [s for s in out if s not in TECH_BLOCK_SOURCES]
    if any(i in ("bank", "job", "life") for i in intents):
        out = [s for s in out if s not in NO_PACKAGE_SOURCES]
    if any(i in ("bank", "life") for i in intents):
        out = [s for s in out if s not in BANK_BLOCK_SOURCES]
    return out


def _media_queries(keywords: list) -> list:
    """按主体（片名 / 账号 / 系列）拼出"哪里能看、哪里能下"的检索式。"""
    roles = {}
    for k in keywords or []:
        if not isinstance(k, dict):
            continue
        role = (k.get("role") or "").strip()
        word = (k.get("word") or "").strip()
        if role and word and role not in roles:
            roles[role] = word
    work = roles.get("work") or roles.get("user") or ""
    channel = roles.get("channel") or ""
    series = roles.get("series") or ""
    genre = roles.get("genre") or ""
    base = (work + " " + genre).strip() if work else ""
    out = []
    if base:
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
    return uniq


def build_plan(keywords: list, raw_queries: list, forced: dict, sources: list, intents: list) -> list:
    plan = []
    mods = _mods(intents)
    is_media = any(i in ("media", "resource") for i in (intents or []))
    media_qs = _media_queries(keywords) if is_media else []
    # 关键词分三类：主体词（片名/产品名/专名）、普通词、意图词（泛词）。
    # 意图词只当信号，绝不单独拿去检索——"流浪/地球/在线"就是这么把片名搜没的。
    subject_words, plain_words, context_words = [], [], []
    for k in keywords or []:
        w = (k.get("word") if isinstance(k, dict) else str(k) or "").strip()
        if not w:
            continue
        role = (k.get("role") or "").strip() if isinstance(k, dict) else ""
        if role == "intent":
            continue
        if role == "context":
            if w not in context_words:
                context_words.append(w)
            continue
        bucket = subject_words if role in SUBJECT_ROLES else plain_words
        if w not in bucket:
            bucket.append(w)
    words = subject_words or plain_words
    # 主体 + 语境（requests + python）优先，命中更准
    combos = []
    if subject_words and context_words:
        for s in subject_words[:2]:
            for c in context_words[:1]:
                combos.append(s + " " + c)
    for pid in sources or []:
        p = PROVIDERS.get(pid)
        if not p:
            continue
        cap = p.max_queries
        qs = []
        if "keyword" in p.supports:
            qs.extend((w, "subject") for w in words[:cap])
        if "query" in p.supports:
            if media_qs:
                qs.extend((q, "subject") for q in media_qs)
            else:
                for c in combos:
                    qs.append((c, "subject"))
                for w in words[:3]:
                    for m in mods:
                        qs.append((f"{w} {m}", "subject"))
            qs.extend((q, "subject") for q in raw_queries)
        qs.extend((q, "subject") for q in forced.get(pid, []))
        seen = set()
        for q, kind in qs:
            q = (q or "").strip()
            if not q or q in seen:
                continue
            seen.add(q)
            plan.append({"provider": pid, "query": q, "kind": kind})
            if len([x for x in plan if x["provider"] == pid]) >= cap + len(forced.get(pid, [])):
                break
    return plan


def _detect_ambiguity(hits: list, subject_kws: list) -> list:
    """主体词命中了几个不同的项目？

    「SyncPilot」这种词有好几个同名项目（不同仓库、不同站点），
    报告里要提醒一句"请确认是哪一个"，别让人以为平台认错了。
    """
    out = []
    for k in subject_kws or []:
        word = str(k.get("word") if isinstance(k, dict) else k or "").strip()
        if not word:
            continue
        targets = set()
        for h in hits or []:
            matched = [str(m).lower() for m in (h.get("subject_matched") or [])]
            if word.lower() not in matched:
                continue
            url = h.get("url") or ""
            try:
                p = urlparse(url)
                host = (p.netloc or "").lower()
                segs = [s for s in (p.path or "").split("/") if s]
                code_host = host in ("github.com", "gitee.com", "gitlab.com", "bitbucket.org")
                ident = ""
                for s in segs:
                    low = s.lower()
                    if not low.startswith(word.lower()):
                        continue
                    rest = re.sub(r"[^a-z0-9]", "", low[len(word.lower()):])
                    # 名字基本就是这个词的才算同名项目：
                    # 代码站上的 syncpilot / syncpilot-site 算，
                    # 页面 URL 里的 hsbc-usa-account-guide 不算
                    if rest and not (code_host and len(rest) <= 12):
                        continue
                    ident = host + "/" + s
                    break
                if not ident:
                    # 只是正文里提到主体词，不是"同名项目"，不算
                    continue
                targets.add(ident)
            except Exception:
                continue
        if len(targets) >= 3:
            out.append({"word": word, "targets": len(targets)})
    return out


def _run_one(pid: str, query: str, limit: int, kind: str = "subject"):
    p = PROVIDERS[pid]
    try:
        hits = p.search(query, limit=limit)
        out = []
        for h in hits:
            d = h.to_dict()
            d["query"] = query          # 溯源：这条结果是哪个查询词搜出来的
            d["query_kind"] = kind
            out.append(d)
        return pid, query, out, ""
    except Exception as exc:
        return pid, query, [], f"{type(exc).__name__}: {exc}"


def run_collection(
    task_id: str = "",
    keywords: list = None,
    custom_text: str = "",
    sources: list = None,
    intents: list = None,
    title: str = "",
    on_progress=None,
    workers: int = None,
) -> dict:
    from app.store import update_task

    settings = get_settings()
    per_source_limit = int(settings.get("per_source_limit") or 8)
    total_limit = int(settings.get("result_limit") or 120)
    max_kw = int(settings.get("max_keywords") or 12)

    extra_kw, raw_queries, forced = parse_custom_inputs(custom_text)
    kws = list(keywords or [])[:max_kw]
    for ek in extra_kw:
        if ek and not any((k.get("word") if isinstance(k, dict) else k) == ek for k in kws):
            kws.append({"word": ek, "score": 0.8, "type": "term", "weight": 0, "count": 0})
    kws = kws[: max_kw + 4]

    enabled = [s for s in (sources or []) if s in PROVIDERS]
    if not enabled:
        if any(i in ("media", "resource") for i in (intents or [])):
            # 影视 / 资源类：默认只查网页类渠道，别把一堆软件源混进来
            enabled = [s for s in MEDIA_SOURCES if s in PROVIDERS]
        else:
            enabled = list(PROVIDERS.keys())
    # 渠道按意图筛：影视类挡软件源，技术类挡影视站，银行/岗位/生活类挡包仓库
    enabled = allowed_sources(enabled, intents)
    plan = build_plan(kws, raw_queries, forced, enabled, intents)

    hits, errors, counts = [], {}, {}
    done = 0
    total = max(1, len(plan))
    if task_id:
        update_task(task_id, status="running", progress=2, stage=f"准备 {total} 个检索任务")
    from app.config import MAX_WORKERS

    pool_size = max(1, min(int(workers or MAX_WORKERS), MAX_WORKERS))
    with cf.ThreadPoolExecutor(max_workers=pool_size) as ex:
        futures = {
            ex.submit(_run_one, item["provider"], item["query"], per_source_limit, item.get("kind", "subject")): item
            for item in plan
        }
        for fut in cf.as_completed(futures):
            item = futures[fut]
            try:
                pid, query, hs, err = fut.result()
            except Exception as exc:  # pragma: no cover
                pid, query, hs, err = item["provider"], item["query"], [], str(exc)
            done += 1
            counts[pid] = counts.get(pid, 0) + len(hs)
            if err:
                errors.setdefault(pid, err)
            hits.extend(hs)
            if task_id and (done % 4 == 0 or done == total):
                update_task(
                    task_id,
                    progress=min(96, int(8 + 84 * done / total)),
                    stage=f"检索中 {done}/{total}",
                )
            if on_progress:
                try:
                    on_progress(min(96, int(8 + 84 * done / total)), f"检索中 {done}/{total}")
                except Exception:
                    pass
        if on_progress:
            try:
                on_progress(100, "检索完成")
            except Exception:
                pass

    for h in hits:
        h["type"] = classify(h, intents)
        h["type_label"] = TYPE_LABELS.get(h["type"], "其他")
    for h in hits:
        w = PROVIDERS[h["source"]].weight if h.get("source") in PROVIDERS else 1.0
        score_hit(h, kws, intents, w)
    hits.sort(key=lambda x: -(x.get("score") or 0))
    raw_hits = list(hits)
    # 相关性门槛：主体词一个都没命中的结果直接丢弃，不硬凑条数。
    # 结果太少时留几条命中泛词的兜底，别让报告空掉。
    subject_kws = [k for k in kws if (k.get("role") or "") in SUBJECT_ROLES]
    strong_count = 0
    if subject_kws:
        strong = [h for h in hits if h.get("subject_matched")]
        weak = [h for h in hits if not h.get("subject_matched") and h.get("matched")]
        strong_count = len(strong)
        if len(strong) >= 5:
            hits = strong
        else:
            hits = strong + weak[:5]
    hits = dedupe(hits)[:total_limit]
    for h in hits:
        h["type_label"] = TYPE_LABELS.get(h.get("type"), "其他")
    # 这些意图不装软件：单条结果上的安装信息也一并抹掉
    if any(i in NO_INSTALL_INTENTS for i in (intents or [])):
        for h in hits:
            meta = h.get("meta")
            if isinstance(meta, dict) and meta.get("install"):
                meta = dict(meta)
                meta.pop("install", None)
                h["meta"] = meta
    # 渠道数按"真的出了结果"的渠道算（原来把没命中的渠道也数进去）
    kept_counts = {}
    for h in hits:
        pid = h.get("source") or ""
        kept_counts[pid] = kept_counts.get(pid, 0) + 1
    ambiguity = _detect_ambiguity(hits, subject_kws)

    groups = {}
    for h in hits:
        groups.setdefault(h.get("type") or "other", []).append(h)
    ordered_groups = {
        k: groups[k]
        for k in ("resource", "deployment", "tutorial", "source_code", "software", "package", "model", "video", "discussion", "docs", "web", "other")
        if k in groups
    }

    software = _build_software(raw_hits, kws, intents)

    result = {
        "hits": hits,
        "groups": ordered_groups,
        "software": software,
        "display_limit": DISPLAY_LIMIT,
        "ambiguous": ambiguity,
        "stats": {
            "requests": total,
            "raw_hits": len(raw_hits),
            "kept_hits": len(hits),
            "strong_hits": strong_count,
            "per_source": kept_counts,
            "raw_per_source": counts,
            "errors": errors,
            "sources": enabled,
        },
        "queries": [p["query"] for p in plan],
    }
    if task_id:
        update_task(task_id, status="done", progress=100, stage="完成", result=result)
    return result


def _build_software(hits: list, keywords: list, intents: list = None) -> dict:
    # 影视 / 资源 / 银行 / 岗位 / 生活类：不装软件，也不给安装命令
    if any(i in NO_INSTALL_INTENTS for i in (intents or [])):
        return {"installs": [], "downloads": [], "packages": []}
    installs = []
    downloads = []
    packages = []
    seen_cmd = set()
    for h in hits:
        meta = h.get("meta") or {}
        cmd = meta.get("install")
        if cmd and cmd not in seen_cmd:
            seen_cmd.add(cmd)
            installs.append(
                {
                    "command": cmd,
                    "title": h.get("title"),
                    "url": h.get("url"),
                    "source": h.get("source"),
                    "type": "registry",
                    "note": explain_command(cmd, h.get("title") or "", h.get("source") or ""),
                }
            )
        if h.get("source") in ("npm", "pypi"):
            packages.append(
                {
                    "name": h.get("title"),
                    "url": h.get("url"),
                    "source": h.get("source"),
                    "install": meta.get("install", ""),
                    "version": meta.get("version", ""),
                    "downloads": meta.get("downloads", 0),
                    "license": meta.get("license", ""),
                }
            )
    words = [((k.get("word") if isinstance(k, dict) else str(k)).lower()) for k in keywords]

    # 只保留与关键词真正相关的镜像/包，避免搜出同名的无关仓库
    def _related(name: str) -> bool:
        low = (name or "").lower()
        if not low:
            return False
        for w in words:
            w = re.sub(r"[^a-z0-9]", "", w)
            if len(w) < 3:
                continue
            if w in re.sub(r"[^a-z0-9]", "", low):
                return True
        return False

    installs = [i for i in installs if i.get("source") != "dockerhub" or _related(i.get("title") or "")]

    for tool, cmds in TOOL_INSTALLERS.items():
        if not cmds:
            continue
        if any(w == tool or (len(w) > 3 and w in tool) or (len(tool) > 3 and tool in w) for w in words):
            for c in cmds:
                if c not in seen_cmd:
                    seen_cmd.add(c)
                    installs.append({
                        "command": c,
                        "title": tool,
                        "url": "",
                        "source": "system",
                        "type": "system",
                        "note": explain_command(c, tool, "system"),
                    })
    seen_repos = set()
    for h in hits:
        if h.get("source") != "github":
            continue
        full = (h.get("title") or "").strip()
        if "/" not in full or full.lower() in seen_repos:
            continue
        seen_repos.add(full.lower())
        rel = latest_release(full)
        if not rel:
            continue
        assets = list(rel.get("assets") or [])
        tag = rel.get("tag") or ""
        if tag:
            assets.append(
                {
                    "name": "source-" + tag + ".zip",
                    "url": f"https://github.com/{full}/archive/refs/tags/{tag}.zip",
                    "size": 0,
                    "downloads": 0,
                }
            )
        downloads.append(
            {
                "repo": full,
                "tag": tag,
                "url": rel.get("url"),
                "published": rel.get("published"),
                "assets": assets,
                "install": f"git clone {rel.get('url') or ''}",
                "note": "克隆源码仓库，拿到代码后按 README 里的步骤编译或安装",
            }
        )
        if len(downloads) >= 5:
            break
    return {
        "installs": installs[:24],
        "downloads": downloads,
        "packages": packages[:16],
    }