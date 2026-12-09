"""本轮改造的界面验收：主要内容关键词 / 重新识别 / 影视资源分类 / 不再出现安装命令。

用法： python3 tests/ui_media.py --url https://你的实例 --event 事件id
"""
import argparse

from playwright.sync_api import sync_playwright

DEFAULT_URL = "https://8848-agq5qvrbk3hnjdvvdgkiproj3u.instabox.tech"
DEFAULT_EVENT = "1811f546598c"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=DEFAULT_URL)
    ap.add_argument("--event", default=DEFAULT_EVENT)
    args = ap.parse_args()
    base = args.url.rstrip("/")
    ok = True

    def check(cond, msg):
        nonlocal ok
        print(("  OK   " if cond else "  FAIL ") + msg)
        if not cond:
            ok = False

    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 1500, "height": 1000})
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(base + "/", wait_until="networkidle")
        pg.wait_for_timeout(1500)

        print("== 事件台头部 ==")
        check(pg.query_selector("#rerunAllEvents") is not None, "有「全部重新调查」按钮")

        print("== 主要内容关键词 ==")
        pg.evaluate("id => selectEvent(id)", args.event)
        pg.wait_for_timeout(3000)
        chips = pg.eval_on_selector_all("#evDetail .chips .chip", "els => els.map(e => e.textContent.trim())")
        print("   关键词:", chips)
        check(any("坤仔电影" in c for c in chips), "关键词里有发布者")
        check(any("嫌疑人" in c for c in chips), "关键词里有作品名")
        check(not any(c.startswith("热点") or c.startswith("直播") or c.startswith("商城") for c in chips), "界面词没进关键词")
        check(pg.query_selector("[data-kw-reid]") is not None, "有「重新识别」按钮")

        print("== 报告里没有安装命令 ==")
        sw = pg.query_selector("#evDetail .software-block")
        check(sw is None, "不出现「获取软件 · 安装命令与下载地址」")

        print("== 资料分类 ==")
        types = pg.eval_on_selector_all("#evTypeRow .fchip", "els => els.map(e => e.textContent.trim())")
        print("   分类:", types)
        check(any("影视资源" in t for t in types), "有「影视资源」分类")

        print("== JS 错误 ==")
        check(not errs, "JS 错误：" + "; ".join(errs[:3]))
        b.close()

    print("\n结果：", "全部通过" if ok else "存在失败用例")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
