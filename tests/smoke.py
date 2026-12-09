import json, time, urllib.request
from PIL import Image, ImageDraw, ImageFont

BASE = "http://127.0.0.1:8848"


def post(path, payload=None, form=None):
    if form is not None:
        boundary = "----KRBoundary123"
        body = b""
        for k, v in form.items():
            head = '--%s\r\nContent-Disposition: form-data; name="%s"; filename="%s"\r\n' % (boundary, k, v[0])
            body += head.encode()
            body += b"Content-Type: image/png\r\n\r\n" + v[1] + b"\r\n"
        body += ("--%s--\r\n" % boundary).encode()
        req = urllib.request.Request(
            BASE + path, data=body,
            headers={"Content-Type": "multipart/form-data; boundary=" + boundary},
        )
    else:
        req = urllib.request.Request(
            BASE + path, data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode())


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=120) as r:
        return r.read().decode()


img = Image.new("RGB", (1200, 620), (24, 26, 32))
d = ImageDraw.Draw(img)
try:
    fnt = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 26)
    fnt2 = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 22)
except Exception:
    fnt = fnt2 = ImageFont.load_default()
d.rectangle([0, 0, 1200, 54], fill=(45, 48, 58))
d.text((20, 14), "root@prod-01: /var/www/app # docker compose up -d", font=fnt, fill=(120, 230, 160))
lines = [
    ('ERROR: for api  Service "api" is unhealthy', (255, 120, 130)),
    ("  Container api-1  Exit code 1", (210, 215, 225)),
    ("  Traceback (most recent call last):", (210, 215, 225)),
    ('    File "/app/main.py", line 42, in <module>', (210, 215, 225)),
    ("    psycopg2.OperationalError: could not connect to server", (255, 170, 120)),
    ("    Connection refused  5432", (255, 170, 120)),
    ("nginx 502 Bad Gateway upstream prematurely closed connection", (255, 170, 120)),
    ("FastAPI + PostgreSQL 15 部署失败，帮忙看看怎么修", (130, 200, 255)),
]
y = 90
for text, color in lines:
    d.text((24, y), text, font=fnt2, fill=color)
    y += 44
img.save("/workspace/keyword-radar/tests/fixtures/error_shot.png")

with open("/workspace/keyword-radar/tests/fixtures/error_shot.png", "rb") as f:
    png = f.read()

res = post("/api/analyze/image", form={"image": ("test_shot.png", png)})
print("=== IMAGE ANALYZE ===")
print("engine:", res.get("engine"), "confidence:", res.get("confidence"))
print("ocr_text:", (res.get("ocr_text") or "")[:320].replace("\n", " | "))
print("keywords:", [(k["word"], round(k["score"], 2), k["type"]) for k in res.get("keywords", [])][:14])
print("intents:", res.get("intents"))
print("warnings:", res.get("warnings"))

res2 = post("/api/analyze/text", {"text": "我在用 FastAPI 部署到 Kubernetes，想找官方 Docker 镜像和 docker-compose 部署教程，最好还有可下载的源码"})
print("\n=== TEXT ANALYZE ===")
print("keywords:", [(k["word"], round(k["score"], 2), k["type"]) for k in res2.get("keywords", [])][:14])
print("intents:", res2.get("intents"))
print("suggested:", (res2.get("suggested_queries") or [])[:6])
