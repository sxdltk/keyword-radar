"""链接推送范围（设置页）：默认只推最好的一条。"""

from playwright.sync_api import sync_playwright

URL = "https://8848-agq5qvrbk3hnjdvvdgkiproj3u.instabox.tech"


def main():
    ok = True

    def check(cond, msg):
        nonlocal ok
        print(("  OK   " if cond else "  FAIL ") + msg)
        if not cond:
            ok = False

    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 1400, "height": 1000})
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(URL + "/", wait_until="networkidle")
        pg.wait_for_timeout(1200)
        pg.click('.tab[data-view="settings"]')
        pg.wait_for_timeout(1800)
        check(pg.query_selector("#lwMode") is not None, "有「推送范围」下拉")
        if pg.query_selector("#lwMode"):
            val = pg.eval_on_selector("#lwMode", "e => e.value")
            opts = pg.eval_on_selector_all("#lwMode option", "els => els.map(e => e.textContent.trim())")
            print("   当前:", val, "|", opts)
            check(val == "best", "当前是「只推最好的一条」")
        lim = pg.input_value("#lwLimit")
        print("   上限:", lim)
        check(int(lim) <= 5, "上限很小（%s）" % lim)
        check(not errs, "JS 错误：" + "; ".join(errs[:3]))
        b.close()

    print("\n结果：", "全部通过" if ok else "存在失败用例")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
