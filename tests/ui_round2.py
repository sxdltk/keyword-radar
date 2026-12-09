#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本轮新增功能的界面验收（浏览器实测）。

覆盖：图片缩略图+灯箱 / 底部操作栏常驻 / 关键词增删改 / 收藏挂事件 / 历史三段 / 读页面弹窗。

用法： python3 tests/ui_round2.py --url https://你的实例 --event 事件id
"""
import argparse

from playwright.sync_api import sync_playwright

DEFAULT_URL = "https://8848-agq5qvrbk3hnjdvvdgkiproj3u.instabox.tech"
DEFAULT_EVENT = "fb8b42c4679e"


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
        pg.wait_for_timeout(1200)

        print("== 事件图片：缩略图 + 点击放大 ==")
        pg.evaluate("id => selectEvent(id)", args.event)
        pg.wait_for_timeout(2500)
        img = pg.query_selector(".clue-box img, .shot")
        check(img is not None, "事件里有线索截图")
        if img:
            h = img.evaluate("e => e.getBoundingClientRect().height")
            w = img.evaluate("e => e.getBoundingClientRect().width")
            check(h <= 165, "缩略图高度 %dpx（不是原图大小）" % h)
            img.click()
            pg.wait_for_timeout(900)
            lb = pg.query_selector(".lightbox")
            check(lb is not None and lb.is_visible(), "点击后打开灯箱")
            if lb:
                big = lb.query_selector("img")
                if big:
                    bh = big.evaluate("e => e.getBoundingClientRect().height")
                    check(bh > h, "灯箱大图 %dpx > 缩略图 %dpx" % (bh, h))
            pg.keyboard.press("Escape")
            pg.wait_for_timeout(400)
            check(pg.query_selector(".lightbox") is None, "Esc 关闭灯箱")

        print("== 底部操作栏常驻 ==")
        pg.evaluate("() => window.scrollTo(0, document.body.scrollHeight)")
        pg.wait_for_timeout(600)
        geo = pg.evaluate("""() => {
          const a = document.querySelector('.actions-bar');
          if (!a) return null;
          const r = a.getBoundingClientRect();
          return {pos: getComputedStyle(a).position, bottom: Math.round(r.bottom),
                  vh: window.innerHeight, top: Math.round(r.top)};
        }""")
        check(geo is not None, "渲染出操作栏")
        if geo:
            check(geo["pos"] == "sticky", "position=%s（吸底）" % geo["pos"])
            check(geo["bottom"] <= geo["vh"] + 4 and geo["top"] < geo["vh"],
                  "滚到底后操作栏仍在视口内（top=%d bottom=%d vh=%d）" % (geo["top"], geo["bottom"], geo["vh"]))
        check(pg.inner_text(".actions-bar").find("我已处理，正式结案") >= 0, "结案按钮常驻")

        print("== 关键词增删改 ==")
        before = pg.evaluate("() => (EV.current.keywords || []).map(k => k.word || k)")
        check(len(before) > 0, "事件原关键词 %d 个：%s" % (len(before), "、".join(before)))
        pg.click("[data-kw-edit]")
        pg.wait_for_timeout(400)
        check(pg.query_selector("#kwEditBox") is not None, "进入编辑态")
        pg.click("#kwEditBox .x")
        pg.wait_for_timeout(300)
        draft = pg.evaluate("() => EV.kwDraft.map(k => k.word || k)")
        check(len(draft) == len(before) - 1, "删掉一个：%s" % "、".join(draft))
        pg.fill("#kwNew", "验收临时词")
        pg.press("#kwNew", "Enter")
        pg.wait_for_timeout(300)
        draft2 = pg.evaluate("() => EV.kwDraft.map(k => k.word || k)")
        check(len(draft2) == len(before), "新增一个：%s" % "、".join(draft2))
        pg.click("[data-kw-save]")
        pg.wait_for_timeout(2500)
        after = pg.evaluate("() => (EV.current.keywords || []).map(k => k.word || k)")
        check(len(after) == len(before), "保存后关键词数量 %d 个" % len(after))
        check("验收临时词" in after, "新关键词已落库")
        # 还原现场：写回原关键词后重新拉一次事件，确认服务端确实还原了
        pg.evaluate("""async (kw) => {
          await api('/api/events/' + EV.current.id + '/keywords',
            {method:'POST', headers:{'Content-Type':'application/json'},
             body: JSON.stringify({keywords: kw, rerun: false})});
        }""", before)
        pg.wait_for_timeout(1000)
        pg.evaluate("id => selectEvent(id)", args.event)
        pg.wait_for_timeout(2500)
        restored = pg.evaluate("() => (EV.current.keywords || []).map(k => k.word || k)")
        check(restored == before, "已还原原关键词：%s" % "、".join(restored))

        print("== 收藏挂在事件上 ==")
        favbtn = pg.query_selector("#evResults [data-act=fav]")
        check(favbtn is not None, "调查资料里有收藏按钮")
        if favbtn:
            favbtn.click()
            pg.wait_for_timeout(1200)
            pg.click('.tab[data-view="favorites"]')
            pg.wait_for_timeout(1500)
            txt = pg.inner_text("#favList")
            check("属于事件" in txt, "收藏页显示「属于事件：…」")
            check("打开事件" in txt, "收藏页有「打开事件」按钮")
            # 还原
            pg.click('.tab[data-view="console"]')
            pg.wait_for_timeout(800)
            pg.evaluate("id => selectEvent(id)", args.event)
            pg.wait_for_timeout(2200)
            fb2 = pg.query_selector("#evResults [data-act=fav]")
            if fb2:
                fb2.click()
                pg.wait_for_timeout(1000)

        print("== 历史三段 ==")
        pg.click('.tab[data-view="history"]')
        pg.wait_for_timeout(1800)
        h = pg.inner_text("#historyList")
        for seg in ("事件台账", "活动记录", "检索任务"):
            check(seg in h, "历史里有「%s」" % seg)
        rows = pg.eval_on_selector_all("#historyList .hist-row", "els => els.length")
        check(rows > 0, "历史条目 %d 行" % rows)

        print("== 读页面弹窗（反爬提示）==")
        pg.click('.tab[data-view="console"]')
        pg.wait_for_timeout(600)
        pg.evaluate("() => openSummary({url:'https://www.right.com.cn/', title:'恩山无线'})")
        pg.wait_for_timeout(18000)
        m = pg.inner_text("#modalBody")
        check(len(m) > 10, "弹窗有内容")
        check(("拦截" in m) or ("403" in m) or ("反爬" in m), "反爬时给出可读原因")
        check("用浏览器直接打开这个页面" in m, "给出浏览器直开链接")
        check("站点 Cookie" in m, "提示去设置站点 Cookie")
        pg.click("#modalClose")

        print("== 读页面弹窗（正常页面）==")
        pg.evaluate("() => openSummary({url:'http://www.chinadsl.net/forum.php', title:'宽带技术网'})")
        pg.wait_for_timeout(12000)
        m2 = pg.inner_text("#modalBody")
        check("宽带技术网" in m2, "GBK 页面标题解码正常")
        check(len(m2) > 40, "有正文摘要")
        check(not errs, "JS 错误：" + "; ".join(errs[:3]))
        b.close()

    print("\n结果：", "全部通过" if ok else "存在失败用例")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
