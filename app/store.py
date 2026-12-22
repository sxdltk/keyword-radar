"""SQLite persistence: settings, tasks, events, notifications, page cache.

所有连接共用一个 sqlite 连接（check_same_thread=False）并由 RLock 串行化，
避免多线程下反复执行 PRAGMA journal_mode=WAL 造成的锁等待。
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from typing import Any

from app.config import DB_PATH

_lock = threading.RLock()
_conn = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY, created_at REAL, updated_at REAL, kind TEXT, title TEXT,
    input_text TEXT, ocr_text TEXT, keywords TEXT, queries TEXT, sources TEXT,
    status TEXT, progress INTEGER DEFAULT 0, stage TEXT, error TEXT, result TEXT
);
CREATE TABLE IF NOT EXISTS favorites (
    id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT, url TEXT UNIQUE, title TEXT,
    source TEXT, note TEXT, created_at REAL, event_id TEXT
);
CREATE TABLE IF NOT EXISTS history_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT,
    title TEXT,
    url TEXT,
    event_id TEXT,
    source TEXT,
    detail TEXT,
    at REAL
);
CREATE TABLE IF NOT EXISTS page_cache (
    url_hash TEXT PRIMARY KEY, url TEXT, title TEXT, text TEXT, fetched_at REAL
);
CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY,
    created_at REAL,
    updated_at REAL,
    title TEXT,
    clue_type TEXT,
    clue TEXT,
    ocr_text TEXT,
    image_path TEXT,
    keywords TEXT,
    sources TEXT,
    intents TEXT,
    status TEXT,
    priority TEXT,
    due_at REAL,
    progress INTEGER DEFAULT 0,
    stage TEXT,
    report TEXT,
    digest TEXT,
    summary TEXT,
    error TEXT,
    notified_at REAL,
    read_at REAL,
    resolved_at REAL,
    resolution TEXT,
    hit_count INTEGER DEFAULT 0,
    related TEXT,
    batch TEXT,
    time_hint TEXT,
    viewed_at REAL
);
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT,
    title TEXT,
    body TEXT,
    channel TEXT,
    kind TEXT,
    status TEXT,
    created_at REAL,
    read_at REAL
);
CREATE TABLE IF NOT EXISTS event_images (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  event_id TEXT,
  path TEXT,
  ord INTEGER DEFAULT 0,
  title TEXT,
  created_at REAL
);
CREATE TABLE IF NOT EXISTS event_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT,
    at REAL,
    kind TEXT,
    message TEXT
);
CREATE TABLE IF NOT EXISTS ocr_cache (
    hash TEXT PRIMARY KEY, text TEXT, created_at REAL
);
"""


def conn() -> sqlite3.Connection:
    global _conn
    with _lock:
        if _conn is None:
            c = sqlite3.connect(DB_PATH, timeout=15, check_same_thread=False)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA busy_timeout=8000")
            try:
                c.execute("PRAGMA journal_mode=WAL")
            except Exception:
                pass
            try:
                c.execute("PRAGMA synchronous=NORMAL")
            except Exception:
                pass
            _conn = c
        return _conn


def keyword_suggestions(limit: int = 60) -> list:
    """历史上用过的关键词（按出现次数排序）——上传图片时拿它做推荐，不用再预识别一遍。"""
    counter: dict = {}
    try:
        with _lock:
            rows = conn().execute(
                "SELECT keywords FROM events ORDER BY created_at DESC LIMIT 300"
            ).fetchall()
    except Exception:
        return []
    for r in rows:
        try:
            kws = json.loads(r["keywords"] or "[]")
        except Exception:
            continue
        for k in kws:
            w = (k.get("word") if isinstance(k, dict) else str(k) or "").strip()
            if len(w) < 2 or len(w) > 16:
                continue
            counter[w] = counter.get(w, 0) + 1
    out = sorted(counter.items(), key=lambda x: (-x[1], x[0]))
    return [{"word": w, "count": c} for w, c in out[: max(1, int(limit or 60))]]


def get_ocr_cache(h: str) -> str:
    """按图片哈希取上次的 OCR 文本（推荐一次、提交一次，别重复 OCR）。"""
    if not h:
        return ""
    try:
        with _lock:
            row = conn().execute("SELECT text FROM ocr_cache WHERE hash=?", (h,)).fetchone()
        return (row["text"] if row else "") or ""
    except Exception:
        return ""


def set_ocr_cache(h: str, text: str, low: list | None = None) -> None:
    """存 OCR 结果。低置信词一起存，缓存命中时照样能标出"识别存疑"。"""
    if not h:
        return
    payload = text or ""
    try:
        # 统一用 JSON 存：老格式（纯文本）好认出来，重新识别时不会丢低置信词
        payload = json.dumps({"text": text or "", "low": list(low or [])}, ensure_ascii=False)
    except Exception:
        payload = text or ""
    try:
        with _lock:
            c = conn()
            c.execute(
                "INSERT OR REPLACE INTO ocr_cache (hash, text, created_at) VALUES (?,?,?)",
                (h, payload, time.time()),
            )
            c.commit()
    except Exception:
        pass


def init_db() -> None:
    with _lock:
        c = conn()
        c.executescript(SCHEMA)
        # 轻量迁移：老库补列
        try:
            cols = [r["name"] for r in c.execute("PRAGMA table_info(events)").fetchall()]
            if "hit_count" not in cols:
                c.execute("ALTER TABLE events ADD COLUMN hit_count INTEGER DEFAULT 0")
                c.commit()
            for name, ddl in (("related", "TEXT"), ("batch", "TEXT"), ("time_hint", "TEXT"), ("viewed_at", "REAL")):
                if name not in cols:
                    c.execute(f"ALTER TABLE events ADD COLUMN {name} {ddl}")
                    c.commit()
            # 通知加类型列：同一事件 + 同一类型只留一条，别把收件箱刷爆
            ncols = [r["name"] for r in c.execute("PRAGMA table_info(notifications)").fetchall()]
            if "kind" not in ncols:
                c.execute("ALTER TABLE notifications ADD COLUMN kind TEXT")
                c.commit()
            # 收藏要挂在事件上：改了关键词重查后，收藏依然跟着这个事件
            fcols = [r["name"] for r in c.execute("PRAGMA table_info(favorites)").fetchall()]
            if "event_id" not in fcols:
                c.execute("ALTER TABLE favorites ADD COLUMN event_id TEXT")
                c.commit()
            # 回填历史事件的命中数
            for row in c.execute("SELECT id, report FROM events WHERE hit_count=0 AND report IS NOT NULL AND report != '{}'").fetchall():
                try:
                    n = len((json.loads(row["report"]) or {}).get("hits", []) or [])
                except Exception:
                    n = 0
                if n:
                    c.execute("UPDATE events SET hit_count=? WHERE id=?", (n, row["id"]))
            c.commit()
        except Exception:
            pass
        c.commit()


def get_setting(key: str) -> Any:
    with _lock:
        row = conn().execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    if not row:
        return None
    try:
        return json.loads(row["value"])
    except Exception:
        return row["value"]


def set_setting(key: str, value: Any) -> None:
    with _lock:
        c = conn()
        c.execute(
            "INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, json.dumps(value, ensure_ascii=False)),
        )
        c.commit()


def new_task_id() -> str:
    return uuid.uuid4().hex[:12]


def create_task(**kw: Any) -> str:
    tid = kw.get("id") or new_task_id()
    now = time.time()
    fields = {
        "id": tid, "created_at": now, "updated_at": now, "kind": kw.get("kind", "text"),
        "title": kw.get("title", ""), "input_text": kw.get("input_text", ""),
        "ocr_text": kw.get("ocr_text", ""),
        "keywords": json.dumps(kw.get("keywords", []), ensure_ascii=False),
        "queries": json.dumps(kw.get("queries", []), ensure_ascii=False),
        "sources": json.dumps(kw.get("sources", []), ensure_ascii=False),
        "status": kw.get("status", "pending"), "progress": kw.get("progress", 0),
        "stage": kw.get("stage", ""), "error": kw.get("error", ""),
        "result": json.dumps(kw.get("result", {}), ensure_ascii=False),
    }
    cols = ",".join(fields.keys())
    marks = ",".join(["?"] * len(fields))
    with _lock:
        c = conn()
        c.execute(f"INSERT INTO tasks({cols}) VALUES({marks})", list(fields.values()))
        c.commit()
    return tid


def update_task(tid: str, **kw: Any) -> None:
    if not kw:
        return
    kw["updated_at"] = time.time()
    for k in ("keywords", "queries", "sources", "result"):
        if k in kw and not isinstance(kw[k], (str, int, float, type(None))):
            kw[k] = json.dumps(kw[k], ensure_ascii=False)
    sets = ",".join(f"{k}=?" for k in kw.keys())
    with _lock:
        c = conn()
        c.execute(f"UPDATE tasks SET {sets} WHERE id=?", list(kw.values()) + [tid])
        c.commit()


def get_task(tid: str) -> dict | None:
    with _lock:
        row = conn().execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
    if not row:
        return None
    d = dict(row)
    for k in ("keywords", "queries", "sources", "result"):
        try:
            d[k] = json.loads(d[k]) if d[k] else ([] if k != "result" else {})
        except Exception:
            pass
    return d


def list_tasks(limit: int = 40) -> list:
    with _lock:
        rows = conn().execute(
            "SELECT id,created_at,kind,title,status,progress,keywords,error FROM tasks ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["keywords"] = json.loads(d.get("keywords") or "[]")
        except Exception:
            d["keywords"] = []
        out.append(d)
    return out


def delete_task(tid: str) -> None:
    with _lock:
        c = conn()
        c.execute("DELETE FROM tasks WHERE id=?", (tid,))
        c.execute("DELETE FROM favorites WHERE task_id=?", (tid,))
        c.commit()


def toggle_favorite(url: str, title: str = "", source: str = "", note: str = "",
                     event_id: str = "", task_id: str = "") -> dict:
    """收藏一条链接。

    event_id 记下这条收藏属于哪个事件：之后改关键词、重新调查，
    收藏依然挂在这个事件上，不会因为新报告里没有这条链接就消失。
    """
    with _lock:
        c = conn()
        row = c.execute("SELECT id FROM favorites WHERE url=?", (url,)).fetchone()
        if row:
            c.execute("DELETE FROM favorites WHERE id=?", (row["id"],))
            c.commit()
            return {"favorited": False, "url": url}
        c.execute(
            "INSERT INTO favorites(task_id,url,title,source,note,created_at,event_id) VALUES(?,?,?,?,?,?,?)",
            (task_id or "", url, title, source, note, time.time(), event_id or ""),
        )
        c.commit()
    return {"favorited": True, "url": url, "event_id": event_id or ""}


def list_favorites() -> list:
    with _lock:
        c = conn()
        rows = c.execute("SELECT * FROM favorites ORDER BY created_at DESC LIMIT 200").fetchall()
        out = []
        titles = {}
        for r in rows:
            d = dict(r)
            eid = d.get("event_id") or ""
            if eid and eid not in titles:
                er = c.execute("SELECT title FROM events WHERE id=?", (eid,)).fetchone()
                titles[eid] = (er["title"] if er else "") or ""
            d["event_title"] = titles.get(eid, "") if eid else ""
            d["event_exists"] = bool(eid and titles.get(eid))
            out.append(d)
    return out


def add_history(kind: str, title: str = "", url: str = "", event_id: str = "",
                source: str = "", detail: str = "") -> int:
    """往历史里记一笔（读过的页面、事件变更、收藏……）。"""
    with _lock:
        c = conn()
        cur = c.execute(
            "INSERT INTO history_log(kind,title,url,event_id,source,detail,at) VALUES(?,?,?,?,?,?,?)",
            (kind or "info", title or "", url or "", event_id or "", source or "", detail or "", time.time()),
        )
        c.commit()
        return int(cur.lastrowid or 0)


def list_history(limit: int = 300, event_id: str = "", offset: int = 0, q: str = "") -> list:
    """活动记录。分页 + 关键词搜索（标题 / 详情 / 链接里找）。"""
    sql = "SELECT * FROM history_log"
    args: list = []
    conds: list = []
    if event_id:
        conds.append("event_id=?")
        args.append(event_id)
    if q:
        conds.append("(title LIKE ? OR detail LIKE ? OR url LIKE ?)")
        like = "%" + str(q).strip() + "%"
        args += [like, like, like]
    if conds:
        sql += " WHERE " + " AND ".join(conds)
    sql += " ORDER BY at DESC LIMIT ? OFFSET ?"
    args += [int(limit), max(0, int(offset))]
    with _lock:
        rows = conn().execute(sql, args).fetchall()
    return [dict(r) for r in rows]


def count_history(q: str = "") -> int:
    """活动记录条数（配合分页用）。"""
    sql = "SELECT COUNT(*) AS n FROM history_log"
    args: list = []
    if q:
        like = "%" + str(q).strip() + "%"
        sql += " WHERE (title LIKE ? OR detail LIKE ? OR url LIKE ?)"
        args += [like, like, like]
    with _lock:
        row = conn().execute(sql, args).fetchone()
    return int(row["n"]) if row else 0


def cache_page(url: str, title: str, text: str) -> None:
    import hashlib

    h = hashlib.sha1(url.encode("utf-8")).hexdigest()
    with _lock:
        c = conn()
        c.execute(
            "INSERT INTO page_cache(url_hash,url,title,text,fetched_at) VALUES(?,?,?,?,?) "
            "ON CONFLICT(url_hash) DO UPDATE SET title=excluded.title,text=excluded.text,fetched_at=excluded.fetched_at",
            (h, url, title, text, time.time()),
        )
        c.commit()


def get_cached_page(url: str) -> dict | None:
    import hashlib

    h = hashlib.sha1(url.encode("utf-8")).hexdigest()
    with _lock:
        row = conn().execute("SELECT * FROM page_cache WHERE url_hash=?", (h,)).fetchone()
    if not row:
        return None
    d = dict(row)
    d["age"] = time.time() - (d.get("fetched_at") or 0)
    return d


# ---------------------------------------------------------------- 事件工作台

EVENT_STATUSES = ("open", "investigating", "awaiting_action", "resolved", "dismissed")
EVENT_STATUS_LABELS = {
    "open": "待调查",
    "investigating": "调查中",
    "awaiting_action": "待我处理",
    "resolved": "已处理",
    "dismissed": "已忽略",
}


def create_event(**kw: Any) -> str:
    eid = kw.get("id") or uuid.uuid4().hex[:12]
    now = time.time()
    fields = {
        "id": eid, "created_at": now, "updated_at": now,
        "title": kw.get("title", ""), "clue_type": kw.get("clue_type", "text"),
        "clue": kw.get("clue", ""), "ocr_text": kw.get("ocr_text", ""),
        "image_path": kw.get("image_path", ""),
        "keywords": json.dumps(kw.get("keywords", []), ensure_ascii=False),
        "sources": json.dumps(kw.get("sources", []), ensure_ascii=False),
        "intents": json.dumps(kw.get("intents", []), ensure_ascii=False),
        "status": kw.get("status", "open"), "priority": kw.get("priority", "normal"),
        "due_at": kw.get("due_at") or 0, "progress": 0, "stage": kw.get("stage", ""),
        "report": json.dumps(kw.get("report", {}), ensure_ascii=False),
        "digest": kw.get("digest", ""), "summary": kw.get("summary", ""),
        "error": kw.get("error", ""),
        "related": json.dumps(kw.get("related", []), ensure_ascii=False),
        "batch": kw.get("batch", "") or "",
        "time_hint": kw.get("time_hint", "") or "",
    }
    cols = ",".join(fields.keys())
    marks = ",".join(["?"] * len(fields))
    with _lock:
        c = conn()
        c.execute(f"INSERT INTO events({cols}) VALUES({marks})", list(fields.values()))
        c.commit()
    return eid


def mark_viewed(eid: str) -> None:
    """记下"看过了"的时间：不动更新时间，更新时间只跟内容变化有关。"""
    with _lock:
        c = conn()
        now = time.time()
        c.execute("UPDATE events SET viewed_at=?, read_at=? WHERE id=?", (now, now, eid))
        c.commit()


def update_event(eid: str, **kw: Any) -> None:
    if not kw:
        return
    kw["updated_at"] = time.time()
    if "report" in kw and isinstance(kw["report"], dict):
        kw["hit_count"] = len(kw["report"].get("hits", []) or [])
    for k in ("keywords", "sources", "intents", "report", "related"):
        if k in kw and not isinstance(kw[k], (str, int, float, type(None))):
            kw[k] = json.dumps(kw[k], ensure_ascii=False)
    sets = ",".join(f"{k}=?" for k in kw.keys())
    with _lock:
        c = conn()
        c.execute(f"UPDATE events SET {sets} WHERE id=?", list(kw.values()) + [eid])
        c.commit()


def _sync_related_titles(rows: list) -> None:
    """把"相关主题"里的标题换成对方的最新标题。

    related 里存的是建立引用那一刻的标题快照，对方改名后就会显示旧名字。
    这里按 id 现场取一次标题，改名后前端立刻跟着变。
    """
    ids = set()
    for ev in rows:
        for item in ev.get("related") or []:
            if isinstance(item, dict) and item.get("id"):
                ids.add(item["id"])
    ids -= {ev.get("id") for ev in rows if ev.get("id")}
    if not ids:
        return
    titles = {}
    with _lock:
        c = conn()
        for rid in ids:
            r = c.execute("SELECT title FROM events WHERE id=?", (rid,)).fetchone()
            if r:
                titles[rid] = r["title"]
    for ev in rows:
        for item in ev.get("related") or []:
            if isinstance(item, dict) and item.get("id") in titles:
                item["title"] = titles[item["id"]]


def get_event(eid: str) -> dict | None:
    with _lock:
        row = conn().execute("SELECT * FROM events WHERE id=?", (eid,)).fetchone()
    if not row:
        return None
    d = dict(row)
    for k in ("keywords", "sources", "intents", "report", "related", "batch"):
        try:
            d[k] = json.loads(d[k]) if d[k] else ([] if k != "report" else {})
        except Exception:
            pass
    d["status_label"] = EVENT_STATUS_LABELS.get(d.get("status"), d.get("status"))
    _sync_related_titles([d])
    return d


def list_events(status: str = "", limit: int = 100) -> list:
    sql = "SELECT * FROM events"
    args: list = []
    if status:
        sql += " WHERE status=?"
        args.append(status)
    sql += " ORDER BY created_at DESC LIMIT ?"
    args.append(limit)
    with _lock:
        rows = conn().execute(sql, args).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["keywords"] = json.loads(d.get("keywords") or "[]")
        except Exception:
            d["keywords"] = []
        try:
            d["related"] = json.loads(d.get("related") or "[]")
        except Exception:
            d["related"] = []
        # intents / sources 也得跟详情接口一样是数组，
        # 不然列表接口吐出来的是 JSON 字符串，前端一用就报错
        for key in ("intents", "sources"):
            try:
                d[key] = json.loads(d.get(key) or "[]")
            except Exception:
                d[key] = []
        # 列表不返回大字段（报告/摘要全文/原文），详情接口再给
        d.pop("report", None)
        d.pop("digest", None)
        d.pop("ocr_text", None)
        d["status_label"] = EVENT_STATUS_LABELS.get(d.get("status"), d.get("status"))
        d["hit_count"] = d.get("hit_count") or 0
        out.append(d)
    _sync_related_titles(out)
    return out


def delete_event(eid: str) -> None:
    with _lock:
        c = conn()
        c.execute("DELETE FROM events WHERE id=?", (eid,))
        c.execute("DELETE FROM notifications WHERE event_id=?", (eid,))
        c.execute("DELETE FROM event_log WHERE event_id=?", (eid,))
        c.execute("DELETE FROM event_images WHERE event_id=?", (eid,))
        # 清理其它事件里指向它的引用，别留下悬空的关联
        try:
            for row in c.execute("SELECT id, related FROM events WHERE related LIKE ?", ("%" + eid + "%",)).fetchall():
                try:
                    rel = json.loads(row["related"] or "[]")
                except Exception:
                    rel = []
                keep = [x for x in rel if not (isinstance(x, dict) and x.get("id") == eid)]
                if len(keep) != len(rel):
                    c.execute("UPDATE events SET related=? WHERE id=?",
                              (json.dumps(keep, ensure_ascii=False), row["id"]))
        except Exception:
            pass
        c.commit()


def add_event_log(eid: str, kind: str, message: str) -> None:
    with _lock:
        c = conn()
        c.execute(
            "INSERT INTO event_log(event_id,at,kind,message) VALUES(?,?,?,?)",
            (eid, time.time(), kind, message),
        )
        c.commit()


def list_event_log(eid: str, limit: int = 60) -> list:
    with _lock:
        rows = conn().execute(
            "SELECT * FROM event_log WHERE event_id=? ORDER BY at DESC LIMIT ?", (eid, limit)
        ).fetchall()
    return [dict(r) for r in rows]


# ------------------------------------------------- 事件配图（一个事件可有多张截图）
def add_event_image(eid: str, path: str, ord: int = 0, title: str = "") -> int:
    """登记一张与事件关联的截图。"""
    with _lock:
        c = conn()
        cur = c.execute(
            "INSERT INTO event_images(event_id,path,ord,title,created_at) VALUES(?,?,?,?,?)",
            (eid, path, int(ord or 0), title or "", time.time()),
        )
        c.commit()
        return int(cur.lastrowid)


def list_event_images(eid: str) -> list:
    with _lock:
        rows = conn().execute(
            "SELECT id,event_id,path,ord,title,created_at FROM event_images WHERE event_id=? ORDER BY ord ASC, id ASC",
            (eid,),
        ).fetchall()
    return [dict(r) for r in rows]


def delete_event_images(eid: str) -> None:
    with _lock:
        c = conn()
        c.execute("DELETE FROM event_images WHERE event_id=?", (eid,))
        c.commit()


def create_notification(event_id: str, title: str, body: str, channel: str = "inbox",
                        kind: str = "") -> int:
    """写一条站内通知。

    同一事件 + 同一类型只留一条：重查、重失败都更新那一条，不再往下堆。
    """
    with _lock:
        c = conn()
        if kind:
            row = c.execute(
                "SELECT id FROM notifications WHERE event_id IS ? AND kind=? AND channel=? "
                "ORDER BY id DESC LIMIT 1",
                (event_id, kind, channel),
            ).fetchone()
            if row:
                c.execute(
                    "UPDATE notifications SET title=?, body=?, status='unread', read_at=0, created_at=? WHERE id=?",
                    (title, body, time.time(), row["id"]),
                )
                c.commit()
                return int(row["id"])
        cur = c.execute(
            "INSERT INTO notifications(event_id,title,body,channel,kind,status,created_at) VALUES(?,?,?,?,?,?,?)",
            (event_id, title, body, channel, kind, "unread", time.time()),
        )
        c.commit()
        return int(cur.lastrowid)


def list_notifications(unread_only: bool = False, since: float = 0.0, limit: int = 60) -> list:
    sql = "SELECT * FROM notifications"
    args: list = []
    conds = []
    if unread_only:
        conds.append("status='unread'")
    if since:
        conds.append("created_at > ?")
        args.append(since)
    if conds:
        sql += " WHERE " + " AND ".join(conds)
    sql += " ORDER BY created_at DESC LIMIT ?"
    args.append(limit)
    with _lock:
        rows = conn().execute(sql, args).fetchall()
    return [dict(r) for r in rows]


def unread_count() -> int:
    with _lock:
        row = conn().execute("SELECT COUNT(*) AS n FROM notifications WHERE status='unread'").fetchone()
    return int(row["n"]) if row else 0


def mark_notification_read(nid: int = 0) -> int:
    with _lock:
        c = conn()
        if nid:
            c.execute("UPDATE notifications SET status='read', read_at=? WHERE id=?", (time.time(), nid))
        else:
            c.execute("UPDATE notifications SET status='read', read_at=? WHERE status='unread'", (time.time(),))
        c.commit()
    return unread_count()
