"""相关性测量：提交线索 -> 等调查完 -> 输出前 N 条结果与相关性判定。

用来验收「前 5 条至少 4 条相关」这类指标，也能量化改动前后的差别。
用法：
    KR_TEST_USER=... KR_TEST_PASS=... python3 tests/measure_relevance.py "流浪地球2 在线观看"
    python3 tests/measure_relevance.py --event <事件ID>            # 量已有事件
    python3 tests/measure_relevance.py --event <事件ID> --rerun    # 先重新调查再量
"""
import argparse
import http.cookiejar
import json
import os
import sys
import time
import urllib.request

BASE = os.environ.get("KR_BASE", "https://8848-agq5qvrbk3hnjdvvdgkiproj3u.instabox.tech")


def make_opener():
    ck = http.cookiejar.CookieJar()
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(ck))


OPENER = make_opener()


def call(path, data=None, timeout=180):
    req = urllib.request.Request(BASE + path, data=data, method="POST" if data is not None else "GET")
    req.add_header("Content-Type", "application/json")
    if data is not None:
        req.add_header("X-KR-Client", "1")
    with OPENER.open(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def login():
    body = json.dumps({"user": os.environ.get("KR_TEST_USER", ""),
                      "pass": os.environ.get("KR_TEST_PASS", "")}).encode()
    call("/api/login", body)


def wait_report(eid, timeout=900):
    t0 = time.time()
    while time.time() - t0 < timeout:
        ev = call("/api/events/" + eid)
        if ev.get("status") in ("awaiting_action", "resolved", "dismissed"):
            return ev
        if ev.get("error"):
            return ev
        time.sleep(6)
    return call("/api/events/" + eid)


def show(ev, top=20):
    hits = ((ev.get("report") or {}).get("hits")) or []
    print("标题:", ev.get("title"))
    print("意图:", ev.get("intents"))
    print("关键词:", [(k.get("word"), k.get("score"), k.get("role"))
                      for k in (ev.get("keywords") or [])])
    print("命中条数:", len(hits))
    print("用过的渠道:", sorted(((ev.get("report") or {}).get("stats") or {}).get("per_source", {}).keys()))
    print("")
    print("前 %d 条：" % top)
    for i, h in enumerate(hits[:top], 1):
        mark = "*" if (h.get("subject_matched") or h.get("subject_hit")) else " "
        print("  %2d %s [%s/%s] %s" % (i, mark, h.get("source"), h.get("type"),
                       (h.get("title") or "")[:70]))
        if h.get("matched"):
            print("        命中:", "、".join(h.get("matched") or []), "| 查询词:", h.get("query") or "-")
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("clue", nargs="?", default="")
    ap.add_argument("--event", default="")
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--rerun", action="store_true", help="先重新调查再量")
    ap.add_argument("--keep", action="store_true", help="别删掉新建的事件")
    args = ap.parse_args()
    login()
    eid = args.event
    if not eid:
        if not args.clue:
            print("给一条线索，或者用 --event 指定已有事件")
            return 1
        body = json.dumps({"clue_type": "text", "clue": args.clue, "priority": "normal"}).encode()
        ev = call("/api/events", body)
        eid = ev.get("id")
        print("已登记:", eid, "-> 等待调查完成…")
        ev = wait_report(eid)
    else:
        if args.rerun:
            print("重新调查:", eid, "-> 等待调查完成…")
            call("/api/events/" + eid + "/rerun", b"{}")
        ev = wait_report(eid)
    show(ev, args.top)
    if eid and not args.keep and not args.event:
        try:
            call("/api/events/" + eid + "/delete", b"{}")
            print("\n（测试事件已删除）")
        except Exception as exc:
            print("清理失败:", exc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
