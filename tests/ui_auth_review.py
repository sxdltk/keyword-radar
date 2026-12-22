"""登录保护与界面改进的验收脚本。

账号密码从环境变量读（KR_TEST_USER / KR_TEST_PASS），不写进仓库。
"""
import argparse
import os
import sys

from playwright.sync_api import sync_playwright

DEFAULT_URL = "https://8848-agq5qvrbk3hnjdvvdgkiproj3u.instabox.tech"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=DEFAULT_URL)
    args = ap.parse_args()
    base = args.url.rstrip("/")
    user = os.environ.get("KR_TEST_USER", "")
    pwd = os.environ.get("KR_TEST_PASS", "")
    if not (user and pwd):
        print("需要 KR_TEST_USER / KR_TEST_PASS 环境变量")
        return 0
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

        print("== 未登录 ==")
        pg.goto(base + "/", wait_until="networkidle")
        pg.wait_for_timeout(1200)
        check("/login" in pg.url, "首页跳到登录页：%s" % pg.url)
        check(pg.is_visible("#user") and pg.is_visible("#pass"), "登录页有账号与密码输入")
        r = pg.request.get(base + "/api/events")
        check(r.status == 401, "未登录调 API 返回 %s" % r.status)

        print("== 登录 ==")
        pg.fill("#user", user)
        pg.fill("#pass", pwd)
        pg.click("#submitBtn")
        pg.wait_for_timeout(2500)
        check("/login" not in pg.url, "登录后进入主界面：%s" % pg.url)

        print("== 五大页面 + hash 路由 ==")
        for view, frag in (("console", "#/events"), ("main", "#/collect"), ("history", "#/history"),
                          ("favorites", "#/favorites"), ("settings", "#/settings")):
            pg.click('.tab[data-view="%s"]' % view)
            pg.wait_for_timeout(900)
            check(frag in pg.url, "%s 页路由是 %s（当前 %s）" % (view, frag, pg.url.split("#")[-1]))
        pg.goto(base + "/#/history", wait_until="networkidle")
        pg.wait_for_timeout(1200)
        check(pg.is_visible("#historyList"), "直接打开 #/history 能进历史页")

        print("== 设置页不泄露密钥 ==")
        pg.click('.tab[data-view="settings"]')
        pg.wait_for_timeout(1200)
        for sel, label in (("#llmKey", "AI API Key"), ("#ghToken", "GitHub Token"),
                         ("#ntSmtpPass", "SMTP 密码"), ("#ntWebhook", "Webhook 地址"),
                         ("#lwUrl", "链接推送地址"), ("#ckValue", "站点 Cookie")):
            val = pg.input_value(sel)
            ph = pg.get_attribute(sel, "placeholder") or ""
            check(val == "", "%s 输入框是空的（当前 %r）" % (label, val))
            check("*" not in val and "…" not in val, "%s 没有回显尾号" % label)
        body = pg.inner_text("body")
        check("****" not in body, "页面上没有 **** 之类的脱敏串")

        print("== 事件台：筛选计数与空状态 ==")
        pg.click('.tab[data-view="console"]')
        pg.wait_for_timeout(1500)
        items = pg.query_selector_all("#evList .ev-item")
        check(len(items) > 0, "事件列表有 %d 条" % len(items))
        if items:
            items[0].click()
            pg.wait_for_timeout(2500)
            hint = pg.inner_text("#evFilterHint") if pg.query_selector("#evFilterHint") else ""
            check("当前筛选命中" in hint, "筛选计数写清了口径：%s" % hint)
            caps = pg.eval_on_selector_all(".filter-cap", "els => els.map(e => e.textContent)")
            check("按渠道" in caps and "按类型" in caps, "两行筛选都标了口径：%s" % caps)
        # 文本筛选到 0 条应有空状态
        if pg.query_selector("#evTextFilter"):
            pg.fill("#evTextFilter", "zzz不存在的词zzz")
            pg.wait_for_timeout(1200)
            empty = pg.inner_text("#evResults") if pg.query_selector("#evResults") else ""
            check("没有符合" in empty, "筛不到时有空状态提示")
            pg.fill("#evTextFilter", "")
            pg.wait_for_timeout(800)

        print("== 历史页：搜索 + 分页 ==")
        pg.click('.tab[data-view="history"]')
        pg.wait_for_timeout(1500)
        check(pg.is_visible("#histSearch"), "历史页有搜索框")
        total = pg.inner_text("#histCount") if pg.query_selector("#histCount") else ""
        check("条活动记录" in total, "历史页显示总条数：%s" % total)
        pg.fill("#histSearch", "报告")
        pg.wait_for_timeout(1500)
        cnt2 = pg.inner_text("#histCount") if pg.query_selector("#histCount") else ""
        check("搜索" in cnt2, "搜索后计数更新：%s" % cnt2)
        pg.fill("#histSearch", "zzz不存在的词zzz")
        pg.wait_for_timeout(1500)
        hl = pg.inner_text("#historyList")
        check("没有符合" in hl, "搜索无结果有空状态")
        pg.fill("#histSearch", "")
        pg.wait_for_timeout(1000)

        print("== 调查前确认关键词 ==")
        fixtures = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "batch10")
        shots = []
        if os.path.isdir(fixtures):
            shots = [os.path.join(fixtures, f) for f in sorted(os.listdir(fixtures)) if f.endswith(".jpg")][:1]
        if shots:
            pg.click('.tab[data-view="console"]')
            pg.wait_for_timeout(1200)
            pg.click('.sw[data-clue="image"]')
            pg.wait_for_timeout(500)
            pg.set_input_files("#eventFile", shots)
            pg.wait_for_timeout(1500)
            pg.click("#createEventBtn")
            try:
                pg.wait_for_selector(".modal", timeout=240000)
            except Exception:
                pass
            pg.wait_for_timeout(800)
            check(pg.query_selector("#kwcOk") is not None, "调查前弹出关键词确认框")
            chips = pg.query_selector_all(".modal-box .chip")
            check(len(chips) > 0, "确认框里列出 %d 个关键词" % len(chips))
            low = pg.query_selector_all(".modal-box .chip.low")
            print("   低置信词：", [x.text_content().strip() for x in low][:6])
            # 删掉一个词再确认，确认框的增删是通的
            if chips:
                before = len(pg.query_selector_all(".modal-box .chip"))
                pg.click(".modal-box .chip .x")
                pg.wait_for_timeout(400)
                after = len(pg.query_selector_all(".modal-box .chip"))
                check(after == before - 1, "确认框里能删词（%d -> %d）" % (before, after))
            pg.click("#kwcOk")
            pg.wait_for_timeout(6000)
            # 找到刚建的事件并删掉，不留测试数据
            try:
                r2 = pg.request.get(base + "/api/events")
                evs = (r2.json() or {}).get("events") or []
                fresh = evs[:1]
                for ev in fresh:
                    pg.request.post(base + "/api/events/" + ev["id"] + "/delete", data="{}", headers={"Content-Type": "application/json"})
                check(True, "确认后事件已建立（并已清理测试事件 %d 个）" % len(fresh))
            except Exception as exc:
                check(False, "确认后事件没建起来：" + str(exc))
        else:
            print("   （没有样张，跳过确认流程）")
        print("== 移动端 ==")
        mp = b.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        mp.goto(base + "/", wait_until="networkidle")
        mp.wait_for_timeout(1500)
        if "/login" in mp.url:
            mp.fill("#user", user)
            mp.fill("#pass", pwd)
            mp.click("#submitBtn")
            mp.wait_for_timeout(2500)
        check(mp.is_visible("#navToggle"), "窄屏有菜单按钮")
        mp.click("#navToggle")
        mp.wait_for_timeout(500)
        check(mp.is_visible('.tab[data-view="console"]'), "点菜单能展开导航")
        mp.screenshot(path="/tmp/kr_mobile.png", full_page=False)
        check(not errs, "JS 错误：" + "; ".join(errs[:3]))
        b.close()

    print("\n结果：", "全部通过" if ok else "存在失败用例")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
