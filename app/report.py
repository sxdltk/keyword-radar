"""Export task results as Markdown / JSON / standalone HTML."""
from __future__ import annotations

import html
import json

from app.classify import TYPE_LABELS

BT = chr(96)


def _lines(task: dict) -> list:
    result = task.get("result") or {}
    hits = result.get("hits") or []
    lines = []
    for h in hits:
        lines.append(
            {
                "title": h.get("title") or "",
                "url": h.get("url") or "",
                "source": h.get("source") or "",
                "type": h.get("type") or "",
                "type_label": h.get("type_label") or TYPE_LABELS.get(h.get("type"), "其他"),
                "snippet": (h.get("snippet") or "").strip(),
                "matched": "、".join(h.get("matched") or []),
                "score": h.get("score") or 0,
                "meta": h.get("meta") or {},
            }
        )
    return lines


def to_markdown(task: dict) -> str:
    result = task.get("result") or {}
    kws = task.get("keywords") or []
    lines = _lines(task)
    sw = result.get("software") or {}
    out = []
    out.append("# 关键词情报报告 · " + str(task.get("title") or task.get("id")))
    out.append("")
    out.append("- 任务 ID: " + BT + str(task.get("id")) + BT)
    out.append("- 类型: " + str(task.get("kind")))
    kw_text = "、".join(k.get("word", "") for k in kws if isinstance(k, dict)) or "-"
    out.append("- 关键词: " + kw_text)
    out.append("- 结果条数: " + str(len(lines)))
    out.append("")
    if task.get("ocr_text"):
        out.append("## 识别原文（节选）")
        out.append("")
        out.append("    " + str(task.get("ocr_text") or "")[:1500].replace("\n", "\n    "))
        out.append("")
    if sw.get("installs"):
        out.append("## 获取软件 / 安装命令")
        out.append("")
        for item in sw["installs"]:
            cmd = str(item.get("command"))
            title = str(item.get("title") or "")
            url = str(item.get("url") or "")
            line = "- " + BT + cmd + BT
            if title:
                line += " — [" + title + "]" + ("(" + url + ")" if url else "")
            if item.get("note"):
                line += "\n  - " + str(item.get("note"))
            out.append(line)
        out.append("")
    if sw.get("downloads"):
        out.append("## 源码仓库发布包")
        out.append("")
        for d in sw["downloads"]:
            out.append("- **" + str(d.get("repo")) + "** " + str(d.get("tag") or "") + " [发布页](" + str(d.get("url")) + ")")
            for a in (d.get("assets") or [])[:5]:
                out.append("  - [" + str(a.get("name")) + "](" + str(a.get("url") or "") + ")")
        out.append("")
    by_type = {}
    for item in lines:
        by_type.setdefault(item["type"], []).append(item)
    for t, items in by_type.items():
        out.append("## " + TYPE_LABELS.get(t, t) + "（" + str(len(items)) + "）")
        out.append("")
        for it in items:
            extra = " — 匹配：" + it["matched"] if it.get("matched") else ""
            out.append("- [" + it["title"] + "](" + it["url"] + ")  _(" + it["source"] + " · " + it["type_label"] + ")" + extra + "_")
            if it.get("snippet"):
                out.append("  - " + it["snippet"][:160])
        out.append("")
    return "\n".join(out)


def to_json(task: dict) -> str:
    result = task.get("result") or {}
    payload = {
        "id": task.get("id"),
        "title": task.get("title"),
        "kind": task.get("kind"),
        "created_at": task.get("created_at"),
        "keywords": task.get("keywords") or [],
        "ocr_text": task.get("ocr_text") or "",
        "queries": result.get("queries") or [],
        "stats": result.get("stats") or {},
        "results": _lines(task),
        "software": result.get("software") or {},
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


HTML_CSS = """
<style>
body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;
background:#0f1115;color:#e6e8ee;margin:0;padding:40px;line-height:1.6}
.wrap{max-width:1000px;margin:0 auto}
h1{font-size:26px;margin:0 0 8px}
h2{font-size:18px;margin:28px 0 10px;padding-bottom:6px;border-bottom:1px solid #262a34}
.meta{color:#8b93a7;font-size:13px;margin-bottom:18px}
.kw{display:inline-block;background:#1b2130;border:1px solid #2b3346;border-radius:999px;
padding:3px 10px;margin:4px 6px 4px 0;font-size:12px;color:#7fd1ff}
.item{background:#151922;border:1px solid #232a38;border-radius:10px;padding:12px 14px;margin:8px 0}
.item a{color:#7fd1ff;text-decoration:none;font-weight:600}
.tag{display:inline-block;background:#222b3d;color:#9aa6bd;border-radius:4px;padding:1px 6px;font-size:11px;margin-left:8px}
.snip{color:#98a1b5;font-size:13px;margin-top:4px}
pre{background:#11151d;border:1px solid #232a38;border-radius:8px;padding:12px;overflow:auto}
code{color:#9ae6b4}
.match{color:#f0b972;font-size:12px}
</style>
"""


def md_to_html(md: str) -> str:
    """极简 Markdown -> HTML（够报告用，不引第三方依赖）。"""
    import re

    def inline(text: str) -> str:
        safe = html.escape(text)
        safe = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2" target="_blank">\1</a>', safe)
        safe = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", safe)
        safe = safe.replace(chr(96), "")
        return safe

    out = []
    in_list = False
    for raw in (md or "").split("\n"):
        line = raw.rstrip()
        if not line.strip():
            if in_list:
                out.append("</ul>")
                in_list = False
            continue
        if line.startswith("- "):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append("<li>" + inline(line[2:].strip()) + "</li>")
            continue
        if in_list:
            out.append("</ul>")
            in_list = False
        if line.startswith("## "):
            out.append("<h2>" + inline(line[3:]) + "</h2>")
        elif line.startswith("# "):
            out.append("<h1>" + inline(line[2:]) + "</h1>")
        elif line.startswith("    "):
            out.append("<pre>" + html.escape(line.strip()) + "</pre>")
        else:
            out.append("<p>" + inline(line) + "</p>")
    if in_list:
        out.append("</ul>")
    return "\n".join(out)


EVENT_HTML_CSS = """
<style>
body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;
background:#0f1115;color:#e6e8ee;margin:0;padding:40px;line-height:1.7}
.wrap{max-width:960px;margin:0 auto}
h1{font-size:24px}h2{font-size:17px;margin-top:28px;border-bottom:1px solid #262a34;padding-bottom:6px}
a{color:#7fd1ff}ul{padding-left:22px}li{margin:4px 0}
pre{background:#11151d;border:1px solid #232a38;border-radius:8px;padding:10px;white-space:pre-wrap}
</style>
"""


def event_to_html(ev: dict) -> str:
    digest = ev.get("digest") or ""
    return (
        "<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
        "<title>调查报告 · " + html.escape(str(ev.get("title") or ev.get("id"))) + "</title>"
        + EVENT_HTML_CSS + "</head><body><div class=\"wrap\">"
        + md_to_html(digest)
        + "</div></body></html>"
    )


def to_html(task: dict) -> str:
    result = task.get("result") or {}
    kws = task.get("keywords") or []
    items = _lines(task)
    sw = result.get("software") or {}
    esc = html.escape
    out = []
    out.append("<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">")
    out.append("<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">")
    title = esc(str(task.get("title") or task.get("id")))
    out.append("<title>关键词情报报告 · " + title + "</title>")
    out.append(HTML_CSS + "</head><body><div class=\"wrap\">")
    out.append("<h1>关键词情报报告 · " + esc(str(task.get("title") or "")) + "</h1>")
    out.append('<div class="meta">任务 ' + esc(str(task.get("id"))) + " · " + esc(str(task.get("kind"))) + " · 共 " + str(len(items)) + " 条结果</div>")
    if kws:
        out.append("<div>")
        for k in kws:
            w = k.get("word", "") if isinstance(k, dict) else str(k)
            if w:
                out.append('<span class="kw">' + esc(w) + "</span>")
        out.append("</div>")
    if sw.get("installs"):
        out.append("<h2>获取软件 / 安装命令</h2><pre>")
        for i in sw["installs"]:
            out.append(esc(str(i.get("command"))) + "\n")
        out.append("</pre>")
    if sw.get("downloads"):
        out.append("<h2>源码仓库发布包</h2>")
        for d in sw["downloads"]:
            out.append('<div class="item"><a href="' + esc(str(d.get("url") or "")) + '" target="_blank">' + esc(str(d.get("repo"))) + " " + esc(str(d.get("tag") or "")) + "</a>")
            for a in (d.get("assets") or [])[:5]:
                out.append('<div class="snip"><a href="' + esc(str(a.get("url") or "")) + '" target="_blank">' + esc(str(a.get("name"))) + "</a></div>")
            out.append("</div>")
    by_type = {}
    for it in items:
        by_type.setdefault(it["type"], []).append(it)
    for t, lst in by_type.items():
        out.append("<h2>" + esc(TYPE_LABELS.get(t, t)) + "（" + str(len(lst)) + "）</h2>")
        for it in lst:
            out.append('<div class="item">')
            out.append('<a href="' + esc(it["url"]) + '" target="_blank">' + esc(it["title"]) + "</a>")
            out.append('<span class="tag">' + esc(it["source"]) + " · " + esc(it["type_label"]) + "</span>")
            if it.get("snippet"):
                out.append('<div class="snip">' + esc(it["snippet"][:260]) + "</div>")
            if it.get("matched"):
                out.append('<div class="match">匹配：' + esc(it["matched"]) + "</div>")
            out.append("</div>")
    out.append("</div></body></html>")
    return "".join(out)
