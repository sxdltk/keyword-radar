"""通知通道：站内收件箱（默认）+ 浏览器弹窗；可选 Webhook / 邮件。"""
from __future__ import annotations

import json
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
        # 链接推送：调查查到的每条链接单独发一份到这个地址
        "link_webhook_url": "",
        "link_webhook_format": "json",     # json | text
        "link_webhook_limit": 300,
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
        nid = create_notification(event_id, title, body, "inbox")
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


def push_links(event_id: str, event_title: str, hits: list) -> dict:
    """把调查到的链接逐条推到"链接推送"地址。

    收到链接的人可以直接拿去用，和事件通知是两条独立的通道：
    事件通知只在调查完成时发一次，链接推送是每条链接一发。
    """
    conf = channels()
    url = str(conf.get("link_webhook_url") or "").strip()
    if not url:
        return {"sent": 0, "failed": 0, "skipped": True}
    from app.providers.base import http_post

    fmt = str(conf.get("link_webhook_format") or "json").lower()
    try:
        limit = int(conf.get("link_webhook_limit") or 300)
    except Exception:
        limit = 300
    sent = 0
    failed = 0
    for h in (hits or [])[:max(1, limit)]:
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
