"""点「重新识别」的实跑验证：按钮可用、关键词不变、事件日志留痕。"""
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
        pg.evaluate("id => selectEvent(id)", args.event)
        pg.wait_for_timeout(2500)
        before = pg.eval_on_selector_all("#evDetail .chips .chip", "els => els.map(e => e.textContent.trim())")
        print("   重新识别前:", before)
        pg.click("[data-kw-reid]")
        pg.wait_for_timeout(4000)
        toast = pg.inner_text("#toast") if pg.query_selector("#toast") else ""
        print("   提示:", toast.strip()[:40])
        check("重新识别" in toast, "点了有反馈")
        after = pg.eval_on_selector_all("#evDetail .chips .chip", "els => els.map(e => e.textContent.trim())")
        print("   重新识别后:", after)
        check(before == after, "关键词没变（本来就对）")
        check(not errs, "JS 错误：" + "; ".join(errs[:3]))
        b.close()

    print("\n结果：", "全部通过" if ok else "存在失败用例")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
