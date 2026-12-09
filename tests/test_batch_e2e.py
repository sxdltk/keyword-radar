"""批量上传端到端验证：4 张截图 -> 自动分组 -> 双向引用 -> 调查 -> 报告。

用法： python3 tests/test_batch_e2e.py
"""
import io
import json
import os
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TMP = tempfile.mkdtemp(prefix="kr-batch-e2e-")
os.environ["KR_DATA_DIR"] = TMP
os.environ["KR_OCR_CLI"] = "1"
os.environ["KR_PORT"] = "8899"
os.environ["KR_HOST"] = "127.0.0.1"

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

FONT_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]

SHOTS = [
    ("Screenshot_20240513_1015.png", "2024-05-13 10:15", [
        "群晖 NAS 存储空间",
        "共享文件夹 容量 已用",
        "硬盘 阵列 状态 正常",
    ]),
    ("Screenshot_20240513_1432.png", "2024-05-13 14:32", [
        "在 NAS 上部署 SQL 数据库",
        "BitManage 管理界面 端口",
        "连接测试成功",
    ]),
    ("Screenshot_20240513_1440.png", "2024-05-13 14:40", [
        "BitManage 备份任务",
        "计划列表 定时策略",
    ]),
    ("Screenshot_20240512_2030.png", "2024-05-12 20:30", [
        "MiniMax 开放平台 API 文档",
        "接口密钥 调用示例",
    ]),
]


def font(size):
    for p in FONT_CANDIDATES:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                continue
    return ImageFont.load_default()


def make_image(lines, stamp):
    img = Image.new("RGB", (900, 520), (18, 22, 30))
    d = ImageDraw.Draw(img)
    d.text((40, 30), stamp, font=font(26), fill=(150, 160, 180))
    y = 90
    for line in lines:
        d.text((40, y), line, font=font(34), fill=(235, 240, 250))
        y += 60
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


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


def post(path, body, ctype):
    req = urllib.request.Request("http://127.0.0.1:8899" + path, data=body, headers={"Content-Type": ctype})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def get(path):
    with urllib.request.urlopen("http://127.0.0.1:8899" + path, timeout=30) as r:
        raw = r.read()
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return raw


def main():
    from app.server import Handler
    from app.store import init_db
    from http.server import ThreadingHTTPServer

    init_db()
    httpd = ThreadingHTTPServer(("127.0.0.1", 8899), Handler)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    time.sleep(0.6)

    images = [(name, make_image(lines, stamp)) for name, stamp, lines in SHOTS]
    body, ctype = multipart(images, {"priority": "normal", "sources": '["github"]', "custom": ""})
    res = post("/api/events/batch", body, ctype)

    print("分组数：", res["groups"], " 线索数：", res["items"], " 关联数：", res["relations"])
    for ev in res["events"]:
        print("   · %s | %s | 关键词：%s" % (
            ev["id"], ev["title"],
            "、".join((k.get("word") or "") for k in (ev.get("keywords") or [])[:5])))
    for link in res["links"]:
        print("   关联：%s <-> %s （%s）" % (link["a_title"], link["b_title"], link["reason"]))

    ok = True
    if res["groups"] != 3:
        print("!! 期望 3 个事件，实际", res["groups"])
        ok = False
    if not res["links"]:
        print("!! 缺少组间双向引用")
        ok = False
    else:
        pair = set()
        for link in res["links"]:
            pair.add(frozenset([link["a"], link["b"]]))
        # nas 组必须与 部署sql 组互相关联
        nas_ev = [e for e in res["events"] if "nas" in " ".join((k.get("word") or "").lower() for k in (e.get("keywords") or []))]
        deploy_ev = [e for e in res["events"] if "sql" in " ".join((k.get("word") or "").lower() for k in (e.get("keywords") or []))]
        if nas_ev and deploy_ev and frozenset([nas_ev[0]["id"], deploy_ev[0]["id"]]) not in pair:
            print("!! nas 与 部署sql 没有互相关联")
            ok = False

    # 等调查完成
    deadline = time.time() + 240
    while time.time() < deadline:
        evs = get("/api/events")["events"]
        if evs and all(e["status"] in ("awaiting_action", "resolved", "dismissed") for e in evs):
            break
        time.sleep(3)
    evs = get("/api/events")["events"]
    for e in evs:
        print("   状态 %-14s %-28s 资料 %s 条" % (e["status"], e["title"][:26], e.get("hit_count")))

    # 双向引用落库
    for ev in res["events"]:
        detail = get("/api/events/" + ev["id"])
        if ev["related"]:
            print("   %s 的相关主题：%s" % (ev["title"], [r["title"] for r in detail["related"]]))
            for r in detail["related"]:
                back = get("/api/events/" + r["id"])
                if not any(x.get("id") == ev["id"] for x in back.get("related") or []):
                    print("!! 反向引用缺失：%s -> %s" % (ev["title"], r["title"]))
                    ok = False
        if detail.get("images"):
            raw = get("/api/events/%s/image/0" % ev["id"])
            if not isinstance(raw, bytes) or not raw.startswith(b"\x89PNG"):
                print("!! 图片读取失败", ev["id"])
                ok = False

    # 报告里带相关主题
    for ev in res["events"]:
        if ev["related"]:
            md = get("/api/events/%s/report.md" % ev["id"]).decode("utf-8")
            if "相关主题" not in md:
                print("!! 报告缺少相关主题章节", ev["id"])
                ok = False
            else:
                print("   报告相关主题章节 OK:", ev["title"])

    httpd.shutdown()
    print("\n结果：", "全部通过" if ok else "存在失败项")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
