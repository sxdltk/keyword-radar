"""清理历史遗留的重复数据：收件箱通知与活动记录。

同一事件 + 同一类型的通知只留一条；活动记录里完全重复的条目也只留最新一条；
原来写进这两处的英文异常也换成中文提示。
运行前会自动备份数据库。
"""
import os
import shutil
import sqlite3
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import errors as errors_mod  # noqa: E402

DB = sys.argv[1] if len(sys.argv) > 1 else "/data/workspace/keyword-radar-data/keyword_radar.sqlite3"


def kind_of(title):
    t = title or ""
    if t.startswith("报告已送达"):
        return "report"
    if t.startswith("调查失败"):
        return "error"
    if t.startswith("测试"):
        return "test"
    if "结案" in t or "撤销" in t:
        return "closed"
    return "info"


def main():
    if not os.path.exists(DB):
        print("找不到数据库", DB)
        return 1
    bak = DB + ".bak-" + time.strftime("%Y%m%d-%H%M%S")
    shutil.copy2(DB, bak)
    print("已备份 ->", bak)
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row

    # ---- 通知：补 kind，按 (event_id, kind) 去重，保留最新 ----
    rows = c.execute("SELECT id, event_id, title, kind FROM notifications").fetchall()
    keep = {}
    for r in rows:
        k = r["kind"] or kind_of(r["title"])
        if not r["kind"]:
            c.execute("UPDATE notifications SET kind=? WHERE id=?", (k, r["id"]))
        key = (r["event_id"] or "", k)
        if key not in keep or r["id"] > keep[key]:
            keep[key] = r["id"]
    keep_ids = set(keep.values())
    dup = [r["id"] for r in rows if r["id"] not in keep_ids]
    for i in dup:
        c.execute("DELETE FROM notifications WHERE id=?", (i,))
    print("通知：原有 %d 条，删除重复 %d 条，剩 %d 条" % (len(rows), len(dup), len(rows) - len(dup)))

    # ---- 活动记录：完全重复的条目只留最新一条 ----
    rows = c.execute("SELECT id, kind, event_id, title, detail FROM history_log").fetchall()
    keep2 = {}
    for r in rows:
        key = (r["kind"] or "", r["event_id"] or "", r["title"] or "", r["detail"] or "")
        if key not in keep2 or r["id"] > keep2[key]:
            keep2[key] = r["id"]
    keep2_ids = set(keep2.values())
    dup2 = [r["id"] for r in rows if r["id"] not in keep2_ids]
    for i in dup2:
        c.execute("DELETE FROM history_log WHERE id=?", (i,))
    print("活动记录：原有 %d 条，删除重复 %d 条，剩 %d 条" % (len(rows), len(dup2), len(rows) - len(dup2)))

    # ---- 英文异常换中文 ----
    n = 0
    for r in c.execute("SELECT id, body FROM notifications").fetchall():
        body = r["body"] or ""
        if not body:
            continue
        if any(ch.isalpha() for ch in body) and ("错误" in body or "失败" in body or "Exception" in body or "Error" in body):
            new = errors_mod.friendly(body, body)
            if new != body:
                c.execute("UPDATE notifications SET body=? WHERE id=?", (new, r["id"]))
                n += 1
    print("通知里的英文提示改成中文：%d 条" % n)
    m = 0
    for r in c.execute("SELECT id, detail FROM history_log WHERE kind IN ('read_fail','error')").fetchall():
        d = r["detail"] or ""
        if d and any(ch.isalpha() for ch in d) and ("：" in d or ":" in d):
            new = errors_mod.friendly(d, d)
            if new != d:
                c.execute("UPDATE history_log SET detail=? WHERE id=?", (new, r["id"]))
                m += 1
    print("活动记录里的英文提示改成中文：%d 条" % m)

    c.commit()
    c.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
