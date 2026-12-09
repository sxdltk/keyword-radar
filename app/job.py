"""岗位 JD 识别与评估。

把一张招聘截图变成一份「这个岗位怎么样 + 我要准备什么 + 我要学什么」的评估，
而不是去 GitHub/npm 搜包、生成安装命令。

对外接口：
    detect(text)            -> dict | None   判断这段文字是不是招聘 JD
    parse(text)             -> dict           拆出岗位画像 / 职责 / 要求 / 福利
    assess(parsed)          -> dict           岗位评价（门��、强度、成长性、风险点）
    learning_plan(parsed)   -> list           学习路线：知识条目 + 为什么 + 检索词
    preparation(parsed)     -> dict           准备清单（材料 / 经历 / 作品集 / 自查）
    build_digest(ev, ...)   -> (markdown, summary)
"""
from __future__ import annotations

import re

# ---------------------------------------------------------------- 识别

STRONG_MARKERS = (
    "岗位职能", "岗位职责", "工作职责", "职位描述", "岗位描述", "任职要求", "岗位要求",
    "任职资格", "任职能力", "招聘岗位", "招聘启事", "岗位福利", "公司福利", "福利待遇",
    "薪资待遇", "工资待遇", "薪酬待遇", "投递简历", "简历投递", "投递方式", "应聘方式",
    "岗位需求", "人员需求", "岗位职责要求", "我们正在招聘", "诚聘", "急聘",
)

SOFT_MARKERS = (
    "岗位职责", "工作内容", "任职要求", "岗位要求", "加分项", "优先考虑", "实习经历",
    "工作经验", "学历", "本科", "大专", "硕士", "简历", "求职", "岗位职责描述",
    "五险一金", "双休", "晋升", "发展空间", "公司地址", "联系方式",
)

APPLY_MARKERS = ("投递简历", "投递方式", "应聘方式", "简历请发", "邮箱", "@", "hr@", "联系方式")

ROLE_RULES = {
    "视频/内容创作": ("剪辑", "后期", "视频", "短视频", "影视", "动画", "编导", "剧本", "字幕", "特效", "调色", "拍摄", "摄像", "出镜", "主播", "运营视频"),
    "新媒体/内容运营": ("运营", "自媒体", "新媒体", "小红书", "抖音", "公众号", "涨粉", "种草", "投放", "选题", "文案", "内容策划"),
    "开发/后端": ("后端", "服务端", "java", "python", "go语言", "golang", "php", "c++", "rust", "接口开发", "微服务", "架构", "服务端开发"),
    "前端/客户端": ("前端", "web", "react", "vue", "angular", "小程序", "android", "ios", "h5", "客户端", "跨端", "flutter"),
    "测试/质量": ("测试", "qa", "质量", "自动化测试", "性能测试", "测试开发"),
    "电子/硬件工程": ("电子", "硬件", "电路", "原理图", "pcb", "开关电源", "适配器", "充电器", "电源", "嵌入式", "芯片", "驱动", "失效分析", "技术规格", "emc", "安规"),
    "数据/算法": ("算法", "数据挖掘", "机器学习", "深度学习", "数据分析", "数据仓库", "bi", "推荐", "大模型", "nlp", "cv"),
    "设计/创意": ("设计师", "ui", "平面", "交互", "视觉", "动效", "插画", "品牌", "视觉设计", "figma", "ps", "ae"),
    "产品/项目": ("产品经理", "产品规划", "需求分析", "项目管理", "pm", "pmp"),
    "销售/BD": ("销售", "商务", "bd", "客户经理", "大客户", "渠道", "商务拓展", "售前"),
    "市场/品牌": ("市场", "品牌", "推广", "公关", "投放", "活动策划", "文案策划"),
    "人力资源/行政": ("人力资源", "hr", "招聘专员", "行政", "薪酬专员", "员工关系", "前台"),
    "财务/法务": ("财务", "会计", "出纳", "审计", "法务", "合规", "税务"),
}

# 能力短语 -> 知识条目。level: must(必需) / plus(加分) / adv(进阶)
CAPABILITY_RULES = [
    ("视频后期剪辑", "must", [
        ("剪辑软件实操", "JD 要求独立完成后期剪辑，这是本岗位的核心生产工具",
         ["达芬奇 剪辑 教程", "Premiere Pro 基础 教程", "剪映 专业版 教程"],
         ["素材导入与代理管理", "时间线与关键帧", "转场与节奏", "多机位/多轨剪辑", "导出规格与平台压缩"]),
        ("剪辑逻辑与叙事", "决定成片质量的不只是软件操作，而是镜头语言与节奏",
         ["剪辑节奏 技巧 教程", "短片 叙事 结构 讲解"],
         ["卡点与节奏控制", "开头3秒钩子", "情绪线与信息密度", "画面转场逻辑"]),
    ]),
    ("字幕制作", "must", [
        ("字幕规范与工具", "JD 明确要求字幕制作，是可独立验收的产出项",
         ["字幕 制作 规范 教程", "剪映 自动字幕 使用"],
         ["SRT/ASS 格式", "硬字幕与软字幕", "时间轴校对与断句", "多语言字幕流程"]),
    ]),
    ("特效制作", "must", [
        ("特效与合成基础", "JD 把特效制作写进职责，属于进阶门槛",
         ["After Effects 特效 入门 教程", "AE 抠像 跟踪 教程"],
         ["图层与合成概念", "抠像与边缘", "运动跟踪", "粒子与表达式入门", "常用插件"]),
    ]),
    ("调色", "plus", [
        ("调色基础", "成片质感的重要一环，属于加分能力",
         ["达芬奇 调色 入门 教程", "LUT 调色 预设 使用"],
         ["一级/二级校色", "LUT 与色彩空间", "Rec.709 交付标准"]),
    ]),
    ("脚本和提纲", "must", [
        ("选题与脚本结构", "JD 要求能策划脚本提纲，说明不止是执行岗，还要有内容判断力",
         ["短视频 脚本 结构 模板", "爆款 选题 方法"],
         ["钩子/痛点/解决方案结构", "分镜表写法", "口播稿节奏", "标题与封面配合"]),
    ]),
    ("归档", "must", [
        ("素材管理规范", "JD 要求按编辑规定处理并归档，体现团队协作规范",
         ["素材 管理 命名 规范", "剪辑 素材库 整理 技巧"],
         ["命名与目录结构", "版本管理", "素材检索与复用", "备份策略"]),
    ]),
    ("沟通协调", "must", [
        ("跨环节协作", "JD 要求协调各环节保证成片质量，实际工作中沟通成本很高",
         ["跨部门 沟通 协作 方法", "项目 排期 沟通 模板"],
         ["需求确认与回述", "排期与风险同步", "修改次数管理", "对外沟通话术"]),
    ]),
    ("拍摄/摄影", "plus", [
        ("拍摄基础", "能自己拍会显著提高产出效率，常见于内容岗的加分项",
         ["单反 拍摄 入门 教程", "手机 拍摄 构图 技巧"],
         ["曝光与构图", "布光基础", "收音与降噪", "多机位素材管理"]),
    ]),
    ("新媒体平台运营", "plus", [
        ("平台规则与数据复盘", "成片最终要落到平台，规则和数据决定有没有量",
         ["抖音 视频 起号 方法", "小红书 笔记 数据 分析"],
         ["平台推荐机制", "标题封面与发布时间", "完播率/互动率", "A/B 测试与复盘表"]),
    ]),
    ("文案", "must", [
        ("文案与标题", "脚本提纲之外，JD 隐含要求把内容讲清楚",
         ["短视频 文案 技巧", "视频 标题 写作 模板"],
         ["钩子句式", "痛点共鸣", "行动号召"]),
    ]),
    ("办公协作软件", "must", [
        ("文档与表格协作", "日常要写脚本表、排期表、归档表，工具熟练度直接影响效率",
         ["excel 数据整理 教程", "飞书 多维表格 教程"],
         ["Excel 排期表", "文档模板", "云盘目录规范"]),
    ]),
    ("代码开发", "must", [
        ("主力语言与框架", "JD 要求的开发语言与框架是硬门槛",
         ["语言 官方 教程 入门", "框架 快速上手"],
         ["语法与常用数据结构", "工程结构与依赖管理", "调试与日志"]),
    ]),
    ("数据库", "must", [
        ("SQL 与数据建模", "几乎所有后端岗位都会被问 SQL",
         ["sql 面试题 总结", "数据库 索引 原理 讲解"],
         ["查询与索引", "表设计范式", "事务与锁", "慢查询优化"]),
    ]),
    ("接口与后端框架", "must", [
        ("HTTP 与 REST", "接口设计是后端的基本功",
         ["restful api 设计 规范", "http 缓存 与 安全"],
         ["方法与状态码", "鉴权", "幂等", "限流与缓存"]),
    ]),
    ("原理图", "must", [
        ("原理图与 PCB 基础", "JD 第一条职责就是电源/适配器开关电源设计与原理图，这是硬门槛",
         ["原理图 设计 教程", "pcb 入门 layout 教程"],
         ["常用元件与选型", "电源拓扑（buck/boost/反激）", "原理图规范与 ERC", "PCB 层叠与布线基础"]),
    ]),
    ("开关电源", "must", [
        ("开关电源设计流程", "JD 点名开关电源设计，需要成体系掌握调试流程",
         ["开关电源 设计 入门", "开关电源 调试 经验 总结"],
         ["拓扑与磁性元件选型", "环路与稳定性基础", "开关损耗与效率", "安规与 EMC 整改思路"]),
    ]),
    ("测试技术规格", "must", [
        ("测试与验证规范", "JD 要求编写测试技术规格并做验证、故障分析",
         ["硬件 测试 规格 编写", "故障分析 定位 方法"],
         ["测试用例与判定标准", "可靠性与环境测试项", "失效模式与根因分析", "测试报告写法"]),
    ]),
    ("失效分析", "plus", [
        ("失效分析思路", "JD 明确要求做失效分析并改善",
         ["电子产品 失效分析 方法", "failure analysis 案例"],
         ["现象-机理-根因链条", "常见失效模式对照表", "改进措施验证"]),
    ]),
    ("英语", "must", [
        ("技术英语读写", "JD 写了英语六级/可作为工作语言，通常意味着要看英文规格书和写英文报告",
         ["技术英语 读写 提升", "英文 规格书 阅读 技巧"],
         ["英文 datasheet 阅读", "英文技术邮件与报告", "常用术语表"]),
    ]),
    ("测试", "plus", [
        ("测试方法与工具", "JD 提到测试即说明有质量要求",
         ["单元测试 编写 教程", "接口测试 工具 使用"],
         ["用例设计", "断言与 Mock", "持续集成流水线"]),
    ]),
    ("部署运维", "plus", [
        ("部署与容器", "能不能独立把服务跑起来是初级分水岭",
         ["docker 部署 实战", "k8s 入门 实践"],
         ["Docker 镜像与编排", "CI/CD 基本流程", "日志与监控"]),
    ]),
    ("数据分析", "must", [
        ("指标体系", "JD 要求做数据分析，指标口径要先对齐",
         ["运营 指标体系 搭建", "sql 数据分析 实战"],
         ["北极星与过程指标", "漏斗与留存", "AB 实验", "可视化报表"]),
    ]),
    ("用户运营", "must", [
        ("用户分层与增长", "JD 关注拉新与留存，需要方法论支撑",
         ["用户增长 案例 拆解", "私域 运营 方法"],
         ["拉新渠道", "生命周期分层", "留存与复购", "活动设计"]),
    ]),
    ("活动策划", "must", [
        ("活动策划执行", "活动岗的核心是从目标到预算再到复盘",
         ["活动 策划 方案 模板", "活动 复盘 指标"],
         ["目标与预算拆解", "节奏与排期", "物料与传播", "ROI 复盘"]),
    ]),
    ("视觉设计", "must", [
        ("设计工具与规范", "JD 要视觉产出，工具与规范是基本功",
         ["figma 教程 入门", "ps 排版 技巧"],
         ["构图与栅格", "配色与对比", "切图与标注", "设计稿交付"]),
    ]),
    ("沟通与客户", "must", [
        ("客户沟通与成单", "销售岗考核的是过程指标和结果",
         ["客户 沟通 技巧 销售", "商务 谈判 案例"],
         ["需求挖掘", "异议处理", "方案呈现", "跟进节奏"]),
    ]),
]

TOOL_HINTS = {
    "剪辑": ["pr", "premiere", "达芬奇", "resolve", "final cut", "fcp", "剪映", "vegas", "会声会影", "avid"],
    "特效": ["after effects", "ae", "特效", "合成"],
    "调色": ["调色", "lut", "色彩管理"],
    "设计": ["photoshop", "ps", "figma", "sketch", "illustrator", "ai", "canva"],
    "动效": ["motion graphics", "动效", "blender", "c4d"],
    "开发": ["python", "java", "go", "golang", "node", "javaScript", "typescript", "php", "rust", "c++", "swift", "kotlin"],
    "前端": ["react", "vue", "angular", "svelte", "vite", "webpack", "小程序"],
    "后端": ["spring", "django", "flask", "fastapi", "gin", "laravel", "express"],
    "数据": ["sql", "mysql", "postgresql", "redis", "mongodb", "clickhouse", "spark", "hadoop", "tableau", "power bi"],
    "运维": ["docker", "kubernetes", "k8s", "jenkins", "gitlab ci", "linux", "nginx"],
    "算法": ["pytorch", "tensorflow", "sklearn", "transformers", "llm", "rag"],
    "协作": ["excel", "飞书", "feishu", "钉钉", "notion", "jira", "confluence"],
}

# 第三方招聘平台投递域名（用于提示"非直招"）
THIRD_PARTY_HINTS = ("chongdiantou", "zhaopin", "boss", "liepin", "51job", "lagou", "zhipin", "gongzuochang", "kanzhun", "talent", "jobui")

EXPERIENCE_RE = re.compile(r"(\d+)\s*[-~到至]\s*(\d+)\s*年|(\d+)\s*年(?:以上|及以上|左右|经验)?")
EDU_RE = re.compile(r"(大专|本科|硕士|博士|研究生|统招|学历)")
SALARY_RE = re.compile(r"(\d+\s*[-~到至]\s*\d+\s*[kK])|((\d+)\s*[-~到至]\s*(\d+)\s*元)|(\d+\s*元/天)|(\d+\s*[-~到至]\s*\d+\s*元/天)|(面议)|(\d+\s*[-~到至]\s*\d+\s*万)")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"1[3-9]\d{9}")
ADDRESS_RE = re.compile(r"(公司地址|工作地址|办公地址)[：:\s]*([^\n]{2,40})")
TIME_RE = re.compile(r"(\d{1,2}[:：]\d{2})\s*[-~到至]\s*(\d{1,2}[:：]\d{2})")

SECTION_ALIASES = {
    "responsibilities": ("岗位职能", "岗位职责", "工作职责", "工作内容", "职位描述", "岗位描述", "职责描述", "主要职责", "你将要做的", "工作范围"),
    "requirements": ("任职要求", "岗位要求", "任职资格", "任职能力", "岗位资格", "我们希望你", "应聘条件", "基本要求", "能力要求", "专业要求", "人员要求"),
    "bonus": ("加分项", "优先考虑", "优先条件", "加分条件", "bonus", "任职加分"),
    "benefits": ("公司福利", "福利待遇", "员工福利", "我们提供", "福利", "待遇"),
    "salary": ("薪资待遇", "薪酬待遇", "工资待遇", "薪资", "薪酬", "待遇范围", "薪水"),
    "schedule": ("工作时间", "上班时间", "作息", "工作时间安排"),
    "apply": ("投递简历方式", "投递方式", "应聘方式", "投递简历", "简历投递", "如何投递", "联系方式", "联系我们"),
    "address": ("公司地址", "工作地址", "办公地址", "公司位置", "上班地点"),
}

SECTION_KEYS = ("responsibilities", "requirements", "bonus", "benefits", "salary", "schedule", "apply", "address", "head")


# OCR 常见误识，先做一轮纠错再解析
OCR_FIXES = (
    ("底新", "底薪"), ("薪酬", "薪资"), ("活涛", "氛围"), ("周未", "周末"),
)


def _norm(text: str) -> str:
    t = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    for bad, good in OCR_FIXES:
        t = t.replace(bad, good)
    t = re.sub(r"[ \t\u3000]+", " ", t)
    return t.strip()


def _split_sections(text: str) -> dict:
    """按 【标题】 / 标题： / 一、标题 / 独占一行的标签 拆段。"""
    raw = _norm(text)
    lines = raw.split("\n")
    chunks = []
    buf = []
    aliases = sum(SECTION_ALIASES.values(), ())

    def is_alias(head: str) -> bool:
        return any(head.startswith(al) for al in aliases)

    for ln in lines:
        s = ln.strip()
        if not s:
            if buf:
                chunks.append("\n".join(buf))
                buf = []
            continue
        head = None
        rest = ""
        m = re.match(r"^【([^】]{2,14})】\s*[:：]?\s*(.*)$", s)
        if m and is_alias(m.group(1)):
            head, rest = m.group(1), m.group(2)
        else:
            m = re.match(r"^([^：:【】\d][^：:【】]{1,13})[:：]\s*(.*)$", s)
            if m and is_alias(m.group(1)):
                head, rest = m.group(1), m.group(2)
            elif len(s) <= 14 and is_alias(s):
                # 独占一行的小标题（没有冒号），例如「工作职责」「任职要求」
                head, rest = s, ""
        if head:
            if buf:
                chunks.append("\n".join(buf))
                buf = []
            chunks.append("__LABEL__" + head)
            if rest.strip():
                buf.append(rest.strip())
            continue
        buf.append(s)
    if buf:
        chunks.append("\n".join(buf))

    out = {k: [] for k in SECTION_KEYS}
    out["head"] = []
    cur = None
    for blk in chunks:
        if blk.startswith("__LABEL__"):
            head = blk[len("__LABEL__"):]
            matched = None
            for key, aliases in SECTION_ALIASES.items():
                if any(head.startswith(al) for al in aliases):
                    matched = key
                    break
            cur = matched or cur
            continue
        if cur:
            out[cur].append(blk.strip())
        else:
            # 第一个分节之前的内容是页面抬头/职位名，不算职责
            out["head"].append(blk.strip())
    return {k: "\n".join(v).strip() for k, v in out.items()}


def _bullets(text: str) -> list:
    """按编号切条目；OCR 造成的换行断句会在条目内合并回一句。"""
    if not text:
        return []
    parts = re.split(r"(?m)^[ \t]*(?:\d+[、.．)）]|[（(]\d+[）)])[ \t]*", text)
    items = []
    for p in parts:
        p = re.sub(r"\s*\n\s*", " ", (p or "")).strip()
        p = re.sub(r"^[-•·*]\s*", "", p)
        if len(p) >= 2:
            items.append(p)
    return items


def detect(text: str) -> dict | None:
    """判断文本是否像一份招聘 JD；是则返回识别依据。"""
    t = _norm(text)
    if not t or len(t) < 40:
        return None
    low = t.lower()
    strong = [m for m in STRONG_MARKERS if m in t]
    soft = [m for m in SOFT_MARKERS if m in t]
    apply_hits = [m for m in APPLY_MARKERS if m in low or m in t]
    if not strong and len(soft) < 2:
        return None
    score = len(strong) * 3 + len(soft) + len(apply_hits)
    if score < 4:
        return None
    return {"strong": strong, "soft": soft, "apply": apply_hits, "score": score}


def role_of(text: str) -> str:
    low = (text or "").lower()
    best, best_hit = "通用职能", 0
    for role, hints in ROLE_RULES.items():
        hits = sum(1 for h in hints if h.lower() in low)
        if hits > best_hit:
            best, best_hit = role, hits
    return best if best_hit else "通用职能"


def tools_of(text: str) -> list:
    """抽取 JD 里出现的工具/技术栈；纯 ASCII 词要求词边界，避免 OCR 噪声误命中（如 'ae'/'ps'）。"""
    low = (text or "").lower()
    found = []
    for group, keys in TOOL_HINTS.items():
        hits = []
        for k in keys:
            kk = k.lower()
            if re.match(r"^[a-z0-9 .+#-]+$", kk):
                if len(kk) < 3:
                    continue  # 太短的工具缩写容易撞上 OCR 噪声（如 ae/ps）
                if re.search(r"(?<![a-z0-9])" + re.escape(kk) + r"(?![a-z0-9])", low):
                    hits.append(k)
            elif kk in low:
                hits.append(k)
        if hits:
            found.append({"group": group, "items": hits[:6]})
    return found


ROLE_SUFFIXES = ("工程师", "专员", "经理", "主管", "设计师", "编辑", "剪辑", "策划", "运营", "开发",
                   "助理", "总监", "实习生", "顾问", "分析师", "架构师", "程序员", "讲师", "客服", "会计",
                   "出纳", "人事", "行政", "律师", "翻译", "导购", "主播", "摄影师", "编导", "制片")


TITLE_NOISE = ("根据", "独立完成", "完成", "负责", "进行", "开展", "从事", "担任", "以及", "相关", "包括", "能够", "并能", "和", "与", "的")


def _title_of(text: str) -> str:
    """从 JD 里找岗位名称（优先看抬头，兜底从正文里捞职位词）。"""
    lines = [l.strip() for l in (text or "").split("\n") if l.strip()]
    head_lines = []
    for s in lines:
        if len(s) <= 14 and any(s.startswith(al) for al in sum(SECTION_ALIASES.values(), ())):
            break
        head_lines.append(s)
    for scope in (head_lines, lines):
        for s in scope:
            if not s or len(s) > 40:
                continue
            if any(w in s for w in ("要求", "职责", "福利", "待遇", "投递", "地址", "时间")):
                continue
            for suf in ROLE_SUFFIXES:
                idx = s.find(suf)
                if idx < 0:
                    continue
                if scope is head_lines and idx > 10:
                    continue
                tail = s[:idx][-4:]
                tail = re.sub(r"^(根据|完成|负责|进行|开展|从事|担任|以及|相关|包括|能够|独立|规划)", "", tail)
                name = (tail + suf).strip()
                m = re.search(r"\s*(\([^）)]{0,12}\))", s[idx + len(suf):])
                if m:
                    name += m.group(1)
                if len(name) >= 3:
                    return name[:30]
    return ""


def parse(text: str) -> dict:
    t = _norm(text)
    secs = _split_sections(t)
    resp = _bullets(secs["responsibilities"]) or _bullets(secs.get("head", ""))
    reqs = _bullets(secs["requirements"])
    bonus = _bullets(secs["bonus"])
    benefits = _bullets(secs["benefits"])
    whole = t

    exp = None
    m = EXPERIENCE_RE.search(whole)
    if m:
        if m.group(1) and m.group(2):
            exp = "%s-%s 年" % (m.group(1), m.group(2))
        elif m.group(3):
            exp = "%s 年" % m.group(3)

    edu = EDU_RE.search(whole)
    salary = SALARY_RE.search(whole)
    email = EMAIL_RE.search(whole)
    phone = PHONE_RE.search(whole)
    addr = ADDRESS_RE.search(whole)
    sched = TIME_RE.findall(whole)

    return {
        "title": _title_of(whole),
        "role": role_of(whole),
        "sections": secs,
        "responsibilities": resp,
        "requirements": reqs,
        "bonus": bonus,
        "benefits": benefits,
        "experience": exp,
        "education": edu.group(1) if edu else "",
        "salary": (salary.group(0).replace(" ", "") if salary else ""),
        "email": email.group(0) if email else "",
        "phone": phone.group(0) if phone else "",
        "address": addr.group(2).strip() if addr else "",
        "schedule": ("、".join("%s-%s" % (a, b) for a, b in sched) if sched else ""),
        "tools": tools_of(whole),
        "third_party": any(h in (email.group(0).lower() if email else "") for h in THIRD_PARTY_HINTS),
        "raw": t,
    }


def _must_capabilities(parsed: dict) -> list:
    """从职责/要求里匹配出需要的能力条目。"""
    text = (parsed.get("raw") or "")
    matched = []
    for phrase, level, items in CAPABILITY_RULES:
        if phrase in text:
            matched.append((phrase, level, items))
    if not matched:
        return []
    order = {"must": 0, "plus": 1, "adv": 2}
    matched.sort(key=lambda x: order.get(x[1], 3))
    return matched


TOPIC_NOISE = (" 教程", " 入门", " 讲解", " 方法", " 模板", " 总结", " 实战", " 技巧", " 基础", " 使用", " 实践")


def _topics(terms: list) -> list:
    """把检索词收敛成「主题词」，搜索时再由渠道修饰词补上 教程/入门。"""
    out = []
    for t in terms or []:
        s = (t or "").strip()
        for n in TOPIC_NOISE:
            if s.endswith(n):
                s = s[: -len(n)].strip()
                break
        if s and s not in out:
            out.append(s)
    return out


def learning_plan(parsed: dict) -> list:
    """生成学习路线：每个知识条目带「为什么需要 / 学习检索词 / 具体知识点」。"""
    plan = []
    for phrase, level, items in _must_capabilities(parsed):
        for name, why, terms, points in items:
            plan.append({
                "capability": phrase,
                "level": level,
                "name": name,
                "why": why,
                "terms": terms,
                "topics": _topics(terms),
                "points": points,
            })
    # JD 明确提到的工具，追加一条「工具上手」
    tools = parsed.get("tools") or []
    named = []
    for g in tools:
        for it in g["items"]:
            named.append(it)
    if named:
        top = named[:5]
        plan.insert(0, {
            "capability": "工具栈",
            "level": "must",
            "name": "JD 里出现的工具：" + "、".join(top),
            "why": "这些词直接出现在岗位描述里，面试官默认你会用",
            "terms": [x + " 教程 入门" for x in top[:3]],
            "topics": top[:3],
            "points": ["装好并跑通一个完整小作品", "掌握该工具的常用快捷键与工作流"],
        })
    return plan


def preparation(parsed: dict) -> dict:
    resp = parsed.get("responsibilities") or []
    reqs = parsed.get("requirements") or []
    role = parsed.get("role") or "通用职能"

    materials = [
        "简历：按「JD 逐条对应」重写，每条经历尽量对上职责里的一句",
        "作品集：这个岗位的入场券（内容岗放作品集，研发岗放项目与技术栈）",
        "一句话自我定位：能替这个岗位解决什么核心问题",
    ]
    if parsed.get("email"):
        materials.append("投递用邮箱与附件命名（岗位名_姓名_作品集.pdf）")
    experiences = [
        "实习 / 兼职：哪怕是低相关的，能证明你按时交付、能协作",
        "项目经历：挑 1-2 个能讲清「目标-我做了什么-结果」的完整案例",
        "团队协作证据：跨部门沟通、排期、验收的真实例子",
    ]
    if role.startswith("视频"):
        experiences.append("成片作品：至少 1 条完整成片 + 1 条带过程讲解的剪辑台版")
    if role.startswith("开发"):
        experiences.append("可运行的项目仓库（README 写清如何跑起来）")
    if role.startswith("设计"):
        experiences.append("作品集按「问题-过程-结果」讲，不要只放图")

    checklist = []
    for r in resp[:6]:
        checklist.append({"text": r, "tag": "职责"})
    for r in reqs[:6]:
        checklist.append({"text": r, "tag": "要求"})
    for b in (parsed.get("bonus") or [])[:4]:
        checklist.append({"text": b, "tag": "加分"})

    return {
        "materials": materials,
        "experiences": experiences,
        "checklist": checklist,
        "portfolio": _portfolio_hint(role, parsed),
    }


def _portfolio_hint(role: str, parsed: dict) -> list:
    if role.startswith("视频"):
        return [
            "3-5 条成片，覆盖不同风格（产品片 / 剧情短片 / 口播 / 混剪）",
            "每条附一句创作思路与使用的工具，说明你为什么这么剪",
            "至少一条展示你处理过的字幕、节奏、特效或调色",
        ]
    if role.startswith("开发"):
        return ["一个能跑起来的项目 + README", "一份架构或接口说明", "可量化的性能/质量改进数据"]
    if role.startswith("设计"):
        return ["按项目分组的过程稿", "最终稿 + 规范说明", "一次改版前后的对比"]
    return ["2-3 个能证明岗位核心能力的案例", "每个案例写清：背景 / 你的动作 / 结果"]


def assess(parsed: dict) -> list:
    """给出对这个岗位的评价条目（基于 JD 里实际写出来的东西）。"""
    out = []
    resp = parsed.get("responsibilities") or []
    reqs = parsed.get("requirements") or []
    role = parsed.get("role") or "通用职能"

    # 职责广度
    if len(resp) >= 4:
        wide = " / ".join(r[:14] for r in resp[:4])
        out.append({
            "point": "职责偏宽，一岗多能",
            "detail": "JD 列了 %d 条职责（%s…），说明团队希望一个人覆盖从策划到剪辑到协调的全流程；"
                      "面试时大概率会问「你怎么同时兼顾这些」，也意味着作品集要能证明其中至少两三项。" % (len(resp), wide),
        })
    elif resp:
        out.append({
            "point": "职责边界清晰",
            "detail": "只写了 %d 条职责，方向比较集中，准备起来目标明确。" % len(resp),
        })

    # 门槛
    if not reqs:
        out.append({
            "point": "没有明写任职要求",
            "detail": "JD 没单列任职要求，门槛大概率由面试官口头补充；建议主动问清楚年限、作品数量与工具要求，"
                      "否则容易准备错方向。",
        })
    else:
        out.append({
            "point": "任职要求写了 %d 条" % len(reqs),
            "detail": "按这 %d 条逐条自查，缺哪条就补哪条；JD 里没写但岗位职责默认需要的（工具熟练度、交付速度）"
                      "同样要准备。" % len(reqs),
        })

    if parsed.get("experience"):
        out.append({
            "point": "经验门槛：%s" % parsed["experience"],
            "detail": "年限是硬门槛。如果缺年限，用项目密度顶替——同样时间做出更多可展示成果，"
                      "并在简历里把个人贡献写清楚。",
        })
    if parsed.get("education"):
        out.append({
            "point": "学历要求：%s" % parsed["education"],
            "detail": "学历不满足时，用作品集和项目结果做补偿，简历第一屏就要让对方看到你能干活。",
        })
    if not parsed.get("salary"):
        out.append({
            "point": "JD 没写薪资",
            "detail": "没写薪资通常是HR默认按面议走。投递前先查同城市同岗位的行情区间，面试时主动问薪资结构"
                      "（底薪/绩效比例/加班费/试用期折扣），别等 offer 才发现结构有问题。",
        })

    # 工作强度
    if parsed.get("schedule"):
        out.append({
            "point": "工作时间：%s（另有午休时段）" % parsed["schedule"],
            "detail": "按这个作息算，日均在岗约 8 小时且分上下午；双休看公司福利里的表述。"
                      "如果实际要按成片量交付，旺季加班概率不低，面试时可以直接问「月均加班多少」。",
        })
    if parsed.get("benefits"):
        out.append({
            "point": "福利写了 %d 条" % len(parsed["benefits"]),
            "detail": "社保一金、带薪年假、双休这类是硬指标；「发展空间」「快速晋升」属于话术，"
                      "要靠面试里追问晋升机制和上一位离职者的去向来判断。",
        })

    # 投递渠道风险
    if parsed.get("third_party"):
        out.append({
            "point": "投递邮箱是第三方招聘平台",
            "detail": "投递邮箱域名属于常见招聘聚合站，而不是公司自有域名，说明这个岗位大概率是外包/代招或"
                      "第三方渠道发布。可以在公司官网/招聘官网核对岗位是否真实存在，谨防信息被冒用。",
        })
    if parsed.get("email") and not parsed.get("third_party"):
        out.append({
            "point": "投递邮箱：%s" % parsed["email"],
            "detail": "附上简历与作品集链接，邮件标题写「应聘<岗位> - 姓名 - 作品集链接」。",
        })

    if parsed.get("address"):
        out.append({
            "point": "工作地点：%s" % parsed["address"],
            "detail": "确认通勤时间是否可接受（单程超过 1 小时会明显影响做作品的时间）。",
        })

    out.append({
        "point": "岗位类型：%s" % role,
        "detail": "按这个方向准备学习和作品集，不要用通用简历投所有岗位。",
    })
    return out

# ---------------------------------------------------------------- 报告

LEVEL_LABEL = {"must": "必学", "plus": "加分", "adv": "进阶"}


def build_digest(ev: dict, parsed: dict, hits: list = None) -> tuple:
    """生成岗位评估报告正文(markdown)与一句话结论。"""
    hits = hits or []
    assessment = assess(parsed)
    plan = learning_plan(parsed)
    prep = preparation(parsed)

    lines = []
    lines.append("# 岗位评估报告 · " + (ev.get("title") or ev.get("id") or ""))
    lines.append("")
    lines.append("> 这是一条**岗位 JD**线索，平台没有去查软件包，而是把这份 JD 拆开评估："
                 "这个岗位怎么样、你要准备什么、你要补哪些知识。")
    lines.append("")

    lines.append("## 一、岗位速览")
    lines.append("")
    lines.append("| 项 | 内容 |")
    lines.append("| --- | --- |")
    rows = [
        ("岗位名称", parsed.get("title") or "JD 未写"),
        ("岗位类型", parsed.get("role") or "通用职能"),
        ("经验要求", parsed.get("experience") or "JD 未写"),
        ("学历要求", parsed.get("education") or "JD 未写"),
        ("薪资", parsed.get("salary") or "JD 未写"),
        ("工作时间", parsed.get("schedule") or "JD 未写"),
        ("工作地点", parsed.get("address") or "JD 未写"),
        ("投递邮箱", parsed.get("email") or "JD 未写"),
        ("联系电话", parsed.get("phone") or "JD 未写"),
    ]
    for k, v in rows:
        lines.append("| " + k + " | " + str(v).replace("|", "／") + " |")
    lines.append("")

    lines.append("## 二、这个岗位怎么样")
    lines.append("")
    for a in assessment:
        lines.append("### " + a["point"])
        lines.append("")
        lines.append(a["detail"])
        lines.append("")

    resp = parsed.get("responsibilities") or []
    if resp:
        lines.append("## 三、岗位职责（JD 原文）")
        lines.append("")
        for i, r in enumerate(resp, 1):
            lines.append(str(i) + ". " + r)
        lines.append("")

    reqs = parsed.get("requirements") or []
    bonus = parsed.get("bonus") or []
    if reqs or bonus:
        lines.append("## 四、任职要求与加分项")
        lines.append("")
        for r in reqs:
            lines.append("- **硬性要求**：" + r)
        for b in bonus:
            lines.append("- **加分项**：" + b)
        lines.append("")

    lines.append("## 五、我要准备什么")
    lines.append("")
    lines.append("### 1. 材料")
    lines.append("")
    for m in prep["materials"]:
        lines.append("- [ ] " + m)
    lines.append("")
    lines.append("### 2. 经历")
    lines.append("")
    for m in prep["experiences"]:
        lines.append("- [ ] " + m)
    lines.append("")
    lines.append("### 3. 作品集（这个岗位最看重）")
    lines.append("")
    for m in prep["portfolio"]:
        lines.append("- [ ] " + m)
    lines.append("")
    if prep.get("checklist"):
        lines.append("### 4. 逐条自查（对着 JD 原文打勾）")
        lines.append("")
        lines.append("| 来源 | JD 原文 | 我达标了吗 |")
        lines.append("| --- | --- | --- |")
        for c in prep["checklist"]:
            lines.append("| " + c["tag"] + " | " + str(c["text"]).replace("|", "／")[:80] + " | ☐ |")
        lines.append("")

    lines.append("## 六、我要学什么（学习路线）")
    lines.append("")
    if not plan:
        lines.append("这份 JD 没有明显的技术/工具要求，按通用岗位能力准备即可："
                     "沟通表达、时间管理、作品呈现、先做一份能证明自己的东西。")
        lines.append("")
    else:
        groups = {"must": [], "plus": [], "adv": []}
        for item in plan:
            groups.setdefault(item.get("level") or "must", []).append(item)
        for level in ("must", "plus", "adv"):
            items = groups.get(level) or []
            if not items:
                continue
            lines.append("### " + LEVEL_LABEL.get(level, level) + "（%d 项）" % len(items))
            lines.append("")
            for item in items:
                lines.append("#### " + item["name"])
                lines.append("")
                lines.append("- **为什么学**：对应 JD 里的「" + item["capability"] + "」——" + item["why"])
                if item.get("points"):
                    lines.append("- **要掌握**：")
                    for pt in item["points"]:
                        lines.append("  - " + pt)
                if item.get("terms"):
                    lines.append("- **检索词**：" + " / ".join(item["terms"]))
                lines.append("")

    lines.append("## 七、投递与面试")
    lines.append("")
    if parsed.get("email"):
        lines.append("- 投递邮箱：" + parsed["email"] + "（标题写「应聘<岗位> - 姓名 - 作品集链接」）")
    if parsed.get("phone"):
        lines.append("- 联系电话：" + parsed["phone"])
    if parsed.get("third_party"):
        lines.append("- ⚠️ 投递邮箱属于第三方招聘平台，**先在目标公司官网核对岗位是否真实存在**，"
                     "避免简历投到信息被冒用的渠道。")
    lines.append("- 简历怎么写：把每条经历改写成和 JD 职责一一对应的句式，"
                 "第一屏放最相关的一个项目 + 一句可量化结果。")
    lines.append("- 面试大概率会问：做过什么成片/项目、你怎么处理具体环节的细节、"
                 "为什么选这个岗位、能接受什么强度。提前各准备一个 2 分钟的讲述。")
    lines.append("")

    if hits:
        lines.append("## 八、平台检索到的学习资料（%d 条）" % len(hits))
        lines.append("")
        for h in hits[:15]:
            extra = ("  匹配：" + "、".join(h.get("matched") or [])) if h.get("matched") else ""
            lines.append("- [" + str(h.get("title")) + "](" + str(h.get("url")) + ")  _(" +
                         str(h.get("source")) + ")_" + extra)
            if h.get("snippet"):
                lines.append("  - " + str(h["snippet"])[:140])
        lines.append("")

    if ev.get("ocr_text"):
        lines.append("## 附：JD 原文（OCR）")
        lines.append("")
        lines.append("    " + str(ev["ocr_text"])[:1500].replace("\n", "\n    "))
        lines.append("")

    digest = "\n".join(lines)

    summary = "这是一个%s岗位，JD 里写了 %d 条职责。" % (parsed.get("role") or "通用职能", len(resp))
    if assessment:
        summary += " " + assessment[0]["point"] + "：" + assessment[0]["detail"][:50] + "…"
    must_n = len([x for x in plan if x.get("level") == "must"])
    if must_n:
        summary += " 准备上：材料、作品集、%d 项必学知识。" % must_n
    if not parsed.get("salary") and not parsed.get("experience"):
        summary += " 注意：JD 没写薪资与经验门槛，面试时主动问清。"
    return digest, summary

