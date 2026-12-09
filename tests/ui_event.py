"""事件台 UI 验证：登记线索 -> 自动调查 -> 通知送达 -> 正式结案。"""
import os
import time

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8848"
OUT = "/workspace/keyword-radar/docs"
os.makedirs(OUT, exist_ok=True)

errors = []
with sync_playwright() as p:
    browser = p.chromium.launch()
    ctx = browser.new_context(viewport={"width": 1500, "height": 1000}, permissions=["notifications"])
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append("pageerror: " + str(e)))
    page.on("console", lambda m: errors.append("console.error: " + m.text) if m.type == "error" else None)

    page.goto(BASE, wait_until="networkidle")
    page.screenshot(path=OUT + "/10-console-empty.png", full_page=True)
    print("标题:", page.title())
    print("事件数:", page.locator(".ev-item").count())

    # 1) 登记线索
    page.fill("#clueText", "Kubernetes 里 Nginx 反代 FastAPI 报 502 Bad Gateway，要找排查方案、官方示例仓库和可用的 Docker 镜像")
    page.select_option("#evPriority", "high")
    page.click("#createEventBtn")
    page.wait_for_selector(".ev-item", timeout=30000)
    print("已登记事件:", page.locator(".ev-item .t").first.inner_text())
    print("状态:", page.locator("#evDetail .st").first.inner_text())
    page.screenshot(path=OUT + "/11-console-investigating.png", full_page=True)

    # 2) 等待自动调查完成
    deadline = time.time() + 220
    status = ""
    while time.time() < deadline:
        status = page.locator("#evDetail .st").first.inner_text()
        if status.strip() in ("待我处理", "已处理"):
            break
        page.wait_for_timeout(2500)
    print("调查后状态:", status)
    hits = page.locator("#evResults .item").count()
    cmds = page.locator("#software-block .cmd, .software-block .cmd").count()
    print("报告卡片:", hits, "| 安装命令:", cmds)
    print("结论:", (page.locator(".report-summary").inner_text()[:160] if page.locator(".report-summary").count() else "-"))
    print("时间线条目:", page.locator(".tl-item").count())
    page.screenshot(path=OUT + "/12-console-report.png", full_page=True)

    # 3) 通知送达
    page.wait_for_timeout(9000)
    badge = page.locator("#unreadBadge")
    print("未读角标:", badge.inner_text() if not badge.is_hidden() else "无")
    page.click("#bellBtn")
    page.wait_for_timeout(1500)
    print("收件箱条目:", page.locator(".inbox-item").count())
    if page.locator(".inbox-item").count():
        print("通知标题:", page.locator(".inbox-item .t").first.inner_text())
    page.screenshot(path=OUT + "/13-inbox.png", full_page=True)
    page.click("#closeDrawer")

    # 4) 正式处理并结案
    page.fill("#evNote", "已按报告给 nginx 加了 proxy_read_timeout 并回滚到 1.24，502 消失")
    page.click('[data-ea="resolve"]')
    page.wait_for_timeout(2000)
    print("结案后状态:", page.locator("#evDetail .st").first.inner_text())
    print("结案备注:", (page.locator(".actions-bar .hint").inner_text() if page.locator(".actions-bar .hint").count() else "-"))
    page.screenshot(path=OUT + "/14-console-resolved.png", full_page=True)

    browser.close()

print("JS 错误:", errors if errors else "无")
