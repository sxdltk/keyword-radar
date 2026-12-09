"""批量上传 + 自动分组 + 双向引用的界面验证（真实浏览器）。

会起一个临时实例（独立数据目录），生成 4 张中文截图，走一遍前端流程。
"""
import io
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

FIX = ROOT / "tests" / "fixtures" / "batch"
OUT = ROOT / "docs"
PORT = 8901
BASE = "http://127.0.0.1:%d" % PORT

SHOTS = [
    ("Screenshot_20240513_1015.png", "2024-05-13 10:15", [
        "群晖 NAS 存储空间", "共享文件夹 容量 已用", "硬盘 阵列 状态 正常",
    ]),
    ("Screenshot_20240513_1432.png", "2024-05-13 14:32", [
        "在 NAS 上部署 SQL 数据库", "BitManage 管理界面 端口", "连接测试成功",
    ]),
    ("Screenshot_20240513_1440.png", "2024-05-13 14:40", [
        "BitManage 备份任务", "计划列表 定时策略",
    ]),
    ("Screenshot_20240512_2030.png", "2024-05-12 20:30", [
        "MiniMax 开放平台 API 文档", "接口密钥 调用示例",
    ]),
]


def make_images():
    from PIL import Image, ImageDraw, ImageFont

    cands = ["/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc",
             "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
             "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
    font_path = next((p for p in cands if os.path.exists(p)), None)
    FIX.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, stamp, lines in SHOTS:
        img = Image.new("RGB", (900, 520), (18, 22, 30))
        d = ImageDraw.Draw(img)
        f = ImageFont.truetype(font_path, 30) if font_path else ImageFont.load_default()
        fb = ImageFont.truetype(font_path, 24) if font_path else ImageFont.load_default()
        d.text((40, 28), stamp, font=fb, fill=(150, 160, 180))
        y = 90
        for line in lines:
            d.text((40, y), line, font=f, fill=(235, 240, 250))
            y += 62
        p = FIX / name
        img.save(p)
        paths.append(str(p))
    return paths


def main():
    from playwright.sync_api import sync_playwright

    paths = make_images()
    data_dir = ROOT / "tests" / ".ui-batch-data"
    subprocess.run(["rm", "-rf", str(data_dir)], check=False)
    env = dict(os.environ)
    env.update({"KR_DATA_DIR": str(data_dir), "KR_PORT": str(PORT), "KR_HOST": "127.0.0.1",
                "KR_OCR_CLI": "1"})
    proc = subprocess.Popen([sys.executable, str(ROOT / "run.py")], env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    errors = []
    try:
        for _ in range(60):
            try:
                urllib_get("/api/health")
                break
            except Exception:
                time.sleep(0.5)

        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.on("pageerror", lambda e: errors.append("pageerror: " + str(e)))
            page.on("console", lambda m: errors.append("console." + m.type + ": " + m.text) if m.type == "error" else None)
            page.goto(BASE, wait_until="networkidle")
            page.click('.sw[data-clue="image"]')
            page.wait_for_timeout(300)
            page.set_input_files("#eventFile", paths)
            page.wait_for_timeout(800)
            thumbs = page.locator(".thumb").count()
            print("缩略图数量:", thumbs)
            print("缩略图标题:", page.locator(".thumbs-head").inner_text().replace("\n", " "))
            page.screenshot(path=str(OUT / "10-batch-picked.png"), full_page=True)

            page.click("#createEventBtn")
            page.wait_for_function(
                "() => document.querySelector('#createHint') && "
                "document.querySelector('#createHint').textContent.indexOf('已拆成') >= 0",
                timeout=180000)
            print("分组提示:", page.locator("#createHint").inner_text())
            page.screenshot(path=str(OUT / "11-batch-grouped.png"), full_page=True)

            # 等事件列表刷新
            page.wait_for_function("() => document.querySelectorAll('#evList .ev-item').length >= 3",
                                   timeout=60000)
            items = page.locator("#evList .ev-item").count()
            print("事件列表条数:", items)
            for i in range(items):
                print("   -", page.locator("#evList .ev-item").nth(i).inner_text().replace("\n", " | ")[:110])
            rel_badges = page.locator("#evList .rel-badge").count()
            print("关联徽章数:", rel_badges)
            page.screenshot(path=str(OUT / "12-batch-list.png"), full_page=True)

            # 打开带关联的事件
            idx = 0
            for i in range(items):
                if page.locator("#evList .ev-item").nth(i).locator(".rel-badge").count():
                    idx = i
                    break
            page.locator("#evList .ev-item").nth(idx).click()
            page.wait_for_selector(".related-block", timeout=30000)
            print("相关主题块:", page.locator(".related-block").inner_text().replace("\n", " | ")[:200])
            print("配图数量:", page.locator(".shot-strip .shot, .clue-box img").count())
            page.screenshot(path=str(OUT / "13-batch-related.png"), full_page=True)

            browser.close()
    finally:
        try:
            proc.send_signal(signal.SIGTERM)
            proc.wait(timeout=10)
        except Exception:
            proc.kill()
    print("JS 错误:", errors if errors else "无")
    return 1 if errors else 0


def urllib_get(path):
    import urllib.request

    with urllib.request.urlopen(BASE + path, timeout=10) as r:
        return json.loads(r.read().decode("utf-8"))


if __name__ == "__main__":
    raise SystemExit(main())
