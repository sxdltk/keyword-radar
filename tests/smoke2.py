import json, time, urllib.request

BASE = "http://127.0.0.1:8848"


def post(path, payload):
    req = urllib.request.Request(BASE + path, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read().decode())


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=180) as r:
        return json.loads(r.read().decode())


ana = post("/api/analyze/text", {"text": "我要把 FastAPI 部署到 Kubernetes，需要 Docker 镜像、docker-compose 部署教程和源码"})
print("文字识别:", [k["word"] for k in ana["keywords"][:8]], "| intents:", ana["intents"])

r = post("/api/collect", {
    "keywords": ana["keywords"][:4],
    "custom": "",
    "sources": ["github", "juejin", "csdn", "dockerhub", "bing", "npm"],
    "intents": ana["intents"],
    "title": "FastAPI 部署情报",
})
tid = r["task_id"]
t0 = time.time()
while True:
    t = get("/api/task/" + tid)
    if t["status"] in ("done", "error"):
        break
    time.sleep(1.2)
res = t.get("result") or {}
print("状态:", t["status"], "耗时 %.1fs" % (time.time() - t0), "| hits:", len(res["hits"]))
print("每渠道:", res["stats"]["per_source"], "| errors:", res["stats"]["errors"])
sw = res["software"]
print("安装命令:", [i["command"] for i in sw["installs"][:6]])
print("下载:", [(d["repo"], d["tag"], len(d["assets"])) for d in sw["downloads"][:3]])
from collections import Counter
print("类型:", dict(Counter(h["type_label"] for h in res["hits"])))
for h in res["hits"][:5]:
    print("  -", h["type_label"], "|", h["title"][:60])
