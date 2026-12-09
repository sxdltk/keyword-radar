import json, time, urllib.request, urllib.error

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
        req = urllib.request.Request(BASE + path, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read().decode())


def get(path, raw=False):
    with urllib.request.urlopen(BASE + path, timeout=180) as r:
        data = r.read().decode()
        return data if raw else json.loads(data)


png = open("/tmp/test_shot.png", "rb").read()
ana = post("/api/analyze/image", form={"image": ("test_shot.png", png)})
print("=== 1. 截图识别 ===")
print("engine:", ana["engine"], "confidence:", ana["confidence"])
print("keywords:", [k["word"] for k in ana["keywords"][:10]])
print("intents:", ana["intents"])

kws = ana["keywords"][:6]
t0 = time.time()
r = post("/api/collect", {"keywords": kws, "custom": "@github docker compose 部署示例", "sources": None, "intents": ana["intents"], "title": "截图情报 · 部署排错"})
tid = r["task_id"]
print("\n=== 2. 检索任务", tid, "===")
while True:
    t = get("/api/task/" + tid)
    if t["status"] in ("done", "error"):
        break
    time.sleep(1.2)
print("status:", t["status"], "耗时 %.1fs" % (time.time() - t0), "err:", t.get("error"))
res = t.get("result") or {}
print("requests:", res["stats"]["requests"], "hits:", len(res["hits"]))
print("per_source:", json.dumps(res["stats"]["per_source"], ensure_ascii=False))
print("errors:", json.dumps(res["stats"]["errors"], ensure_ascii=False))
from collections import Counter
print("类型分布:", dict(Counter(h["type_label"] for h in res["hits"])))
print("\n--- 前 12 条 ---")
for h in res["hits"][:12]:
    print("  [%s/%s] %s" % (h["type_label"], h["source"], h["title"][:60]))
sw = res.get("software") or {}
print("\n=== 3. 获取软件 ===")
print("installs:", len(sw.get("installs") or []), "downloads:", len(sw.get("downloads") or []), "packages:", len(sw.get("packages") or []))
for i in (sw.get("installs") or [])[:6]:
    print("   ", i.get("command"))
for d in (sw.get("downloads") or [])[:3]:
    print("   DL", d.get("repo"), d.get("tag"), "assets:", len(d.get("assets") or []))
    for a in (d.get("assets") or [])[:2]:
        print("       ", a.get("name"), "->", (a.get("url") or "")[:70])

print("\n=== 4. 导出 ===")
md = get("/api/export/" + tid + ".md", raw=True)
js = get("/api/export/" + tid + ".json", raw=True)
html = get("/api/export/" + tid + ".html", raw=True)
print("md:", len(md), "bytes | json:", len(js), "bytes | html:", len(html), "bytes")
print(md[:420])

print("\n=== 5. 页面摘要 ===")
target = res["hits"][0]["url"]
try:
    s = get("/api/summary?url=" + urllib.parse.quote(target, safe=""))
    print("title:", s.get("title", "")[:60])
    print("engine:", s.get("engine"), "| summary:", (s.get("summary") or "")[:150])
    print("bullets:", len(s.get("bullets") or []))
except Exception as exc:
    print("summary err:", exc)

print("\n=== 6. 收藏 / 历史 ===")
fav = post("/api/favorite", {"url": target, "title": res["hits"][0]["title"], "source": res["hits"][0]["source"]})
print("favorited:", fav["favorited"])
print("history tasks:", len(get("/api/history")["tasks"]))
print("favorites:", len(get("/api/favorites")["favorites"]))
