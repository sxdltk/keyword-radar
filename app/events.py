"""事件工作台：线索 -> 自动调查 -> 生成报告 -> 送达 -> 等我处理 -> 结案。"""
from __future__ import annotations

import os
import re
import threading
import time
import uuid

from app import cluster as cluster_mod
from app import collect as collect_mod
from app import content as content_mod
from app import errors as errors_mod
from app import job as job_mod
from app import keywords as kw_mod
from app import llm as llm_mod
from app import notify as notify_mod
from app import ocr as ocr_mod
from app import reader as reader_mod
from app import store as store_mod
from app.config import UPLOAD_DIR, get_settings
from app.store import (
    EVENT_STATUS_LABELS,
    add_event_image,
    add_event_log,
    add_history,
    create_event,
    get_event,
    list_event_images,
    list_event_log,
    list_events,
    mark_notification_read,
    mark_viewed,
    update_event,
)

# 批量上传时多个事件同时调查会抢内存，限制同时进行的调查数
try:
    _INVESTIGATE_SLOTS = max(1, int(os.environ.get("KR_BATCH_CONCURRENCY", "2") or 2))
except Exception:
    _INVESTIGATE_SLOTS = 2
_INVESTIGATE_SEM = threading.Semaphore(_INVESTIGATE_SLOTS)

IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
               ".gif": "image/gif", ".webp": "image/webp"}


def _file_stem(name: str) -> str:
    """文件名去扩展名，顺带把下划线换成空格（截图名多是 Screenshot_2024-05-13_14-32）。"""
    n = (name or "").strip().rsplit("/", 1)[-1]
    for ext in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"):
        if n.lower().endswith(ext):
            n = n[: -len(ext)]
            break
    n = n.replace("_", " ")
    # Screenshot_2024-05-13_14-32-00 -> Screenshot 2024-05-13 14:32:00
    n = re.sub(r"(\d{1,2})-(\d{2})-(\d{2})", r"\1:\2:\3", n)
    return n.strip()


def _save_image(data: bytes, stem: str) -> tuple:
    """保存截图并返回 (文件名, content-type)。"""
    ext = ".png"
    if data[:3] == b"\xff\xd8\xff":
        ext = ".jpg"
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        ext = ".webp"
    elif data[:6] in (b"GIF87a", b"GIF89a"):
        ext = ".gif"
    name = stem + ext
    try:
        (UPLOAD_DIR / name).write_bytes(data)
    except Exception:
        return "", ""
    return name, IMAGE_TYPES.get(ext, "image/png")

STATUS_OPEN = "open"
STATUS_INVESTIGATING = "investigating"
STATUS_AWAITING = "awaiting_action"
STATUS_RESOLVED = "resolved"
STATUS_DISMISSED = "dismissed"

TYPE_ORDER = ("resource", "deployment", "tutorial", "source_code", "software", "package", "model", "video", "discussion", "docs", "web")

# 岗位 JD 线索只查「学习资料」类渠道，不查包仓库——查包对求职毫无意义
JOB_SOURCES = ("bilibili", "juejin", "csdn", "bing", "stackoverflow", "hackernews")


def auto_title(keywords: list, clue: str) -> str:
    # 有主体词就用主体当标题（"requests" 比 "requests / Python / Python requests" 像话）
    for k in keywords or []:
        if isinstance(k, dict) and (k.get("role") or "") in ("subject", "work"):
            w = str(k.get("word") or "").strip()
            if w:
                return w
    words = [(k.get("word") if isinstance(k, dict) else str(k)) for k in (keywords or [])]
    words = [w for w in words if w][:4]
    if words:
        return " / ".join(words)
    head = " ".join((clue or "").split())[:40]
    return head or "未命名线索"


def extract_main_keywords(text: str, clue_type: str = "image", limit: int = 12) -> tuple:
    """抓"主要内容"并选关键词。

    截图里有 @账号 / 《片名》 这类可靠主体时，只要主要内容（用户要的是"图片讲什么"，
    不是"画面上所有字"）；识别不出可靠主体时才退回常规关键词，别把事件做成空壳。

    手打的文字线索走另一条路：主体是片名 / 产品名 / 专名
    （「流浪地球2 在线观看」→ 流浪地球2），泛词只当意图信号。
    """
    content = content_mod.detect_content(text)
    subjects = content_mod.subject_keywords(content.get("subjects") or [], limit=5)
    strong = content_mod.strong_subjects(content.get("subjects") or [])
    if clue_type != "image":
        # 手打文字：按"片名 / 产品名 / 专名"规则找主体
        ts = content_mod.detect_text_subject(text)
        text_subjects = content_mod.subject_keywords(ts.get("subjects") or [], limit=4)
        if text_subjects:
            subjects = text_subjects
            strong = ts.get("subjects") or []
    flat = kw_mod.extract_keywords(
        text, topn=limit, noisy=(clue_type == "image"),
        subjects=subjects if subjects else None,
    )
    if clue_type == "image" and len(strong) >= 2:
        return content, _mark_intent_words(subjects[:limit])
    subject_words = [str(k.get("word") or "") for k in subjects]
    seen = {k["word"].lower() for k in subjects}
    merged = list(subjects)
    for k in flat:
        w = str(k.get("word") or "")
        if w.lower() in seen:
            continue
        # 主体词的碎片（"剪映特" 这种）不要留在关键词里
        if any(sw and sw in w for sw in subject_words) and content_mod.CJK_RE.search(w):
            continue
        seen.add(w.lower())
        merged.append(k)
    # 语境词（Python 这种）：检索时跟主体词搭配，别单独当主体
    if clue_type != "image":
        try:
            ctx = content_mod.detect_text_subject(text).get("context") or []
        except Exception:
            ctx = []
        for c in ctx:
            if c and c.lower() not in seen and len(c) <= 24:
                seen.add(c.lower())
                merged.append({"word": c, "score": 0.6, "weight": 0.6,
                               "type": "term", "count": 1, "role": "context"})
    return content, _mark_intent_words(merged[:limit])


# 主体角色：这些词代表"用户真正要找的东西"
SUBJECT_ROLE_NAMES = ("work", "subject", "user", "channel", "series", "episode")


def _mark_intent_words(kws: list) -> list:
    """泛词 / 动词只当意图信号：标成 intent，禁止单独拿去检索。

    文件 / 传输 / 安装 / 在线 / 使用 / 公司 / 视频 这类词一旦单独拿去搜，
    搜回来的全是"地球科普""流浪动物"，把真正的主体淹掉。
    """
    out = []
    for k in kws or []:
        kk = dict(k) if isinstance(k, dict) else {"word": str(k)}
        w = str(kk.get("word") or "")
        role = kk.get("role") or ""
        if role not in SUBJECT_ROLE_NAMES and kw_mod.is_generic_word(w):
            kk["role"] = "intent"
            kk["intent"] = True
            try:
                kk["score"] = round(float(kk.get("score") or 0.5) * 0.5, 4)
            except Exception:
                kk["score"] = 0.3
        out.append(kk)
    return out


def _rescope_keywords(ev: dict) -> list:
    """按线索原文重新给关键词定性。

    主体词（片名 / 产品名 / 英文专名）提到最前面并标 role=subject/work；
    泛词标 role=intent，只当意图信号。老关键词一条不删，只是换位置和身份。
    """
    kws = list(ev.get("keywords") or [])
    if not kws:
        return []
    clue = ev.get("clue") or ""
    clue_type = ev.get("clue_type") or "text"
    found = []
    # 1) 手打线索里的主体（流浪地球2 / requests）
    if clue_type == "text" and clue.strip():
        try:
            for s in (content_mod.detect_text_subject(clue).get("subjects") or []):
                found.append((str(s.get("word") or ""), s.get("role") or "subject"))
        except Exception:
            pass
    # 2) 英文专名（SyncPilot / FastAPI）：老关键词里出现过才提
    #    平台名（GitHub / YouTube / PyPI）不算——它只说明"在哪找"
    for k in kws:
        w = str((k.get("word") if isinstance(k, dict) else k) or "").strip()
        if len(w) >= 4 and w[:1].isupper() and any(c.isupper() for c in w[1:]):
            if content_mod.is_platform_word(w):
                continue
            found.append((w, "subject"))
    out = []
    seen = set()
    for w, role in found:
        low = w.lower()
        if not w or low in seen:
            continue
        seen.add(low)
        out.append({"word": w, "score": 1.0, "weight": 1.0, "type": "concept",
                    "count": 1, "role": role})
    for k in kws:
        kk = dict(k) if isinstance(k, dict) else {"word": str(k)}
        w = str(kk.get("word") or "").strip()
        if not w or w.lower() in seen:
            continue
        seen.add(w.lower())
        role = kk.get("role") or ""
        camel_like = len(w) >= 4 and w[:1].isupper() and any(c.isupper() for c in w[1:])
        if role == "subject" and camel_like and content_mod.is_platform_word(w):
            # 上一轮误把平台名（GitHub 之类）提成了主体，这里降回去
            role = ""
        if not role and kw_mod.is_generic_word(w):
            role = "intent"
            kk["intent"] = True
        kk["role"] = role
        try:
            kk["score"] = float(kk.get("score") or 0.5)
        except Exception:
            kk["score"] = 0.5
        out.append(kk)
    # 主体 1.0，其余按原比例缩到 0.85 以下——免得老事件里"GitHub 100"跟主体平起平坐
    rest = [k for k in out if (k.get("role") or "") not in ("subject", "work")]
    if rest:
        top_rest = max([float(k.get("score") or 0) for k in rest] or [0.0]) or 1.0
        for k in rest:
            k["score"] = round(float(k.get("score") or 0) / top_rest * 0.85, 4)
    return out[:16]


def _auto_title_for(ev: dict) -> str:
    """老事件的标题多半是关键词拼的（"文件 / 传输 / SyncPilot"），换成主体更准。

    只有"自动拼出来的"标题才动：标题里的每个词都还在关键词表里才算自动生成。
    """
    title = (ev.get("title") or "").strip()
    if not title:
        return ""
    pool = {str((k.get("word") if isinstance(k, dict) else k) or "").strip().lower()
            for k in (ev.get("keywords") or [])}
    parts = [p.strip() for p in title.replace("·", "/").split("/") if p.strip()]
    if not parts or not all(p.lower() in pool for p in parts):
        return ""
    # 标题里没有泛词就别动它（"办理 / 汇丰 / 实体 / 银行" 比 "HSBC" 信息量大）
    if not any(kw_mod.is_generic_word(p) for p in parts):
        return ""
    text = (ev.get("ocr_text") or "") + "\n" + (ev.get("clue") or "")
    # 截图：沿用"主要内容"的标题（发布者 · 作品）
    try:
        content_title = (content_mod.detect_content(text) or {}).get("title") or ""
    except Exception:
        content_title = ""
    if content_title and content_title != title:
        return content_title[:70]
    # 文字线索：用主体词
    for k in (ev.get("keywords") or []):
        if isinstance(k, dict) and (k.get("role") or "") in ("subject", "work"):
            w = str(k.get("word") or "").strip()
            if w and w.lower() not in ("在线", "安装"):
                return w[:70]
    return ""


def _confirmed_keywords(words: list, clue: str, clue_type: str, base: list = None) -> list:
    """用户在确认框里定下的词：保留主体身份，泛词仍然只当意图信号。"""
    roles = {}
    for k in base or []:
        if isinstance(k, dict) and k.get("role") and k.get("word"):
            roles[str(k["word"]).lower()] = k.get("role")
    if clue_type != "image" and (clue or "").strip():
        try:
            for s in (content_mod.detect_text_subject(clue).get("subjects") or []):
                roles.setdefault(str(s.get("word") or "").lower(), s.get("role") or "subject")
        except Exception:
            pass
    out = []
    for w in words or []:
        word = str(w or "").strip()
        if not word:
            continue
        role = roles.get(word.lower(), "")
        if not role and kw_mod.is_generic_word(word):
            role = "intent"
        k = {"word": word, "score": 1.0 if role else 0.8, "weight": 1.0 if role else 0.8,
             "type": "concept", "count": 1}
        if role:
            k["role"] = role
        out.append(k)
    return out


def preview_text(text: str) -> dict:
    """文字线索的"调查前确认关键词"：把识别出的主体 / 关键词摆出来给用户改。"""
    text = (text or "").strip()
    if not text:
        return {"items": []}
    settings = get_settings()
    limit = int(settings.get("max_keywords") or 12)
    content, kws = extract_main_keywords(text, "text", limit)
    intents = kw_mod.detect_intents(text)
    if content.get("intent"):
        intents = list(dict.fromkeys(list(intents) + [content["intent"]]))
    return {
        "items": [{
            "index": 0,
            "name": "文字线索",
            "ocr_text": text[:1500],
            "keywords": kws,
            "title": content.get("title") or "",
            "intents": intents,
        }]
    }


def _extract(clue_type: str, clue: str, image_bytes: bytes = None) -> dict:
    """从线索里提取关键词与意图。"""
    settings = get_settings()
    limit = int(settings.get("max_keywords") or 12)
    lang = settings.get("ocr_lang") or "chi_sim+eng"
    ocr_text = ""
    image_path = ""
    if clue_type == "image" and image_bytes:
        name = "event_" + str(int(time.time() * 1000)) + ".png"
        try:
            (UPLOAD_DIR / name).write_bytes(image_bytes)
            image_path = name
        except Exception:
            image_path = ""
        ocr = ocr_mod.ocr_image(image_bytes, lang)
        ocr_text = ocr.get("text") or ""
        text = ocr_text
    elif clue_type == "url":
        text = ""
        try:
            page = reader_mod.fetch_page(clue)
            text = (page.get("title") or "") + "\n" + (page.get("text") or "")
            ocr_text = (page.get("text") or "")[:6000]
        except Exception as exc:
            text = clue
            ocr_text = ""
    else:
        text = clue or ""
        ocr_text = ""
    # 先抓"主要内容"：截图里真正有信息量的只有 @账号 / 《片名》 / 集数标题 / 合集，
    # 界面词（热点 直播 商城 全屏）一律不算内容。
    content, keywords = extract_main_keywords(text, clue_type, limit)
    intents = kw_mod.detect_intents(text)
    if content.get("intent"):
        intents = list(dict.fromkeys(list(intents) + [content["intent"]]))
    if job_mod.detect(text):
        # 这是一份招聘 JD，不是找软件：换一条调查管线
        intents = list(dict.fromkeys(list(intents) + ["job"]))
    if llm_mod.available() and text:
        try:
            cloud = llm_mod.analyze_text(text[:6000])
            merged = list(keywords)
            seen = {k["word"].lower() for k in keywords}
            for k in cloud.get("keywords") or []:
                w = str(k.get("word") or "").strip()
                if w and w.lower() not in seen:
                    merged.append({"word": w, "score": float(k.get("score") or 0.6), "type": k.get("type") or "term"})
                    seen.add(w.lower())
            merged.sort(key=lambda x: -float(x.get("score") or 0))
            keywords = merged[:limit]
            intents = list(dict.fromkeys(intents + list(cloud.get("intents") or [])))
        except Exception:
            pass
    return {
        "keywords": keywords,
        "intents": intents,
        "ocr_text": ocr_text,
        "image_path": image_path,
        "title_hint": content.get("title") or "",
    }


def create_from_clue(
    clue_type: str = "text",
    clue: str = "",
    image_bytes: bytes = None,
    sources: list = None,
    priority: str = "normal",
    due_at: float = 0,
    title: str = "",
    custom: str = "",
    tags: list = None,
    confirm: list = None,
) -> dict:
    """登记线索并立即开始自动调查。"""
    if clue_type not in ("text", "image", "url"):
        clue_type = "text"
    extracted = _extract(clue_type, clue, image_bytes)
    # 用户在确认框里定下的关键词：直接用确认结果
    confirmed = [str(t).strip() for t in (confirm or []) if str(t or "").strip()]
    if confirmed:
        extracted["keywords"] = _confirmed_keywords(
            confirmed, clue, clue_type, extracted.get("keywords") or []
        )
    user_words = [str(t).strip() for t in (tags or []) if str(t or "").strip()]
    if user_words:
        extracted["keywords"] = _merge_user_keywords(
            extracted["keywords"], user_words, [], 12
        )
        extracted["intents"] = list(dict.fromkeys(
            list(extracted["intents"]) + kw_mod.detect_intents(" ".join(user_words))
        ))
    if not extracted["keywords"]:
        raise ValueError("没能从线索里提取到关键词，请补充描述或换一张更清晰的截图")
    final_title = (title or "").strip() or extracted.get("title_hint") or auto_title(extracted["keywords"], clue)
    eid = create_event(
        title=final_title,
        clue_type=clue_type,
        clue=clue[:4000],
        ocr_text=extracted["ocr_text"][:8000],
        image_path=extracted["image_path"],
        keywords=extracted["keywords"],
        sources=sources or [],
        intents=extracted["intents"],
        status=STATUS_OPEN,
        priority=priority if priority in ("low", "normal", "high", "urgent") else "normal",
        due_at=due_at or 0,
        stage="排队中",
    )
    add_event_log(eid, "created", "线索已登记：%s（%d 个关键词）" % (final_title, len(extracted["keywords"])))
    if custom:
        add_event_log(eid, "custom", "自定义检索要求：" + custom[:200])
    start_investigation(eid, custom=custom)
    return get_event(eid)


def link_related(eid_a: str, eid_b: str, reason: str = "", tokens=None) -> None:
    """建立双向引用：A 里提到 B，B 里也提到 A。"""
    tokens = list(tokens or [])
    for self_id, other_id in ((eid_a, eid_b), (eid_b, eid_a)):
        ev = get_event(self_id)
        if not ev:
            continue
        rel = list(ev.get("related") or [])
        if any(isinstance(x, dict) and x.get("id") == other_id for x in rel):
            continue
        other = get_event(other_id) or {}
        rel.append({
            "id": other_id,
            "title": other.get("title") or "",
            "reason": reason,
            "tokens": tokens[:6],
        })
        update_event(self_id, related=rel)


def _norm_tags(tags) -> dict:
    """用户指定的关键词：{"0": ["电影"], "2": ["电影","韩影"]} 或 [["电影"], ...] 都收。"""
    out: dict = {}
    if isinstance(tags, dict):
        for k, v in tags.items():
            if isinstance(v, str):
                v = [v]
            words = [str(w).strip() for w in (v or []) if str(w or "").strip()]
            if words:
                out[str(k)] = words
    elif isinstance(tags, (list, tuple)):
        for i, v in enumerate(tags):
            if isinstance(v, str):
                v = [v]
            words = [str(w).strip() for w in (v or []) if str(w or "").strip()]
            if words:
                out[str(i)] = words
    return out


def _norm_images(images) -> list:
    """图片入参统一成 [(bytes, 文件名), ...]；文件名里常常带时间戳，是重要线索。"""
    out = []
    for it in images or []:
        if isinstance(it, dict):
            data, name = it.get("data") or b"", it.get("name") or it.get("filename") or ""
        elif isinstance(it, (tuple, list)):
            data = it[0] if it else b""
            name = it[1] if len(it) > 1 else ""
        else:
            data, name = it or b""
        if data:
            out.append((data, str(name or "")))
    return out


def _merge_user_keywords(base: list, user_words: list, group_words: list, limit: int = 12) -> list:
    """把用户指定的关键词放到最前面，推荐词降权跟在后面。

    用户说"电影"，这一组的关键词就该往"电影"上靠；程序自己推荐的词只作补充。
    """
    out: list = []
    seen: set = set()

    def put(word, score, role=""):
        w = str(word or "").strip()
        if not w or len(w) > 24:
            return
        low = w.lower()
        if low in seen:
            return
        seen.add(low)
        out.append({
            "word": w,
            "score": round(float(score), 4),
            "weight": round(float(score), 4),
            "type": "concept",
            "count": 1,
            "role": role,
        })

    for w in (group_words or []):
        put(w, 0.99, "user")
    for w in (user_words or []):
        put(w, 1.0, "user")
    for k in (base or []):
        w = k.get("word") if isinstance(k, dict) else str(k)
        role = k.get("role") if isinstance(k, dict) else ""
        put(w, 0.35, role or "")
    return out[: max(1, int(limit or 12))]


def _ocr_cached(data: bytes, lang: str) -> dict:
    """OCR 一次就够：推荐阶段和提交阶段用同一份文本（按图片哈希缓存）。"""
    return ocr_mod.ocr_image_cached(data, lang)


def preview_images(images=None, limit: int = 0) -> dict:
    """上传后先给用户确认关键词：识别结果 + 标出低置信的词（多半识别错了）。

    这一步只识别不建事件；确认后再走 create_batch。
    """
    images = _norm_images(images)
    settings = get_settings()
    lim = int(limit or settings.get("max_keywords") or 12)
    lang = settings.get("ocr_lang") or "chi_sim+eng"
    items = []
    for i, (data, orig_name) in enumerate(images):
        ocr = _ocr_cached(data, lang)
        text = ocr.get("text") or ""
        content, kws = extract_main_keywords(text, "image", lim)
        items.append({
            "index": i,
            "name": orig_name or ("截图 %d" % (i + 1)),
            "ocr_text": text[:1500],
            "keywords": _mark_low(kws, ocr.get("low")),
            "title": content.get("title") or "",
            "intents": kw_mod.detect_intents(text),
        })
    return {"items": items}


def _mark_low(kws: list, low_segments) -> list:
    """把落在低置信词段里的关键词标出来，让人一眼看出哪个可能识别错了。"""
    segs = [str(s.get("word") or s) for s in (low_segments or []) if str(s.get("word") or s).strip()]
    out = []
    for k in kws or []:
        kk = dict(k) if isinstance(k, dict) else {"word": str(k)}
        w = str(kk.get("word") or "")
        kk["low"] = any((w and (w in seg or seg in w)) for seg in segs)
        out.append(kk)
    return out


def create_batch(
    images=None,
    texts=None,
    sources: list = None,
    priority: str = "normal",
    custom: str = "",
    title: str = "",
    tags=None,
    group_tags=None,
    confirm=None,
) -> dict:
    """批量登记线索：OCR -> 自动分组 -> 建事件 -> 组间双向引用 -> 并行调查。

    images: [bytes, ...]   截图
    texts:  [str, ...]     文字线索（每行一条）
    tags:   {序号: [词]}   用户给某张图指定的关键词
    group_tags: [词]       用户给整组指定的关键词（所有图都带）
    """
    images = _norm_images(images)
    texts = [(t or "").strip() for t in (texts or []) if (t or "").strip()]
    if not images and not texts:
        raise ValueError("没有收到任何线索")
    batch_id = uuid.uuid4().hex[:12]
    settings = get_settings()
    limit = int(settings.get("max_keywords") or 12)
    lang = settings.get("ocr_lang") or "chi_sim+eng"

    tags = _norm_tags(tags)
    confirm = _norm_tags(confirm)
    group_tags = [str(t).strip() for t in (group_tags or []) if str(t or "").strip()]

    items = []
    for i, (data, orig_name) in enumerate(images):
        name, ctype = _save_image(data, "batch%s_%d" % (batch_id, i))
        ocr = _ocr_cached(data, lang)
        text = ocr.get("text") or ""
        stem = _file_stem(orig_name)
        # 文件名只用来找时间线索，不混进关键词（"Screenshot_xxx" 是噪声词）
        hint_text = text + ("\n" + stem if stem else "")
        # 截图：先抓"主要内容"，界面词不算内容
        content, kws = extract_main_keywords(text, "image", limit)
        if not kws and stem:
            kws = kw_mod.extract_keywords(stem, topn=limit) or [{"word": stem[:40], "score": 0.8, "type": "term"}]
        # 用户在确认框里改过的词：直接用确认结果，不再用识别结果
        confirmed = list(confirm.get(str(i)) or []) + list(confirm.get(i) or [])
        if confirmed:
            kws = [{"word": w, "score": 0.9, "type": "term"} for w in confirmed]
        intents = kw_mod.detect_intents(text)
        if content.get("intent"):
            intents = list(dict.fromkeys(list(intents) + [content["intent"]]))
        if job_mod.detect(text):
            intents = list(dict.fromkeys(list(intents) + ["job"]))
        # 用户指定的词主导这一张（组词 + 本图词）
        my_words = list(tags.get(str(i)) or []) + list(tags.get(i) or [])
        if my_words or group_tags:
            kws = _merge_user_keywords(kws, my_words, group_tags, limit)
            # 用户写的词也参与意图判定：指定"电影"就走影视资源那条线
            intents = list(dict.fromkeys(
                list(intents) + kw_mod.detect_intents(" ".join(list(group_tags) + list(my_words)))
            ))
        items.append({
            "index": i, "kind": "image", "text": text, "keywords": kws,
            "time_hint": cluster_mod.extract_time_hint(hint_text),
            "intents": intents, "image_path": name, "image_type": ctype,
            "image_name": orig_name or ("截图 %d" % (i + 1)),
            "user_words": my_words,
            "content_title": content.get("title") or "",
        })
    for j, t in enumerate(texts):
        content, kws = extract_main_keywords(t, "text", limit)
        intents = kw_mod.detect_intents(t)
        if content.get("intent"):
            intents = list(dict.fromkeys(list(intents) + [content["intent"]]))
        if job_mod.detect(t):
            intents = list(dict.fromkeys(list(intents) + ["job"]))
        items.append({
            "index": len(images) + j, "kind": "text", "text": t, "keywords": kws,
            "time_hint": cluster_mod.extract_time_hint(t),
            "intents": intents, "image_path": "", "image_type": "", "image_name": "",
        })

    # 云端模型可用时补一版关键词
    if llm_mod.available():
        for it in items:
            if not it["text"]:
                continue
            try:
                cloud = llm_mod.analyze_text(it["text"][:4000])
            except Exception:
                continue
            seen = {k["word"].lower() for k in it["keywords"]}
            for k in cloud.get("keywords") or []:
                w = str(k.get("word") or "").strip()
                if w and w.lower() not in seen:
                    it["keywords"].append({"word": w, "score": float(k.get("score") or 0.6), "type": "term"})
                    seen.add(w.lower())
            it["intents"] = list(dict.fromkeys(list(it["intents"]) + list(cloud.get("intents") or [])))
            it["keywords"].sort(key=lambda x: -float(x.get("score") or 0))
            it["keywords"] = it["keywords"][:limit]

    res = cluster_mod.group(items)
    groups = res["groups"]
    relations = res["relations"]

    # ---- 建事件 ----
    ev_ids = []
    for g in groups:
        members = [items[i] for i in g["members"]]
        kws = g["keywords"]
        intents = []
        for m in members:
            for it in m["intents"]:
                if it not in intents:
                    intents.append(it)
        has_image = any(m["image_path"] for m in members)
        ocr_text = "\n".join((m["text"] or "") for m in members if m["text"])[:8000]
        clue_text = "\n".join(m["text"] for m in members if m["kind"] == "text")[:4000]
        # 用户指定的词：组词 + 本组成员的指定词
        user_words = []
        for m in members:
            for w in (m.get("user_words") or []):
                if w not in user_words:
                    user_words.append(w)
        for w in group_tags:
            if w not in user_words:
                user_words.append(w)
        custom_title = (title or "").strip()
        if custom_title and (len(groups) == 1 or user_words):
            gtitle = custom_title
        elif user_words:
            # 标题以用户指定的词打头，后面接这张图本身的内容
            rest = [str(k.get("word") or "") for k in kws
                    if str(k.get("word") or "") not in user_words]
            gtitle = " / ".join((user_words[:2] + rest[:2]))[:70]
        else:
            gtitle = g["title"]
        if custom_title and not user_words and len(groups) > 1:
            gtitle = g["title"]
        if not custom_title and not user_words:
            # 组里能识别出"主要内容"就用它当标题（"发布者 · 作品"），比词表拼的好看
            for m in members:
                if m.get("content_title"):
                    gtitle = m["content_title"]
                    break
        eid = create_event(
            title=gtitle,
            clue_type="image" if has_image else "text",
            clue=clue_text,
            ocr_text=ocr_text,
            image_path=next((m["image_path"] for m in members if m["image_path"]), ""),
            keywords=kws,
            sources=sources or [],
            intents=intents,
            status=STATUS_OPEN,
            priority=priority if priority in ("low", "normal", "high", "urgent") else "normal",
            due_at=0,
            stage="排队中",
            related=[],
            batch=batch_id,
            time_hint=(g["time_hint"] or {}).get("label", ""),
        )
        for ordi, m in enumerate(members):
            if m["image_path"]:
                add_event_image(eid, m["image_path"], ordi, m["image_name"])
        add_event_log(
            eid, "created",
            "批量线索已登记：%d 张截图合并为 1 个事件（%s）" % (len(members), "、".join(
                cluster_mod.word_list(kws)[:4])),
        )
        if (g["time_hint"] or {}).get("label"):
            add_event_log(eid, "detected", "时间线索：" + g["time_hint"]["label"])
        ev_ids.append(eid)

    # ---- 组间双向引用 ----
    for r in relations:
        a = ev_ids[r["a"]]
        b = ev_ids[r["b"]]
        link_related(a, b, r.get("reason") or "", r.get("tokens") or [])
        add_event_log(a, "related", "与《%s》互相关联：%s" % (
            (get_event(b) or {}).get("title") or b, r.get("reason") or ""))
        add_event_log(b, "related", "与《%s》互相关联：%s" % (
            (get_event(a) or {}).get("title") or a, r.get("reason") or ""))

    # ---- 调查 ----
    for eid in ev_ids:
        start_investigation(eid, custom=custom, batch_mode=len(ev_ids) > 1)

    return {
        "batch": batch_id,
        "groups": len(groups),
        "items": len(items),
        "relations": len(relations),
        "events": [get_event(eid) for eid in ev_ids],
        "links": [
            {
                "a": ev_ids[r["a"]], "b": ev_ids[r["b"]],
                "a_title": (get_event(ev_ids[r["a"]]) or {}).get("title") or "",
                "b_title": (get_event(ev_ids[r["b"]]) or {}).get("title") or "",
                "reason": r.get("reason") or "", "tokens": r.get("tokens") or [],
            }
            for r in relations
        ],
    }


def start_investigation(eid: str, custom: str = "", batch_mode: bool = False) -> None:
    threading.Thread(target=_investigate, args=(eid, custom, batch_mode), daemon=True).start()


def _investigate(eid: str, custom: str = "", batch_mode: bool = False) -> None:
    ev = get_event(eid)
    if not ev:
        return
    update_event(eid, status=STATUS_INVESTIGATING, progress=2, stage="开始检索", error="")
    add_event_log(eid, "investigating", "平台开始自动调查")

    # 老事件可能是在旧策略下登记的，这里按线索原文重新判定一次线索类型
    intents = list(ev.get("intents") or [])
    clue_text = ev.get("ocr_text") or ev.get("clue") or ""
    if "job" not in intents and job_mod.detect(clue_text):
        intents = list(dict.fromkeys(intents + ["job"]))
        update_event(eid, intents=intents)
        add_event_log(eid, "detected", "识别为岗位 JD，改用岗位评估流程")

    # 按线索原文重新给关键词定性：主体词（片名 / 产品名 / 专名）提到前面，
    # 泛词标成意图信号。只增不删——老关键词一条不丢，只是换个位置和身份。
    rescoped = _rescope_keywords(ev)
    if rescoped and rescoped != list(ev.get("keywords") or []):
        update_event(eid, keywords=rescoped)
        ev = get_event(eid) or ev
        add_event_log(
            eid, "updated",
            "按线索原文重新定性关键词：%s" % "、".join(
                str(k.get("word") or "") for k in rescoped[:6] if isinstance(k, dict)),
        )
    # 标题也是老关键词拼出来的（"文件 / 传输 / SyncPilot / 手机"），换成主体
    new_title = _auto_title_for(ev)
    if new_title and new_title != (ev.get("title") or ""):
        update_event(eid, title=new_title)
        ev = get_event(eid) or ev
        add_event_log(eid, "updated", "标题更新：" + new_title)
    # 意图重判：媒体 / 资源 / 银行 / 生活，决定查哪些渠道、给不给安装命令。
    # 按线索原文重算，不是在老意图上叠加——老规则判出来的"资源"是过期垃圾，
    # 会把 GitHub 这类渠道误挡掉，SyncPilot 就搜不到官方仓库了。
    re_intents = kw_mod.detect_intents(clue_text)
    content_intent = ""
    try:
        content_intent = (content_mod.detect_content(clue_text) or {}).get("intent") or ""
    except Exception:
        content_intent = ""
    fresh = list(re_intents)
    if content_intent and content_intent not in fresh:
        fresh.append(content_intent)
    if job_mod.detect(clue_text) and "job" not in fresh:
        fresh.append("job")
    if clue_text.strip():
        new_intents = fresh
    else:
        new_intents = list(intents)
    if new_intents != intents:
        update_event(eid, intents=new_intents)
        ev = get_event(eid) or ev
        intents = new_intents
        add_event_log(eid, "detected", "识别意图：" + ("、".join(new_intents) or "（无）"))

    def on_progress(progress: int, stage: str) -> None:
        update_event(eid, progress=progress, stage=stage)

    workers = None
    if batch_mode:
        from app.config import MAX_WORKERS

        # 批量上传时多个事件同时调查，压低单事件并发度，别把内存打满
        workers = max(2, min(MAX_WORKERS, 6))
    try:
        with _INVESTIGATE_SEM:
            if "job" in intents:
                result = _run_job_research(ev, custom, on_progress, workers)
            else:
                result = collect_mod.run_collection(
                    keywords=ev.get("keywords") or [],
                    custom_text=custom,
                    sources=ev.get("sources") or [],
                    intents=intents,
                    title=ev.get("title") or "",
                    on_progress=on_progress,
                    workers=workers,
                )
    except Exception as exc:
        # 页面只显示中文提示，原始异常写日志（时间线里也留一份）
        add_event_log(eid, "error", "调查失败：" + str(exc)[:300])
        update_event(eid, status=STATUS_AWAITING, error=errors_mod.friendly(str(exc), "调查失败了，请点「重新调查」"),
                     stage="调查失败", progress=100)
        add_event_log(eid, "error", "调查失败：" + str(exc)[:200])
        notify_mod.notify(eid, "调查失败 · " + (ev.get("title") or ""),
                        errors_mod.friendly(str(exc), "检索过程中出错了，请点「重新调查」再试一次"), kind="error")
        return

    digest, summary = build_digest(ev, result)
    update_event(
        eid,
        status=STATUS_AWAITING,
        progress=100,
        stage="报告已送达，等待你处理",
        report=result,
        digest=digest,
        summary=summary,
        notified_at=time.time(),
        error="",
    )
    add_event_log(
        eid,
        "reported",
        "调查完成：%d 条资料，报告已送达，等待你正式处理" % len(result.get("hits") or []),
    )
    notify_mod.notify(
        eid,
        "报告已送达 · " + (ev.get("title") or ""),
        summary,
        kind="report",
    )
    add_history("report", ev.get("title") or eid, event_id=eid,
                detail="%d 条资料" % len(result.get("hits") or []))

    # 链接推送：查到的每条链接单独发一份到配置的 webhook（后台发，不拖慢调查）
    hits = result.get("hits") or []
    if hits:
        def _push_links():
            try:
                out = notify_mod.push_links(eid, ev.get("title") or "", hits)
                if out.get("sent"):
                    add_event_log(eid, "reported", "已推送 %d 条链接到 webhook" % out["sent"])
            except Exception:
                pass

        threading.Thread(target=_push_links, daemon=True).start()


def _run_job_research(ev: dict, custom: str, on_progress=None, workers=None) -> dict:
    """岗位线索调查：不查包仓库，改查这个岗位要学什么、找什么参考。"""
    parsed = job_mod.parse(ev.get("ocr_text") or ev.get("clue") or "")
    plan = job_mod.learning_plan(parsed)
    topics = []
    for item in plan:
        for t in item.get("topics") or []:
            if t not in topics:
                topics.append(t)
    topics = topics[:8]
    if not topics:
        topics = [((parsed.get("role") or "岗位") + " 能力 准备").strip()]
    kws = [{"word": t, "score": 1.0, "type": "term", "weight": 1.0, "count": 1} for t in topics]
    result = collect_mod.run_collection(
        keywords=kws,
        custom_text=custom,
        sources=list(JOB_SOURCES),
        intents=["job"],
        title=ev.get("title") or "",
        on_progress=on_progress,
        workers=workers,
    )
    # 岗位报告不出现「安装命令 / 下载地址」这种对求职没用的东西
    result["software"] = {"installs": [], "downloads": []}
    result["job"] = {
        "parsed": {k: v for k, v in parsed.items() if k != "raw"},
        "assessment": job_mod.assess(parsed),
        "plan": plan,
        "prep": job_mod.preparation(parsed),
    }
    return result


def _ambiguity_note(result: dict) -> str:
    """同名项目提示：主体词命中了好几个不同的项目，提醒用户确认。"""
    amb = (result or {}).get("ambiguous") or []
    parts = []
    for a in amb:
        w = str(a.get("word") or "")
        n = int(a.get("targets") or 0)
        if w and n:
            parts.append("「%s」有 %d 个同名项目" % (w, n))
    return "；".join(parts)


def _media_digest(ev: dict, result: dict) -> tuple:
    """影视 / 资源类报告：只给"哪里能看、哪里能下"，不出现安装命令。"""
    hits = result.get("hits") or []
    stats = result.get("stats") or {}
    kws = ev.get("keywords") or []
    roles = {}
    for k in kws:
        if isinstance(k, dict) and k.get("role"):
            roles.setdefault(k["role"], k.get("word") or "")
    title = ev.get("title") or ev.get("id") or ""
    lines = ["# 资源调查报告 · " + str(title), ""]
    lines.append("- 主要内容: " + ("、".join(
        (k.get("word") if isinstance(k, dict) else str(k)) for k in kws[:6]) or "-"))
    if roles.get("work"):
        lines.append("- 作品: " + roles["work"])
    if roles.get("channel"):
        lines.append("- 发布者: " + roles["channel"])
    if roles.get("series"):
        lines.append("- 系列: " + roles["series"])
    if roles.get("genre"):
        lines.append("- 题材: " + roles["genre"])
    counts = {}
    for h in hits:
        counts[h.get("type")] = counts.get(h.get("type"), 0) + 1
    type_text = " / ".join(
        "%s %d" % (label, counts.get(key, 0))
        for key, label in (("resource", "影视资源"), ("video", "视频"), ("web", "网页"), ("docs", "文档"))
        if counts.get(key)
    ) or "无"
    per_source = stats.get("per_source") or {}
    live_chans = [k for k, v in per_source.items() if v]
    openable = len([h for h in hits if h.get("url")])
    lines.append("- 命中条数: %d" % len(hits))
    lines.append("- 分布: " + type_text)
    lines.append("- 渠道: " + ", ".join(live_chans) + "（%d 个渠道出了结果）" % len(live_chans))
    lines.append("- 可直接打开的链接: %d 条" % openable)
    amb_note = _ambiguity_note(result)
    if amb_note:
        lines.append("- 注意: " + amb_note + "，请确认是哪一个")
    lines.append("")
    queries = result.get("queries") or []
    if queries:
        lines.append("## 用过的检索式")
        lines.append("")
        for q in queries[:10]:
            lines.append("- " + str(q))
        lines.append("")
    res_hits = [h for h in hits if h.get("type") == "resource"]
    other = [h for h in hits if h.get("type") != "resource"]
    lines.append("## 资源链接（%d）" % len(res_hits))
    lines.append("")
    if res_hits:
        for it in res_hits[:20]:
            lines.append("- [" + str(it.get("title") or it.get("url")) + "](" + str(it.get("url")) + ")"
                         + "  _(" + str(it.get("source")) + ")_")
            if it.get("snippet"):
                lines.append("  - " + str(it["snippet"])[:150])
    else:
        lines.append("- 暂未找到明确的下载/网盘链接，下面是相关页面")
    lines.append("")
    lines.append("## 相关页面（%d）" % len(other))
    lines.append("")
    for it in other[:20]:
        extra = "  匹配：" + "、".join(it.get("matched") or []) if it.get("matched") else ""
        lines.append("- [" + str(it.get("title")) + "](" + str(it.get("url")) + ")"
                     + "  _(" + str(it.get("source")) + " · " + str(it.get("type_label") or "") + ")_" + extra)
        if it.get("snippet"):
            lines.append("  - " + str(it["snippet"])[:150])
    lines.append("")
    digest = "\n".join(lines)
    summary = "找到 %d 条相关结果（%s），%d 条带可直接打开的链接；其中 %d 条是网盘/磁力资源链接（%d 个渠道出了结果）。" % (
        len(hits), type_text, openable, len(res_hits), len(live_chans))
    if amb_note:
        summary += " ⚠️ " + amb_note + "，请确认是哪一个。"
    top = [h.get("title") for h in (res_hits or hits)[:3]]
    if top:
        summary += " 重点：" + "；".join(str(t)[:40] for t in top)
    return digest, summary


def build_digest(ev: dict, result: dict) -> tuple:
    """生成报告正文(markdown)与一句话结论。"""
    if "job" in (ev.get("intents") or []) or job_mod.detect(ev.get("ocr_text") or ev.get("clue") or ""):
        parsed = job_mod.parse(ev.get("ocr_text") or ev.get("clue") or "")
        return job_mod.build_digest(ev, parsed, result.get("hits") or [])
    if any(i in ("media", "resource") for i in (ev.get("intents") or [])):
        return _media_digest(ev, result)
    hits = result.get("hits") or []
    groups = result.get("groups") or {}
    software = result.get("software") or {}
    stats = result.get("stats") or {}
    kws = ev.get("keywords") or []
    kw_text = "、".join((k.get("word") if isinstance(k, dict) else str(k)) for k in kws[:8]) or "-"

    counts = {}
    for h in hits:
        counts[h.get("type")] = counts.get(h.get("type"), 0) + 1
    type_text = " / ".join(
        "%s %d" % (label, counts.get(key, 0))
        for key, label in (
            ("deployment", "部署"), ("tutorial", "教程"), ("source_code", "源码"),
            ("package", "软件包"), ("model", "模型"), ("video", "视频"),
            ("resource", "影视资源"), ("discussion", "问答"), ("web", "网页"),
        )
        if counts.get(key)
    ) or "无"

    lines = []
    lines.append("# 调查报告 · " + (ev.get("title") or ev.get("id") or ""))
    lines.append("")
    lines.append("- 线索类型: " + str(ev.get("clue_type") or "text"))
    lines.append("- 关键词: " + kw_text)
    live_chans = [k for k, v in (stats.get("per_source") or {}).items() if v]
    amb_note = _ambiguity_note(result)
    lines.append("- 素材条数: %d" % len(hits))
    lines.append("- 分布: " + type_text)
    lines.append("- 渠道: " + ", ".join(live_chans) + "（%d 个渠道出了结果）" % len(live_chans))
    if amb_note:
        lines.append("- 注意: " + amb_note + "，请确认是哪一个")
    lines.append("")
    if ev.get("clue_type") == "url" and ev.get("clue"):
        lines.append("## 线索链接")
        lines.append("")
        lines.append(str(ev["clue"]))
        lines.append("")
    if ev.get("ocr_text"):
        lines.append("## 线索原文（节选）")
        lines.append("")
        lines.append("    " + str(ev["ocr_text"])[:1200].replace("\n", "\n    "))
        lines.append("")
    related = ev.get("related") or []
    if related:
        lines.append("## 相关主题")
        lines.append("")
        for r in related:
            if not isinstance(r, dict):
                continue
            note = "（%s）" % r.get("reason") if r.get("reason") else ""
            lines.append("- **" + str(r.get("title") or r.get("id") or "") + "**" + note)
        lines.append("")
    if hits:
        # 最相关的排在最前面（报告开头就给结论，别让人翻到"源码"那一栏才看到）
        lines.append("## 最相关的结果（前 10）")
        lines.append("")
        for it in hits[:10]:
            extra = "  匹配：" + "、".join(it.get("matched") or []) if it.get("matched") else ""
            lines.append("- [" + str(it.get("title")) + "](" + str(it.get("url")) + ")"
                         + "  _(" + str(it.get("source")) + " · " + str(it.get("type_label") or "") + ")_" + extra)
            if it.get("snippet"):
                lines.append("  - " + str(it["snippet"])[:150])
        lines.append("")
    if software.get("installs"):
        lines.append("## 获取软件 / 安装命令")
        lines.append("")
        for item in software["installs"][:15]:
            cmd = item.get("command")
            title = item.get("title") or ""
            url = item.get("url") or ""
            note = item.get("note") or ""
            line = "- `" + str(cmd) + "`"
            if title:
                line += " — [" + title + "]" + ("(" + url + ")" if url else "")
            if note:
                line += "\n  - " + str(note)
            lines.append(line)
        lines.append("")
    if software.get("downloads"):
        lines.append("## 源码仓库发布包")
        lines.append("")
        for d in software["downloads"][:6]:
            lines.append("- **" + str(d.get("repo")) + "** " + str(d.get("tag") or "") + " " + str(d.get("url") or ""))
        lines.append("")
    for key in TYPE_ORDER:
        items = groups.get(key) or []
        if not items:
            continue
        label = {"deployment": "部署", "tutorial": "教程", "source_code": "源码", "software": "软件下载",
                 "package": "软件包", "model": "模型/数据集", "video": "视频教程", "discussion": "问答讨论",
                 "docs": "文档", "web": "网页"}.get(key, key)
        lines.append("## " + label + "（" + str(len(items)) + "）")
        lines.append("")
        for it in items[:12]:
            extra = ("  匹配：" + "、".join(it.get("matched") or [])) if it.get("matched") else ""
            lines.append("- [" + str(it.get("title")) + "](" + str(it.get("url")) + ")  _(" + str(it.get("source")) + ")_" + extra)
            if it.get("snippet"):
                lines.append("  - " + str(it["snippet"])[:150])
        lines.append("")
    digest = "\n".join(lines)

    top = [h.get("title") for h in hits[:3]]
    summary = "共 %d 条相关资料（%s），覆盖 %d 个渠道。" % (len(hits), type_text, len(live_chans))
    if amb_note:
        summary += " ⚠️ " + amb_note + "，请确认是哪一个。"
    if top:
        summary += " 重点：" + "；".join(str(t)[:40] for t in top)
    rel = ev.get("related") or []
    if rel:
        summary += " 关联主题 %d 个：%s。" % (
            len(rel), "、".join(str(r.get("title") or "")[:16] for r in rel[:3] if isinstance(r, dict)))
    if llm_mod.available():
        try:
            brief = llm_mod.summarize(digest[:8000], ev.get("clue") or "", max_bullets=4)
            if brief.get("summary"):
                summary = brief["summary"] + "（共 %d 条资料）" % len(hits)
        except Exception:
            pass
    return digest, summary


def resolve_event(eid: str, note: str = "", status: str = STATUS_RESOLVED) -> dict:
    ev = get_event(eid)
    if not ev:
        raise ValueError("事件不存在")
    if status not in (STATUS_RESOLVED, STATUS_DISMISSED):
        status = STATUS_RESOLVED
    update_event(
        eid,
        status=status,
        resolved_at=time.time(),
        resolution=note or "",
        read_at=time.time(),
        stage="已结案" if status == STATUS_RESOLVED else "已忽略",
    )
    add_event_log(
        eid,
        "resolved" if status == STATUS_RESOLVED else "dismissed",
        ("已处理并结案" if status == STATUS_RESOLVED else "已忽略") + (("：" + note) if note else ""),
    )
    notify_mod.notify(
        eid,
        ("已结案 · " if status == STATUS_RESOLVED else "已忽略 · ") + (ev.get("title") or ""),
        (note or "事件已关闭")[:200],
        kind="closed",
    )
    add_history("closed", ev.get("title") or eid, event_id=eid,
                detail=("已结案" if status == STATUS_RESOLVED else "已忽略") + (("：" + note) if note else ""))
    return get_event(eid)


def update_keywords(eid: str, words: list) -> dict:
    """改事件的关键词（增删改）。

    改完可以只保存，也可以再点"重新调查"重跑；
    收藏是按链接记的，跟关键词无关，改完重查收藏依然挂在事件上。
    """
    ev = get_event(eid)
    if not ev:
        raise ValueError("事件不存在")
    orig = {}
    for k in (ev.get("keywords") or []):
        w = (k.get("word") if isinstance(k, dict) else str(k)) or ""
        if w:
            orig[w.strip().lower()] = k
    old_words = [(k.get("word") if isinstance(k, dict) else str(k)) for k in (ev.get("keywords") or [])]
    out = []
    for w in words or []:
        word = (w.get("word") if isinstance(w, dict) else str(w)) or ""
        word = str(word).strip()
        if not word:
            continue
        if any(word.lower() == o.lower() for o in out):
            continue
        out.append(word)
    kws = []
    for w in out:
        k = orig.get(w.lower())
        kws.append(k if isinstance(k, dict) else {"word": w, "score": 0.8, "type": "term", "count": 0})
    update_event(eid, keywords=kws)
    add_event_log(
        eid, "updated",
        "关键词已修改：%s → %s" % ("、".join(old_words[:8]) or "（空）", "、".join(out[:8]) or "（空）"),
    )
    add_history("keywords", ev.get("title") or eid, event_id=eid, detail="、".join(out[:12]))
    return get_event(eid)


def reidentify_event(eid: str) -> dict:
    """按"主要内容"规则重新识别关键词（截图里到底写了什么）。"""
    ev = get_event(eid)
    if not ev:
        raise ValueError("事件不存在")
    text = ev.get("ocr_text") or ev.get("clue") or ""
    if not text.strip():
        raise ValueError("这个事件没有留下原文，没法重新识别")
    settings = get_settings()
    limit = int(settings.get("max_keywords") or 12)
    content, keywords = extract_main_keywords(text, ev.get("clue_type") or "text", limit)
    intents = kw_mod.detect_intents(text)
    if content.get("intent"):
        intents = list(dict.fromkeys(list(intents) + [content["intent"]]))
    old = [(k.get("word") if isinstance(k, dict) else str(k)) for k in (ev.get("keywords") or [])]
    new_words = [k["word"] for k in keywords]
    patch = {"keywords": keywords, "intents": intents}
    # 标题还是旧关键词拼出来的（"电影 / 图国"），一并换成主要内容
    cur_title = (ev.get("title") or "").strip()
    parts = [p.strip() for p in cur_title.replace("·", "/").split("/") if p.strip()]
    pool = set(old) | {k["word"] for k in keywords}
    auto_like = bool(parts) and all(p in pool for p in parts)
    if len(parts) == 1 and parts[0] not in pool:
        # 旧版本从垃圾关键词拼出来的标题（"Jll"/"Oryy"），也算自动生成
        auto_like = True
    if auto_like:
        patch["title"] = content.get("title") or auto_title(keywords, ev.get("clue") or "")
    update_event(eid, **patch)
    add_event_log(
        eid, "updated",
        "关键词重新识别：%s → %s" % ("、".join(old[:8]) or "（空）", "、".join(new_words[:8]) or "（空）"),
    )
    add_history("keywords", ev.get("title") or eid, event_id=eid, detail="重新识别：" + "、".join(new_words[:12]))
    return get_event(eid)


def rerun_all_events(only_pending: bool = True) -> list:
    """把待处理的事件全部重新调查一遍（改了识别规则之后用得上）。"""
    rows = list_events()
    out = []
    for row in rows:
        eid = row.get("id")
        ev = get_event(eid)
        if not ev:
            continue
        if only_pending and ev.get("status") not in (STATUS_AWAITING, STATUS_OPEN):
            continue
        update_event(eid, status=STATUS_OPEN, progress=0, stage="重新调查中", report={}, digest="", summary="", error="")
        add_event_log(eid, "rerun", "批量重新调查")
        start_investigation(eid)
        out.append(eid)
    return out


def delete_event(eid: str) -> None:
    """删事件前先把历史留档，删掉之后"历史"里还查得到。"""
    ev = get_event(eid)
    if ev:
        add_history("deleted", ev.get("title") or eid, event_id=eid,
                    detail="%d 条资料" % (ev.get("hit_count") or 0))
    from app.store import delete_event as _del

    _del(eid)


def rerun_event(eid: str) -> dict:
    """按当前策略重新调查（线索没变，报告重跑）。"""
    ev = get_event(eid)
    if not ev:
        raise ValueError("事件不存在")
    update_event(eid, status=STATUS_OPEN, progress=0, stage="重新调查中", report={}, digest="", summary="", error="")
    add_event_log(eid, "rerun", "按当前策略重新调查")
    start_investigation(eid)
    return get_event(eid)


def reopen_event(eid: str) -> dict:
    ev = get_event(eid)
    if not ev:
        raise ValueError("事件不存在")
    update_event(eid, status=STATUS_AWAITING, resolved_at=0, stage="报告已送达，等待你处理")
    add_event_log(eid, "reopened", "事件被重新打开，等待处理")
    return get_event(eid)


def mark_read(eid: str) -> dict:
    ev = get_event(eid)
    if not ev:
        raise ValueError("事件不存在")
    # 只是"看了一眼"：只记查看时间，不动更新时间
    mark_viewed(eid)
    mark_notification_read()
    return get_event(eid)


def detail(eid: str) -> dict:
    ev = get_event(eid)
    if not ev:
        raise ValueError("事件不存在")
    ev["log"] = list_event_log(eid)
    ev["images"] = list_event_images(eid)
    return ev


def overview() -> dict:
    events = list_events()
    buckets = {k: 0 for k in ("open", "investigating", "awaiting_action", "resolved", "dismissed")}
    for ev in events:
        buckets[ev.get("status")] = buckets.get(ev.get("status"), 0) + 1
    return {"total": len(events), "buckets": buckets, "labels": EVENT_STATUS_LABELS}
