"""UI 验证：真实浏览器里跑一遍截图 -> 识别 -> 搜集 -> 导出。"""
import os
import sys
import time

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8848"
OUT = "/workspace/keyword-radar/docs"
os.makedirs(OUT, exist_ok=True)
SHOT = "/workspace/keyword-radar/tests/fixtures/error_shot.png"

errors = []

with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 1440, "height": 1000})
    page.on("pageerror", lambda e: errors.append("pageerror: " + str(e)))
    page.on("console", lambda m: errors.append("console." + m.type + ": " + m.text) if m.type == "error" else None)

    page.goto(BASE, wait_until="networkidle")
    page.click('.tab[data-view="main"]')
    page.wait_for_timeout(500)
    page.screenshot(path=OUT + "/01-home.png", full_page=True)
    print("title:", page.title())
    print("渠道数:", page.locator(".src").count())

    # 上传截图并识别
    page.set_input_files("#fileInput", SHOT)
    page.wait_for_timeout(600)
    page.click("#analyzeBtn")
    page.wait_for_selector("#kwChips .chip", timeout=60000)
    chips = page.locator("#kwChips .chip").count()
    print("关键词 chips:", chips)
    for i in range(min(chips, 8)):
        print("   -", page.locator("#kwChips .chip").nth(i).inner_text().replace("\n", " "))
    page.screenshot(path=OUT + "/02-keywords.png", full_page=True)

    # 搜集
    page.click("#collectBtn")
    page.wait_for_selector("#resultsCard:not(.hidden)", timeout=240000)
    page.wait_for_selector("#results .item", timeout=240000)
    time.sleep(1.5)
    items = page.locator("#results .item").count()
    filters = page.locator("#filterRow .fchip").count()
    cmds = page.locator(".software-block .cmd").count()
    print("结果卡片:", items, "| 分类页签:", filters, "| 安装命令:", cmds)
    print("进度文案:", page.locator("#progressStage").inner_text())
    for i in range(min(items, 6)):
        txt = page.locator("#results .item").nth(i).inner_text().replace("\n", " | ")
        print("   *", txt[:120])
    page.screenshot(path=OUT + "/03-results.png", full_page=True)

    # 导出链接可用性
    for key in ["#expMd", "#expJson", "#expHtml"]:
        href = page.locator(key).get_attribute("href")
        print(key, "->", href)

    # 历史视图
    page.click('.tab[data-view="history"]')
    page.wait_for_timeout(1200)
    print("历史条目:", page.locator(".hist").count())
    page.screenshot(path=OUT + "/04-history.png", full_page=True)

    # 设置视图
    page.click('.tab[data-view="settings"]')
    page.wait_for_timeout(800)
    print("设置页字段:", page.locator(".form-grid input").count())
    page.screenshot(path=OUT + "/05-settings.png", full_page=True)

    browser.close()

print("JS 错误:", errors if errors else "无")
sys.exit(0)
