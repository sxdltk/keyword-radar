"""通知通道：站内收件箱（默认）+ 浏览器弹窗；可选 Webhook / 邮件。"""
from __future__ import annotations

import json
import re
import smtplib
import time
from email.message import EmailMessage

from app.store import create_notification, get_event, list_notifications, unread_count


def channels() -> dict:
    from app.config import get_settings
    from app.store import get_setting

    conf = get_setting("notify") or {}
    base = {
        "channels": ["inbox"],
        "webhook_url": "",
        "webhook_template": "",
        "email": {},
        # 链接推送：默认只推"最能用的那一条"，别把一百多条原始命中全推过去
        "link_webhook_url": "",
        "link_webhook_format": "json",     # json | text
        "link_webhook_mode": "best",       # best（只推最好的一条）| resource（只推资源链接）| all（全部）
        "link_webhook_limit": 5,
    }
    base.update(conf if isinstance(conf, dict) else {})
    base.setdefault("email", {})
    return base


def save_channels(patch: dict) -> dict:
    from app.store import set_setting

    cur = channels()
    cur.update(patch or {})
    set_setting("notify", cur)
    return cur


def notify(event_id: str, title: str, body: str, kind: str = "info") -> dict:
    """写入站内收件箱，并按配置尝试其它通道。"""
    conf = channels()
    enabled = conf.get("channels") or ["inbox"]
    nid = 0
    if "inbox" in enabled:
        # 带上类型：同一事件 + 同一类型只留一条，收件箱不再堆重复
        nid = create_notification(event_id, title, body, "inbox", kind=kind or "info")
    if conf.get("webhook_url") and ("webhook" in enabled or "all" in enabled):
        _send_webhook(conf, event_id, title, body, kind)
    email = conf.get("email") or {}
    if email.get("host") and email.get("to") and ("email" in enabled or "all" in enabled):
        _send_email(email, event_id, title, body)
    return {"notification_id": nid, "unread": unread_count()}


def _send_webhook(conf: dict, event_id: str, title: str, body: str, kind: str) -> None:
    from app.providers.base import http_post

    url = conf.get("webhook_url") or ""
    if not url:
        return
    payload = {
        "event_id": event_id,
        "title": title,
        "body": body,
        "kind": kind,
        "sent_at": time.time(),
    }
    template = conf.get("webhook_template") or ""
    if template:
        try:
            text = template.replace("{title}", title).replace("{body}", body).replace("{event_id}", event_id)
            http_post(url, json_body=json.loads(text), timeout=12, retries=0)
        except Exception:
            http_post(url, json_body=payload, timeout=12, retries=0)
    else:
        http_post(url, json_body=payload, timeout=12, retries=0)


RESOURCE_URL_MARKERS = (
    "pan.baidu.com", "aliyundrive.com", "alipans.com", "pan.quark.cn", "115.com",
    "lanzou", "123pan.com", "weiyun.com", "ksyun.com", "magnet:", ".torrent",
    "ed2k://",
)


def is_resource_hit(hit: dict) -> bool:
    """这条命中是不是"能看 / 能下"的资源链接？"""
    if not isinstance(hit, dict):
        return False
    if hit.get("type") == "resource":
        return True
    if (hit.get("meta") or {}).get("resource"):
        return True
    url = str(hit.get("url") or "").lower()
    return any(m in url for m in RESOURCE_URL_MARKERS)


# 搜索结果页 / 频道首页这类"能打开但没用"的地址，推的时候要往后排
USELESS_URL_RE = re.compile(r"[?&](q|s|wd|keyword|query|key)=|/search\?|/search/|/s\?", re.I)


def link_quality(hit: dict) -> float:
    """这条链接有多"能直接用"：资源页 > 普通内容页 > 搜索页 / 首页。"""
    if not isinstance(hit, dict):
        return -99.0
    url = str(hit.get("url") or "")
    sc = float(hit.get("score") or 0)
    if USELESS_URL_RE.search(url):
        sc -= 6.0
    if is_resource_hit(hit):
        sc += 4.0
    if len([p for p in url.split("/") if p]) < 3:
        sc -= 1.5                      # 光秃秃的首页
    return sc


def pick_links(hits: list, mode: str = "best", limit: int = 5) -> list:
    """按模式挑要推送的链接。

    best    —— 只推最好的一条（默认）：能直接用的那条（资源内容页优先）
    resource—— 只推资源链接，最多 limit 条
    all     —— 原始命中全推，最多 limit 条
    """
    hits = [h for h in (hits or []) if isinstance(h, dict) and str(h.get("url") or "").strip()]
    mode = str(mode or "best").lower()
    if mode == "all":
        chosen = hits
    else:
        res = [h for h in hits if is_resource_hit(h)]
        if mode == "resource":
            chosen = sorted(res, key=link_quality, reverse=True)
        else:
            pool = res or hits
            chosen = [max(pool, key=link_quality)] if pool else []
    out, seen = [], set()
    for h in chosen:
        u = str(h.get("url") or "").strip()
        if not u or u in seen:
            continue
        seen.add(u)
        out.append(h)
    return out[: max(1, int(limit or 1))]


def push_links(event_id: str, event_title: str, hits: list) -> dict:
    """把查到的链接推到"链接推送"地址。

    默认只推最好的一条（能直接用的那个地址），别把一百多条原始命中全推过去；
    需要全量时把设置里的模式改成"全部"。
    收到链接的人可以直接拿去用，和事件通知是两条独立的通道。
    """
    conf = channels()
    url = str(conf.get("link_webhook_url") or "").strip()
    if not url:
        return {"sent": 0, "failed": 0, "skipped": True}
    from app.providers.base import http_post

    fmt = str(conf.get("link_webhook_format") or "json").lower()
    try:
        limit = int(conf.get("link_webhook_limit") or 5)
    except Exception:
        limit = 5
    mode = str(conf.get("link_webhook_mode") or "best").lower()
    sent = 0
    failed = 0
    for h in pick_links(hits, mode=mode, limit=limit):
        link = str(h.get("url") or "").strip()
        if not link:
            continue
        try:
            if fmt == "text":
                http_post(url, data=link, headers={"Content-Type": "text/plain; charset=utf-8"},
                          timeout=10, retries=0)
            else:
                http_post(url, json_body={
                    "event_id": event_id,
                    "event_title": event_title,
                    "title": h.get("title") or "",
                    "url": link,
                    "source": h.get("source") or "",
                    "type": h.get("type") or "",
                    "snippet": (h.get("snippet") or "")[:300],
                    "date": h.get("date") or "",
                    "sent_at": time.time(),
                }, timeout=10, retries=0)
            sent += 1
        except Exception:
            failed += 1
    return {"sent": sent, "failed": failed, "skipped": False}


def _send_email(conf: dict, event_id: str, title: str, body: str) -> None:
    host = conf.get("host")
    port = int(conf.get("port") or 465)
    user = conf.get("user") or ""
    pwd = conf.get("password") or ""
    sender = conf.get("from") or user
    to = conf.get("to") or ""
    if not (host and to):
        return
    msg = EmailMessage()
    msg["Subject"] = "[关键词雷达] " + title
    msg["From"] = sender
    msg["To"] = to
    msg.set_content(body + "\n\n事件 ID: " + event_id)
    try:
        if int(conf.get("use_ssl", 1)):
            server = smtplib.SMTP_SSL(host, port, timeout=20)
        else:
            server = smtplib.SMTP(host, port, timeout=20)
            server.starttls()
        with server:
            if user and pwd:
                server.login(user, pwd)
            server.send_message(msg)
    except Exception:
        pass


def inbox(unread_only: bool = False, since: float = 0.0) -> dict:
    items = list_notifications(unread_only=unread_only, since=since)
    for it in items:
        ev = get_event(it.get("event_id") or "")
        it["event_title"] = (ev or {}).get("title") or ""
        it["event_status"] = (ev or {}).get("status") or ""
    return {"items": items, "unread": unread_count()}
