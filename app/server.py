"""HTTP API + static file server for Keyword Radar."""
from __future__ import annotations

import base64
import hmac
import json
import mimetypes
import os
import re
import threading
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from app import auth as auth_mod
from app import collect as collect_mod
from app import errors as errors_mod
from app import events as events_mod
from app import keywords as kw_mod
from app import llm as llm_mod
from app import notify as notify_mod
from app import ocr as ocr_mod
from app import reader as reader_mod
from app import report as report_mod
from app.config import (
    AUTH_ENABLED,
    AUTH_PASS,
    AUTH_TOKEN,
    AUTH_USER,
    HOST,
    MAX_UPLOAD_BYTES,
    PORT,
    UPLOAD_DIR,
    WEB_DIR,
    get_settings,
    save_settings,
)
from app.providers import PROVIDERS, provider_meta
from app.store import (
    count_history,
    create_task,
    delete_task,
    get_task,
    init_db,
    list_favorites,
    list_history,
    list_tasks,
    toggle_favorite,
    update_task,
)

STATIC_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
}


def parse_multipart(body: bytes, content_type: str) -> dict:
    """解析 multipart。同名字段可能出现多次（一次上传多张图），统一收成列表。"""
    m = re.search(r"boundary=([^;]+)", content_type or "")
    if not m:
        return {}
    boundary = m.group(1).strip().strip('"').encode("utf-8")
    out: dict = {}
    for chunk in body.split(b"--" + boundary):
        if not chunk.strip() or chunk.strip() == b"--":
            continue
        if chunk.startswith(b"\r\n"):
            chunk = chunk[2:]
        if chunk.endswith(b"\r\n"):
            chunk = chunk[:-2]
        if b"\r\n\r\n" not in chunk:
            continue
        head, data = chunk.split(b"\r\n\r\n", 1)
        headers = head.decode("utf-8", "ignore")
        nm = re.search(r'name="([^"]+)"', headers)
        if not nm:
            continue
        fm = re.search(r'filename="([^"]*)"', headers)
        out.setdefault(nm.group(1), []).append({
            "filename": fm.group(1) if fm else "",
            "data": data,
            "content_type": (re.search(r"Content-Type:\s*([^\r\n]+)", headers) or [None, ""])[1],
        })
    return out


def first_part(parts: dict, *names: str) -> dict:
    """取某个字段的第一份（兼容旧的一次一个文件的调用）。"""
    for name in names:
        items = parts.get(name) or []
        if items:
            return items[0]
    return {}


def _redact_settings(s: dict) -> dict:
    """设置回显：密钥类字段永远不回显原文，也不回显尾号，只给"是否已配置"。

    接口一旦把密钥原文吐出去，浏览器历史、代理日志、抓包工具就都留了一份。
    """
    out = dict(s or {})
    llm = dict(out.get("llm") or {})
    llm["has_key"] = bool(llm.get("api_key"))
    llm["api_key"] = ""
    out["llm"] = llm
    out["has_github_token"] = bool(out.get("github_token"))
    out["github_token"] = ""
    cookies = out.get("site_cookies") or {}
    out["site_cookies"] = {str(k): bool(v) for k, v in cookies.items()} if isinstance(cookies, dict) else {}
    return out


def _mask_notify(conf: dict) -> dict:
    """通知配置回显：地址与密码都是密钥，只给"是否已配置"，不给原文也不给尾号。

    推送地址本身就是一段密钥（谁拿到谁就能往里推），公网实例上不能明文回显。
    """
    out = dict(conf or {})
    out["has_link_webhook"] = bool(out.get("link_webhook_url"))
    out["link_webhook_url"] = ""
    out["has_webhook"] = bool(out.get("webhook_url"))
    out["webhook_url"] = ""
    email = dict(out.get("email") or {})
    email["has_password"] = bool(email.get("password"))
    email["password"] = ""
    out["email"] = email
    return out


def _merge_site_cookies(incoming) -> dict:
    """合并站点 Cookie。

    "__keep__" / 脱敏串 = 保持原样；空串 = 删掉这个域名；其它 = 覆盖。
    """
    from app.store import get_setting

    cur = get_setting("site_cookies") or {}
    if not isinstance(cur, dict):
        cur = {}
    out = dict(cur)
    for dom, raw in (incoming or {}).items():
        val = str(raw or "")
        dom = str(dom).strip()
        if not dom:
            continue
        if not val:
            out.pop(dom, None)
        elif val == "__keep__" or val.startswith("*"):
            continue
        else:
            out[dom] = val
    return out


def merge_keywords(base: list, extra: list, limit: int = 16) -> list:
    merged = []
    index = {}
    for item in list(base or []) + list(extra or []):
        if isinstance(item, str):
            item = {"word": item, "score": 0.6, "type": "term"}
        word = str(item.get("word") or "").strip()
        if not word:
            continue
        score = float(item.get("score") or 0.5)
        if word in index:
            prev = merged[index[word]]
            prev["score"] = max(float(prev.get("score") or 0), score)
            if item.get("type") and prev.get("type") in (None, "term"):
                prev["type"] = item.get("type")
            continue
        index[word] = len(merged)
        merged.append(
            {
                "word": word,
                "score": round(score, 4),
                "type": item.get("type") or "term",
                "count": item.get("count") or 0,
            }
        )
    merged.sort(key=lambda x: -float(x.get("score") or 0))
    return merged[:limit]


def analyze_image_bytes(data: bytes, mime: str = "image/png", extra_text: str = "") -> dict:
    settings = get_settings()
    lang = settings.get("ocr_lang") or "chi_sim+eng"
    limit = int(settings.get("max_keywords") or 12)
    ocr = ocr_mod.ocr_image_cached(data, lang)
    text = (extra_text or "") + "\n" + (ocr.get("text") or "")
    # 推荐词用"主要内容"口径：@账号 / 《片名》 / 集数标题，不是画面上所有字
    content, kws = events_mod.extract_main_keywords(text, "image", limit)
    intents = kw_mod.detect_intents(text)
    if content.get("intent"):
        intents = list(dict.fromkeys(list(intents) + [content["intent"]]))
    summary = ""
    entities = []
    engine = "local-ocr"
    warnings = []
    if ocr.get("error"):
        warnings.append(ocr["error"])
    if llm_mod.available():
        try:
            cloud = llm_mod.analyze_image(data, mime, ocr.get("text") or "")
            kws = merge_keywords(kws, cloud.get("keywords") or [], limit)
            intents = list(dict.fromkeys(intents + list(cloud.get("intents") or [])))
            summary = cloud.get("summary") or ""
            entities = cloud.get("entities") or []
            engine = "ocr+llm"
        except Exception as exc:
            warnings.append("云端模型调用失败: " + str(exc)[:180])
    return {
        "ok": True,
        "engine": engine,
        "ocr_text": ocr.get("text") or "",
        "confidence": ocr.get("confidence") or 0,
        "keywords": kws,
        "intents": intents,
        "summary": summary,
        "entities": entities,
        "warnings": warnings,
        "suggested_queries": kw_mod.suggest_queries(kws, intents),
    }


def analyze_text_payload(text: str) -> dict:
    settings = get_settings()
    limit = int(settings.get("max_keywords") or 12)
    kws = kw_mod.extract_keywords(text, topn=limit)
    intents = kw_mod.detect_intents(text)
    summary = ""
    engine = "local-text"
    warnings = []
    if llm_mod.available():
        try:
            cloud = llm_mod.analyze_text(text)
            kws = merge_keywords(kws, cloud.get("keywords") or [], limit)
            intents = list(dict.fromkeys(intents + list(cloud.get("intents") or [])))
            summary = cloud.get("summary") or ""
            engine = "text+llm"
        except Exception as exc:
            warnings.append("云端模型调用失败: " + str(exc)[:180])
    return {
        "ok": True,
        "engine": engine,
        "ocr_text": "",
        "confidence": 0,
        "keywords": kws,
        "intents": intents,
        "summary": summary,
        "entities": [],
        "warnings": warnings,
        "suggested_queries": kw_mod.suggest_queries(kws, intents),
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "KeywordRadar/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # keep the console clean
        pass

    # ---------- helpers ----------
    def _send(self, body: bytes, content_type: str, status: int = 200, extra_headers=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj, status: int = 200, headers: dict | None = None):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send(body, "application/json; charset=utf-8", status, headers)

    def _read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return b""
        if length > MAX_UPLOAD_BYTES:
            # 截断会让 multipart 解析出错，直接拒掉并提示
            self._too_large = True
            return b""
        return self.rfile.read(length)

    def _cookie(self, name: str) -> str:
        raw = self.headers.get("Cookie") or ""
        for part in raw.split(";"):
            k, _, v = part.strip().partition("=")
            if k == name:
                return urllib.parse.unquote(v)
        return ""

    def _auth_mode(self) -> str:
        """这次请求用的哪种认证：none / token / basic / session（空 = 没通过）。"""
        if not AUTH_ENABLED:
            return "none"
        token = (self.headers.get("X-Auth-Token") or "").strip()
        if AUTH_TOKEN and hmac.compare_digest(token, AUTH_TOKEN):
            return "token"
        hdr = (self.headers.get("Authorization") or "").strip()
        if hdr.startswith("Basic ") and AUTH_USER:
            try:
                raw = base64.b64decode(hdr[6:]).decode("utf-8", "ignore")
            except Exception:
                raw = ""
            user, _, pwd = raw.partition(":")
            if hmac.compare_digest(user, AUTH_USER) and hmac.compare_digest(pwd, AUTH_PASS):
                return "basic"
        if auth_mod.verify_session(self._cookie(auth_mod.COOKIE_NAME)):
            return "session"
        return ""

    def _auth_ok(self) -> bool:
        return bool(self._auth_mode())

    def _auth_required(self) -> bool:
        """没登录：接口回 401，页面跳登录页（登录后回原地址）。"""
        if self._auth_ok():
            return False
        path = urllib.parse.urlparse(self.path).path
        if path.startswith("/api/") and path not in ("/api/login", "/api/session"):
            self._json({"error": "请先登录", "need_login": True}, 401)
            return True
        if path.startswith("/static/"):
            return True
        nxt = urllib.parse.quote(self.path)
        self._send(b"", "text/html; charset=utf-8", 302, {"Location": "/login?next=" + nxt})
        return True

    def _csrf_ok(self) -> bool:
        """会话 Cookie 做的写操作必须带自定义头：跨站表单发不出这个头。"""
        if self._auth_mode() == "session":
            return (self.headers.get("X-KR-Client") or "").strip() == "1"
        return True

    def _do_login(self):
        """登录：账号密码对就给一个签名会话 Cookie。"""
        data = self._json_body()
        user = str(data.get("user") or data.get("username") or "").strip()
        pwd = str(data.get("pass") or data.get("password") or "")
        ip = self.client_address[0] if self.client_address else "-"
        if not auth_mod.is_enabled():
            self._json({"ok": True, "enabled": False})
            return
        if auth_mod.too_many_failures(ip):
            self._json({"error": "失败次数太多，先歇一会儿再试"}, 429)
            return
        if not auth_mod.check_credentials(user, pwd):
            auth_mod.note_failure(ip)
            self._json({"error": "账号或密码不对"}, 401)
            return
        auth_mod.clear_failures(ip)
        token = auth_mod.make_session(user)
        self._json({"ok": True, "user": user}, 200, {"Set-Cookie": auth_mod.cookie_header(token)})

    def _json_body(self) -> dict:
        raw = self._read_body()
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
            return data if isinstance(data, dict) else {"data": data}
        except Exception:
            return {}

    def _static(self, rel: str):
        target = (WEB_DIR / rel).resolve()
        try:
            target.relative_to(WEB_DIR.resolve())
        except Exception:
            self._json({"error": "forbidden"}, 403)
            return
        if not target.is_file():
            self._json({"error": "not found"}, 404)
            return
        ctype = STATIC_TYPES.get(target.suffix.lower()) or mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if ctype.startswith("text/") or "javascript" in ctype or "json" in ctype:
            ctype += "; charset=utf-8"
        self._send(target.read_bytes(), ctype)

    # ---------- GET ----------
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)
        # 登录页与会话状态查询不用登录
        if path == "/login":
            self._static("login.html")
            return
        if path == "/api/session":
            mode = self._auth_mode()
            self._json({"enabled": auth_mod.is_enabled(), "authenticated": bool(mode), "mode": mode})
            return
        if self._auth_required():
            return
        try:
            if path in ("/", "/index.html"):
                self._static("index.html")
                return
            if path.startswith("/static/"):
                self._static(path[len("/static/"):])
                return
            if path == "/api/health":
                self._json(
                    {
                        "ok": True,
                        "version": "1.0",
                        "llm": llm_mod.status(),
                        "sources": len(PROVIDERS),
                    }
                )
                return
            if path == "/api/sources":
                self._json({"sources": provider_meta()})
                return
            if path == "/api/settings":
                # 密钥一律不回显（原文与尾号都不给），只给是否已配置
                self._json(_redact_settings(get_settings()))
                return
            if path == "/api/history":
                # 活动记录（细粒度，分页 + 搜索）+ 事件台账（所有事件，含已结案的）
                try:
                    page = max(1, int((query.get("page") or ["1"])[0] or 1))
                except Exception:
                    page = 1
                try:
                    size = min(200, max(10, int((query.get("size") or ["40"])[0] or 40)))
                except Exception:
                    size = 40
                q = str((query.get("q") or [""])[0] or "").strip()
                entries = list_history(limit=size, offset=(page - 1) * size, q=q)
                total = count_history(q=q)
                # 事件还在不在：删掉的别再给"打开"按钮
                alive = set()
                for ev in events_mod.list_events(limit=500):
                    alive.add(ev.get("id"))
                for it in entries:
                    if it.get("event_id"):
                        it["event_exists"] = it["event_id"] in alive
                ledger = []
                for ev in events_mod.list_events(limit=200):
                    ledger.append({
                        "kind": "event",
                        "title": ev.get("title") or ev.get("id"),
                        "event_id": ev.get("id"),
                        "url": "",
                        "detail": "%s · %d 条资料" % (ev.get("status_label") or ev.get("status") or "",
                                                   ev.get("hit_count") or 0),
                        "at": ev.get("updated_at") or ev.get("created_at") or 0,
                        "created_at": ev.get("created_at") or 0,
                        "updated_at": ev.get("updated_at") or 0,
                        "viewed_at": ev.get("viewed_at") or 0,
                        "event_exists": True,
                    })
                self._json({"tasks": list_tasks(), "entries": entries, "events": ledger,
                            "page": page, "size": size, "total": total, "q": q})
                return
            if path == "/api/favorites":
                self._json({"favorites": list_favorites()})
                return
            if path.startswith("/api/task/") or path.startswith("/api/history/"):
                tid = path.rsplit("/", 1)[-1]
                task = get_task(tid)
                if not task:
                    self._json({"error": "task not found"}, 404)
                    return
                self._json(task)
                return
            if path.startswith("/api/export/"):
                name = path.rsplit("/", 1)[-1]
                tid, _, ext = name.partition(".")
                task = get_task(tid)
                if not task:
                    self._json({"error": "task not found"}, 404)
                    return
                if ext == "md":
                    body = report_mod.to_markdown(task).encode("utf-8")
                    self._send(body, "text/markdown; charset=utf-8")
                elif ext == "json":
                    body = report_mod.to_json(task).encode("utf-8")
                    self._send(body, "application/json; charset=utf-8")
                else:
                    body = report_mod.to_html(task).encode("utf-8")
                    self._send(body, "text/html; charset=utf-8")
                return
            if path == "/api/events":
                status = (query.get("status") or [""])[0]
                self._json({"events": events_mod.list_events(status=status), "overview": events_mod.overview()})
                return
            if path.startswith("/api/events/"):
                rest = path[len("/api/events/"):]
                if rest.endswith("/images"):
                    eid = rest[: -len("/images")]
                    from app.store import list_event_images

                    self._json({"images": list_event_images(eid)})
                    return
                if rest.endswith("/image") or "/image/" in rest:
                    eid = rest.split("/")[0]
                    idx = 0
                    if "/image/" in rest:
                        try:
                            idx = int(rest.split("/image/")[1])
                        except Exception:
                            idx = 0
                    ev = events_mod.get_event(eid)
                    if not ev:
                        self._json({"error": "事件不存在"}, 404)
                        return
                    img_rel = ev.get("image_path") or ""
                    if idx > 0:
                        from app.store import list_event_images

                        imgs = list_event_images(eid)
                        if idx < len(imgs):
                            img_rel = imgs[idx].get("path") or ""
                    if not img_rel:
                        self._json({"error": "没有图片"}, 404)
                        return
                    img_file = UPLOAD_DIR / img_rel
                    if not img_file.is_file():
                        self._json({"error": "图片不存在"}, 404)
                        return
                    ctype = {
                        ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                        ".gif": "image/gif", ".webp": "image/webp",
                    }.get(img_file.suffix.lower(), "image/png")
                    self._send(img_file.read_bytes(), ctype)
                    return
                eid = rest.split("/")[0]
                if "/report." in rest:
                    _, _, fname = rest.partition("/report.")
                    ev = events_mod.get_event(eid)
                    if not ev:
                        self._json({"error": "事件不存在"}, 404)
                        return
                    ext = (fname or "md").lower()
                    if ext == "json":
                        body = json.dumps(
                            {
                                "id": ev.get("id"),
                                "title": ev.get("title"),
                                "status": ev.get("status"),
                                "created_at": ev.get("created_at"),
                                "keywords": ev.get("keywords"),
                                "summary": ev.get("summary"),
                                "digest": ev.get("digest"),
                                "report": ev.get("report"),
                            },
                            ensure_ascii=False,
                            indent=2,
                        ).encode("utf-8")
                        self._send(body, "application/json; charset=utf-8")
                    elif ext == "html":
                        self._send(report_mod.event_to_html(ev).encode("utf-8"), "text/html; charset=utf-8")
                    else:
                        self._send((ev.get("digest") or "").encode("utf-8"), "text/markdown; charset=utf-8")
                    return
                try:
                    ev = events_mod.detail(eid)
                except ValueError:
                    self._json({"error": "事件不存在"}, 404)
                    return
                self._json(ev)
                return
            if path == "/api/notifications":
                unread_only = (query.get("unread") or ["0"])[0] in ("1", "true")
                try:
                    since = float((query.get("since") or ["0"])[0] or 0)
                except Exception:
                    since = 0.0
                self._json(notify_mod.inbox(unread_only=unread_only, since=since))
                return
            if path == "/api/settings/notify":
                self._json(_mask_notify(notify_mod.channels()))
                return
            if path == "/api/keywords/suggestions":
                try:
                    n = int((query.get("limit") or ["60"])[0] or 60)
                except Exception:
                    n = 60
                from app.store import keyword_suggestions

                self._json({"suggestions": keyword_suggestions(n)})
                return

            if path == "/api/summary":
                url = (query.get("url") or [""])[0].strip()
                if not url.startswith("http"):
                    self._json({"error": "缺少有效 url"}, 400)
                    return
                try:
                    page = reader_mod.fetch_page(url)
                except Exception as exc:
                    self._json({"error": "抓取失败: " + str(exc)[:200]}, 502)
                    return
                blocked = page.get("blocked") or ""
                err = page.get("error") or ""
                body = page.get("text") or ""
                if err and not blocked:
                    blocked = err
                summ = llm_mod.summarize(body, url)
                self._json(
                    {
                        "url": url,
                        "title": page.get("title") or "",
                        "summary": summ.get("summary") or "",
                        "bullets": summ.get("bullets") or [],
                        "engine": summ.get("engine") or "",
                        "preview": body[:1200],
                        "text": body[:6000],
                        "text_len": len(body),
                        "cached": page.get("cached", False),
                        "blocked": blocked,
                        "error": err,
                    }
                )
                return
            self._json({"error": "not found"}, 404)
        except Exception as exc:
            traceback.print_exc()
            self._json({"error": errors_mod.friendly(str(exc), "服务器处理这个请求时出错了，请稍后重试")}, 500)

    # ---------- POST ----------
    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path == "/api/login":
            self._do_login()
            return
        if path == "/api/logout":
            self._json({"ok": True}, 200, {"Set-Cookie": auth_mod.clear_cookie_header()})
            return
        if self._auth_required():
            return
        if not self._csrf_ok():
            self._json({"error": "请求校验没通过，请刷新页面重试"}, 403)
            return
        self._too_large = False
        try:
            if path == "/api/analyze/image":
                ctype = self.headers.get("Content-Type") or ""
                body = self._read_body()
                if "multipart/form-data" not in ctype:
                    self._json({"error": "需要 multipart/form-data"}, 400)
                    return
                parts = parse_multipart(body, ctype)
                img = first_part(parts, "image", "file")
                data = img.get("data") or b""
                if not data:
                    self._json({"error": "没有收到图片"}, 400)
                    return
                extra = ""
                txt = first_part(parts, "text")
                if txt:
                    extra = txt["data"].decode("utf-8", "ignore")
                mime = img.get("content_type") or "image/png"
                if "png" not in mime and "jpeg" not in mime and "jpg" not in mime and "webp" not in mime:
                    mime = "image/png"
                self._json(analyze_image_bytes(data, mime, extra))
                return

            if path == "/api/analyze/text":
                data = self._json_body()
                text = str(data.get("text") or "")
                if not text.strip():
                    self._json({"error": "文本为空"}, 400)
                    return
                self._json(analyze_text_payload(text))
                return

            if path == "/api/collect":
                data = self._json_body()
                keywords = data.get("keywords") or []
                norm = []
                for k in keywords:
                    if isinstance(k, str):
                        k = {"word": k, "score": 0.7, "type": "term"}
                    if isinstance(k, dict) and k.get("word"):
                        norm.append(k)
                if not norm:
                    self._json({"error": "没有关键词"}, 400)
                    return
                sources = [s for s in (data.get("sources") or []) if s in PROVIDERS]
                title = str(data.get("title") or "")[:120]
                if not title:
                    words = [k["word"] for k in norm[:4]]
                    title = " / ".join(words)
                tid = create_task(
                    kind=str(data.get("kind") or "text"),
                    title=title,
                    input_text=str(data.get("input_text") or "")[:4000],
                    ocr_text=str(data.get("ocr_text") or "")[:8000],
                    keywords=norm,
                    queries=[],
                    sources=sources,
                    status="pending",
                )
                update_task(tid, stage="排队中", progress=1)

                def worker():
                    try:
                        collect_mod.run_collection(
                            task_id=tid,
                            keywords=norm,
                            custom_text=str(data.get("custom") or ""),
                            sources=sources,
                            intents=data.get("intents") or [],
                            title=title,
                        )
                    except Exception as exc:
                        traceback.print_exc()
                        update_task(tid, status="error", error=str(exc)[:300], stage="失败")

                threading.Thread(target=worker, daemon=True).start()
                self._json({"task_id": tid, "status": "running"})
                return

            if path == "/api/events/preview":
                # 上传后先识别一次给人确认：只识别，不建事件
                ctype = self.headers.get("Content-Type") or ""
                if "multipart/form-data" not in ctype:
                    self._json({"error": "需要 multipart/form-data"}, 400)
                    return
                if getattr(self, "_too_large", False):
                    self._json({"error": "上传内容太大（上限 %d MB）" % (MAX_UPLOAD_BYTES // 1048576)}, 413)
                    return
                parts = parse_multipart(self._read_body(), ctype)
                images = []
                for name in ("image", "images", "file", "files"):
                    for part in parts.get(name) or []:
                        data = part.get("data") or b""
                        if data:
                            images.append({"data": data, "name": part.get("filename") or ""})
                if not images:
                    self._json({"error": "没有收到图片"}, 400)
                    return
                try:
                    self._json(events_mod.preview_images(images=images))
                except Exception as exc:
                    traceback.print_exc()
                    self._json({"error": errors_mod.friendly(str(exc), "这个操作没能完成，请检查输入后再试")}, 400)
                return

            if path == "/api/events/preview-text":
                data = self._json_body()
                try:
                    self._json(events_mod.preview_text(str(data.get("text") or "")))
                except Exception as exc:
                    self._json({"error": errors_mod.friendly(str(exc), "识别失败，请检查输入")}, 400)
                return

            if path == "/api/events/batch":
                ctype = self.headers.get("Content-Type") or ""
                if "multipart/form-data" not in ctype:
                    self._json({"error": "需要 multipart/form-data"}, 400)
                    return
                if getattr(self, "_too_large", False):
                    self._json({"error": "上传内容太大（上限 %d MB）" % (MAX_UPLOAD_BYTES // 1048576)}, 413)
                    return
                parts = parse_multipart(self._read_body(), ctype)
                images = []
                for name in ("image", "images", "file", "files"):
                    for part in parts.get(name) or []:
                        data = part.get("data") or b""
                        if data:
                            images.append({"data": data, "name": part.get("filename") or ""})
                texts = []
                for part in parts.get("text") or []:
                    raw = (part.get("data") or b"").decode("utf-8", "ignore")
                    for line in raw.split("\n"):
                        if line.strip():
                            texts.append(line.strip())
                if not images and not texts:
                    self._json({"error": "没有收到图片或文字线索"}, 400)
                    return
                if len(images) > 30:
                    self._json({"error": "一次最多 30 张截图"}, 400)
                    return

                def bfield(name: str, default: str = "") -> str:
                    item = first_part(parts, name)
                    return item["data"].decode("utf-8", "ignore") if item else default

                try:
                    sources = json.loads(bfield("sources", "[]") or "[]")
                except Exception:
                    sources = []
                try:
                    tags = json.loads(bfield("tags", "{}") or "{}")
                except Exception:
                    tags = {}
                try:
                    group_tags = json.loads(bfield("group_tags", "[]") or "[]")
                except Exception:
                    group_tags = []
                try:
                    confirm = json.loads(bfield("confirm", "{}") or "{}")
                except Exception:
                    confirm = {}
                try:
                    result = events_mod.create_batch(
                        images=images,
                        texts=texts,
                        sources=sources,
                        priority=bfield("priority", "normal") or "normal",
                        custom=bfield("custom", ""),
                        title=bfield("title", ""),
                        tags=tags,
                        group_tags=group_tags,
                        confirm=confirm,
                    )
                except Exception as exc:
                    traceback.print_exc()
                    self._json({"error": errors_mod.friendly(str(exc), "这个操作没能完成，请检查输入后再试")}, 400)
                    return
                self._json(result)
                return

            if path == "/api/events":
                ctype = self.headers.get("Content-Type") or ""
                if "multipart/form-data" in ctype:
                    parts = parse_multipart(self._read_body(), ctype)
                    img = first_part(parts, "image", "file")
                    image_bytes = img.get("data") or b""

                    def field(name: str, default: str = "") -> str:
                        item = first_part(parts, name)
                        return item["data"].decode("utf-8", "ignore") if item else default

                    try:
                        sources = json.loads(field("sources", "[]") or "[]")
                    except Exception:
                        sources = []
                    try:
                        tags = json.loads(field("tags", "[]") or "[]")
                    except Exception:
                        tags = []
                    try:
                        confirm = json.loads(field("confirm", "[]") or "[]")
                    except Exception:
                        confirm = []
                    try:
                        ev = events_mod.create_from_clue(
                            clue_type=field("clue_type", "image") or "image",
                            clue=field("clue", ""),
                            image_bytes=image_bytes,
                            sources=sources,
                            priority=field("priority", "normal") or "normal",
                            title=field("title", ""),
                            custom=field("custom", ""),
                            tags=tags,
                            confirm=confirm,
                        )
                    except Exception as exc:
                        self._json({"error": errors_mod.friendly(str(exc), "这个操作没能完成，请检查输入后再试")}, 400)
                        return
                    self._json(ev)
                    return
                data = self._json_body()
                try:
                    confirm = data.get("confirm")
                    if not isinstance(confirm, list):
                        confirm = []
                    ev = events_mod.create_from_clue(
                        clue_type=str(data.get("clue_type") or "text"),
                        clue=str(data.get("clue") or ""),
                        sources=data.get("sources") or [],
                        priority=str(data.get("priority") or "normal"),
                        title=str(data.get("title") or ""),
                        custom=str(data.get("custom") or ""),
                        confirm=[str(c) for c in confirm],
                    )
                except Exception as exc:
                    self._json({"error": errors_mod.friendly(str(exc), "这个操作没能完成，请检查输入后再试")}, 400)
                    return
                self._json(ev)
                return

            if path == "/api/events/rerun-all":
                data = self._json_body()
                ids = events_mod.rerun_all_events(only_pending=bool(data.get("only_pending", True)))
                self._json({"ok": True, "count": len(ids), "ids": ids})
                return

            if path.startswith("/api/events/"):
                rest = path[len("/api/events/"):]
                eid, _, action = rest.partition("/")
                data = self._json_body()
                try:
                    if action == "resolve":
                        ev = events_mod.resolve_event(eid, str(data.get("note") or ""), "resolved")
                    elif action == "dismiss":
                        ev = events_mod.resolve_event(eid, str(data.get("note") or ""), "dismissed")
                    elif action == "reopen":
                        ev = events_mod.reopen_event(eid)
                    elif action == "rerun":
                        ev = events_mod.rerun_event(eid)
                    elif action == "read":
                        ev = events_mod.mark_read(eid)
                    elif action == "reidentify":
                        ev = events_mod.reidentify_event(eid)
                    elif action == "keywords":
                        words = data.get("keywords")
                        if not isinstance(words, list):
                            self._json({"error": "缺少 keywords"}, 400)
                            return
                        ev = events_mod.update_keywords(eid, words)
                        if data.get("rerun"):
                            events_mod.rerun_event(eid)
                    elif action == "delete":
                        events_mod.delete_event(eid)
                        self._json({"ok": True})
                        return
                    else:
                        self._json({"error": "未知操作"}, 404)
                        return
                except ValueError as exc:
                    self._json({"error": errors_mod.friendly(str(exc), "找不到对应的内容")}, 404)
                    return
                self._json(ev)
                return

            if path == "/api/notifications/read":
                data = self._json_body()
                nid = int(data.get("id") or 0)
                from app.store import mark_notification_read

                unread = mark_notification_read(nid)
                self._json({"ok": True, "unread": unread})
                return

            if path == "/api/settings/notify":
                data = self._json_body()
                data = dict(data or {})
                cur = notify_mod.channels()
                # 密钥字段：留空 = 不改；"__clear__" = 明确清空
                for _key in ("webhook_url", "link_webhook_url"):
                    _val = str(data.get(_key) or "").strip()
                    if _val == "__clear__":
                        data[_key] = ""
                    elif not _val:
                        data[_key] = cur.get(_key) or ""
                _cin = dict(data.get("email") or {})
                _email = dict(cur.get("email") or {})
                _pwd = str(_cin.get("password") or "").strip()
                _email.update({k: v for k, v in _cin.items() if k != "password"})
                if _pwd == "__clear__":
                    _email["password"] = ""
                elif not _pwd:
                    _email["password"] = cur.get("email", {}).get("password") or ""
                data["email"] = _email
                self._json(_mask_notify(notify_mod.save_channels(data)))
                return

            if path == "/api/notify/test":
                data = self._json_body()
                channel = str(data.get("channel") or "inbox")
                if channel == "webhook":
                    conf = notify_mod.channels()
                    if not conf.get("webhook_url"):
                        self._json({"error": "请先填写 Webhook 地址"}, 400)
                        return
                    try:
                        notify_mod._send_webhook(conf, "test", "关键词雷达测试通知", "这是一条测试消息，收到即代表 Webhook 配置成功。", "test")
                    except Exception as exc:
                        self._json({"error": "发送失败：" + str(exc)[:200]}, 502)
                        return
                    self._json({"ok": True})
                    return
                if channel == "link_webhook":
                    conf = notify_mod.channels()
                    if not conf.get("link_webhook_url"):
                        self._json({"error": "请先填写链接推送地址"}, 400)
                        return
                    out = notify_mod.push_links(
                        "test",
                        "关键词雷达测试",
                        [{"title": "测试链接", "url": "https://example.com/kr-test",
                          "source": "test", "snippet": "收到即代表链接推送配置成功"}],
                    )
                    if out.get("failed"):
                        self._json({"error": "发送失败：%d 条" % out.get("failed")}, 502)
                        return
                    self._json({"ok": True, "sent": out.get("sent", 0)})
                    return
                if channel == "email":
                    conf = notify_mod.channels()
                    if not (conf.get("email") or {}).get("host"):
                        self._json({"error": "请先填写 SMTP 配置"}, 400)
                        return
                    notify_mod._send_email(conf["email"], "test", "关键词雷达测试通知", "这是一封测试邮件，收到即代表 SMTP 配置成功。")
                    self._json({"ok": True})
                    return
                nid = notify_mod.notify("", "测试通知", "站内收件箱工作正常。", kind="test")
                self._json({"ok": True, "notification_id": nid.get("notification_id")})
                return

            if path == "/api/favorite":
                data = self._json_body()
                url = str(data.get("url") or "")
                if not url:
                    self._json({"error": "缺少 url"}, 400)
                    return
                self._json(
                    toggle_favorite(
                        url,
                        str(data.get("title") or ""),
                        str(data.get("source") or ""),
                        str(data.get("note") or ""),
                        str(data.get("event_id") or ""),
                    )
                )
                return

            if path == "/api/settings":
                data = self._json_body()
                data = dict(data or {})
                if "site_cookies" in data:
                    data["site_cookies"] = _merge_site_cookies(data.get("site_cookies"))
                cur = get_settings()
                # 密钥字段留空 = 不修改；"__clear__" = 明确清空
                # llm 整块按合并处理，免得只改一个字段把别的配置冲掉
                llm = data.get("llm")
                if isinstance(llm, dict):
                    merged = dict(cur.get("llm") or {})
                    merged.update(llm)
                    _k = str(merged.get("api_key") or "").strip()
                    if _k == "__clear__":
                        merged["api_key"] = ""
                    elif not _k:
                        merged["api_key"] = (cur.get("llm") or {}).get("api_key") or ""
                    data["llm"] = merged
                _gt = str(data.get("github_token") or "").strip()
                if _gt == "__clear__":
                    data["github_token"] = ""
                elif not _gt:
                    data["github_token"] = cur.get("github_token") or ""
                saved = save_settings(data)
                self._json(_redact_settings(saved))
                return

            if path == "/api/task/delete":
                data = self._json_body()
                tid = str(data.get("id") or "")
                if tid:
                    delete_task(tid)
                self._json({"ok": True})
                return

            self._json({"error": "not found"}, 404)
        except Exception as exc:
            traceback.print_exc()
            self._json({"error": errors_mod.friendly(str(exc), "服务器处理这个请求时出错了，请稍后重试")}, 500)


def main():
    init_db()
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    httpd.daemon_threads = True
    print("")
    print("  关键词雷达 Keyword Radar 已启动")
    print("  控制台:  http://" + HOST + ":" + str(PORT))
    print("  停止:    Ctrl+C")
    print("")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
