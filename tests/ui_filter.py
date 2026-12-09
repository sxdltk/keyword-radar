"""界面验收：搜集渠道多选 + 调查资料按渠道/关键词/时间筛选。

用法： python3 tests/ui_filter.py --url https://你的实例
默认跑公网实例。
"""
import argparse
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

DEFAULT_URL = "https://8848-agq5qvrbk3hnjdvvdgkiproj3u.instabox.tech"
DEFAULT_EVENT = "fb8b42c4679e"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=DEFAULT_URL)
    ap.add_argument("--event", default=DEFAULT_EVENT, help="一个有调查资料的事件 id")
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

        print("== 搜集渠道多选 ==")
        btn = pg.query_selector("#evSourcesBtn")
        check(btn is not None, "渲染出多选按钮")
        label0 = pg.inner_text("#evSourcesBtn").strip()
        check("全部渠道" in label0, "默认显示全部渠道：" + label0.split("\n")[0])
        btn.click()
        pg.wait_for_timeout(300)
        panel = pg.query_selector("#evSourcesPanel")
        check(panel is not None and panel.is_visible(), "点开下拉面板")
        boxes = pg.query_selector_all("#evSourcesList input[type=checkbox]")
        check(len(boxes) >= 5, "面板里有 %d 个渠道复选框" % len(boxes))
        geom = pg.evaluate("""() => {
          const b = document.querySelector('#evSourcesBtn');
          const p = document.querySelector('#evSourcesPanel');
          const items = [...document.querySelectorAll('.msel-item')];
          return {bw: Math.round(b.getBoundingClientRect().width),
                  pw: Math.round(p.getBoundingClientRect().width),
                  overflow: items.filter(i => i.scrollWidth > i.clientWidth + 1).length};
        }""")
        check(abs(geom["bw"] - geom["pw"]) <= 2, "面板宽度与按钮对齐（%d / %d）" % (geom["pw"], geom["bw"]))
        check(geom["overflow"] == 0, "没有折行的渠道名")
        boxes[0].click()
        pg.wait_for_timeout(200)
        label1 = pg.inner_text("#evSourcesBtn").strip()
        check("已选" in label1, "取消一个后显示已选数：" + label1.split("\n")[0])
        pg.click("#evSourcesAll")
        pg.wait_for_timeout(200)
        check("全部渠道" in pg.inner_text("#evSourcesBtn"), "全选后回到全部渠道")
        pg.click("#evSourcesNone")
        pg.wait_for_timeout(200)
        check("没勾" in pg.inner_text("#evSourcesBtn"), "全不选提示：" + pg.inner_text("#evSourcesBtn").split("\n")[0])
        pg.click("#evSourcesAll")
        pg.wait_for_timeout(200)

        print("== 调查资料筛选 ==")
        pg.goto(base + "/", wait_until="networkidle")
        pg.wait_for_timeout(1200)
        pg.evaluate("id => selectEvent(id)", args.event)
        pg.wait_for_timeout(2500)
        check(pg.query_selector("#evSrcRow") is not None, "渲染出渠道筛选行")
        check(pg.query_selector("#evTextFilter") is not None, "渲染出关键词输入框")
        check(pg.query_selector("#evTimeFilter") is not None, "渲染出时间选择")
        total = pg.eval_on_selector_all("#evResults .item", "els => els.length")
        chips = pg.query_selector_all("#evSrcRow .fchip")
        check(len(chips) >= 3, "渠道筛选 chip %d 个" % len(chips))
        chips[1].click()
        pg.wait_for_timeout(400)
        hint = pg.inner_text("#evFilterHint")
        print("   渠道筛选 →", hint)
        check("命中" in hint, "按渠道筛选有结果")
        pg.fill("#evTextFilter", "银行")
        pg.wait_for_timeout(600)
        kw = pg.inner_text("#evFilterHint")
        print("   关键词筛选 →", kw)
        check(kw != hint, "关键词过滤生效")
        pg.select_option("#evTimeFilter", "y1")
        pg.wait_for_timeout(500)
        t1 = pg.inner_text("#evFilterHint")
        print("   近一年 →", t1)
        pg.select_option("#evTimeFilter", "m1")
        pg.wait_for_timeout(500)
        t2 = pg.inner_text("#evFilterHint")
        print("   近一月 →", t2)
        check(t1 != t2, "时间筛选生效")
        pg.click("#evClearFilter")
        pg.wait_for_timeout(600)
        check(pg.input_value("#evTextFilter") == "", "清除后关键词框已清空")
        print("   清除后 →", pg.inner_text("#evFilterHint"))
        check(not errs, "JS 错误：" + "; ".join(errs[:3]))
        b.close()

    print("\n结果：", "全部通过" if ok else "存在失败用例")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())


if __name__ == "__main__":
    raise SystemExit(main())
