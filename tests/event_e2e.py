import json, time, urllib.request

BASE = "http://127.0.0.1:8848"


def post(path, payload=None, form=None):
    if form is not None:
        boundary = "----KRB"
        body = b""
        for k, v in form.items():
            body += ('--%s\r\nContent-Disposition: form-data; name="%s"; filename="%s"\r\n' % (boundary, k, v[0])).encode()
            body += b"Content-Type: image/png\r\n\r\n" + v[1] + b"\r\n"
        body += ("--%s--\r\n" % boundary).encode()
        req = urllib.request.Request(BASE + path, data=body, headers={"Content-Type": "multipart/form-data; boundary=" + boundary})
    else:
        req = urllib.request.Request(BASE + path, data=json.dumps(payload or {}).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read().decode())


def get(path, raw=False):
    with urllib.request.urlopen(BASE + path, timeout=180) as r:
        data = r.read().decode()
        return data if raw else json.loads(data)


print("=== 1. 登记事件（文字线索）===")
ev = post("/api/events", {"clue_type": "text", "clue": "FastAPI 服务在 Docker 里启动报 502 Bad Gateway，帮我找排查方案、源码和可用的镜像", "priority": "high", "custom": "@github fastapi docker 502"})
eid = ev["id"]
print("事件:", eid, "|", ev["title"], "| 状态:", ev["status_label"], "| 关键词:", [k["word"] for k in ev["keywords"][:6]])
print("意图:", ev["intents"])

print("\n=== 2. 后台自动调查 ===")
t0 = time.time()
while True:
    e = get("/api/events/" + eid)
    if e["status"] in ("awaiting_action", "resolved", "dismissed"):
        break
    time.sleep(2)
    if time.time() - t0 > 220:
        print("超时，状态:", e["status"])
        break
print("状态:", e["status"], e["status_label"], "| 阶段:", e["stage"], "| 耗时 %.1fs" % (time.time() - t0))
print("报告结论:", (e.get("summary") or "")[:220])
rep = e.get("report") or {}
print("结果数:", len(rep.get("hits") or []), "| 每渠道:", (rep.get("stats") or {}).get("per_source"))
print("时间线:")
for l in e.get("log") or []:
    print("   -", l["kind"], "|", l["message"][:80])

print("\n=== 3. 通知送达 ===")
inbox = get("/api/notifications")
print("通知数:", len(inbox["items"]), "| 未读:", inbox["unread"])
for n in inbox["items"][:3]:
    print("   *", n["title"], "|", (n.get("body") or "")[:90], "| event:", n["event_id"])

print("\n=== 4. 事件报告导出 ===")
md = get("/api/events/" + eid + "/report.md", raw=True)
print("md 长度:", len(md))
print(md[:700])

print("\n=== 5. 我正式处理并结案 ===")
r = post("/api/events/" + eid + "/resolve", {"note": "已按报告把 nginx 换成 1.25 并加上 proxy_read_timeout，问题消失"})
print("结案后状态:", r["status"], r["status_label"], "| 备注:", r["resolution"])
evs = get("/api/events")
print("事件总览:", evs["overview"])
for x in evs["events"]:
    print("   -", x["id"], x["status_label"], "|", x["title"][:40], "| 命中", x["hit_count"])
