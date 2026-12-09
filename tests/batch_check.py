"""对运行中的实例做一次批量分组验收（可用 --url 指定实例，结束后清理测试事件）。"""
import argparse
import json
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "batch"


def multipart(images, fields):
    boundary = "----krbatch" + str(int(time.time() * 1000))
    body = b""
    for name, value in fields.items():
        body += ("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n" % (boundary, name, value)).encode("utf-8")
    for fname, data in images:
        body += ("--%s\r\nContent-Disposition: form-data; name=\"image\"; filename=\"%s\"\r\n"
                 "Content-Type: image/png\r\n\r\n" % (boundary, fname)).encode("utf-8")
        body += data + b"\r\n"
    body += ("--%s--\r\n" % boundary).encode("utf-8")
    return body, "multipart/form-data; boundary=" + boundary


def call(base, path, body=None, ctype=None, method=None):
    url = base + path
    if body is None:
        req = urllib.request.Request(url)
    else:
        req = urllib.request.Request(url, data=body, headers={"Content-Type": ctype}, method=method or "POST")
    with urllib.request.urlopen(req, timeout=120) as r:
        raw = r.read()
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception:
        return raw


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8848")
    ap.add_argument("--keep", action="store_true", help="保留测试事件")
    args = ap.parse_args()
    base = args.url.rstrip("/")

    files = sorted(FIX.glob("*.png"))
    images = [(p.name, p.read_bytes()) for p in files]
    body, ctype = multipart(images, {"priority": "normal", "sources": '["github"]', "custom": ""})
    res = call(base, "/api/events/batch", body, ctype)
    print("分组数：", res["groups"], " 线索数：", res["items"], " 关联数：", res["relations"])
    for ev in res["events"]:
        print("   ·", ev["title"], "|", "、".join((k.get("word") or "") for k in (ev.get("keywords") or [])[:5]))
    for link in res["links"]:
        print("   关联：", link["a_title"], "<->", link["b_title"], "（", link["reason"], "）")

    ok = res["groups"] == 3 and len(res["links"]) >= 1
    ids = [ev["id"] for ev in res["events"]]

    # 等调查完成，确认报告里有「相关主题」章节
    deadline = time.time() + 300
    while time.time() < deadline:
        evs = call(base, "/api/events")["events"]
        mine = [e for e in evs if e["id"] in ids]
        if mine and all(e["status"] in ("awaiting_action", "resolved", "dismissed") for e in mine):
            break
        time.sleep(4)
    for eid in ids:
        d = call(base, "/api/events/" + eid)
        rel = d.get("related") or []
        print("   %s | 状态 %s | 资料 %s 条 | 相关主题 %d | 配图 %d | 时间线索 %s" % (
            d["title"][:24], d["status"], d.get("hit_count"), len(rel),
            len(d.get("images") or []), d.get("time_hint") or "-"))
        if rel:
            md = call(base, "/api/events/%s/report.md" % eid)
            if isinstance(md, bytes):
                md = md.decode("utf-8")
            if "相关主题" not in md:
                print("   !! 报告缺少相关主题章节")
                ok = False
            for r in rel:
                back = call(base, "/api/events/" + r["id"])
                if not any(x.get("id") == eid for x in (back.get("related") or [])):
                    print("   !! 反向引用缺失")
                    ok = False

    if not args.keep:
        for eid in ids:
            call(base, "/api/events/" + eid + "/delete", b"{}", "application/json")
        print("已清理测试事件", len(ids), "个")
    print("结果：", "通过" if ok else "有问题")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
