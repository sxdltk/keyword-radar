"""关键词预处理面板验收：历史关键词推荐 → 点选 → 自己输入 → 提交后主导关键词。"""
import argparse
import http.cookiejar
import json
import os
import urllib.request

from playwright.sync_api import sync_playwright

DEFAULT_URL = "https://8848-agq5qvrbk3hnjdvvdgkiproj3u.instabox.tech"
FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "batch10")

# 平台有登录页：脚本用同一个 Cookie 会话访问 API
COOKIES = http.cookiejar.CookieJar()
OPENER = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(COOKIES))


def api(base, path, data=None):
    req = urllib.request.Request(base + path, data=data, method="POST" if data is not None else "GET")
    req.add_header("Content-Type", "application/json")
    if data is not None:
        req.add_header("X-KR-Client", "1")
    with OPENER.open(req, timeout=60) as r:
        return json.loads(r.read().decode())


def login(base):
    body = json.dumps({"user": os.environ.get("KR_TEST_USER", ""),
                      "pass": os.environ.get("KR_TEST_PASS", "")}).encode()
    api(base, "/api/login", body)



def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=DEFAULT_URL)
    args = ap.parse_args()
    base = args.url.rstrip("/")
    ok = True
    created = []
    try:
        login(base)
    except Exception as exc:
        print("登录失败：", exc)

    def check(cond, msg):
        nonlocal ok
        print(("  OK   " if cond else "  FAIL ") + msg)
        if not cond:
            ok = False

    files = sorted(f for f in os.listdir(FIX) if f.endswith(".jpg"))[:2]
    paths = [os.path.join(FIX, f) for f in files]

    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 1500, "height": 1100})
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(base + "/", wait_until="networkidle")
        pg.wait_for_timeout(1500)
        # 平台有登录页，先登录
        if "/login" in pg.url:
            pg.fill("#user", os.environ.get("KR_TEST_USER", ""))
            pg.fill("#pass", os.environ.get("KR_TEST_PASS", ""))
            pg.click("#submitBtn")
            pg.wait_for_timeout(2500)
        pg.click('.sw[data-clue="image"]')
        pg.wait_for_timeout(400)
        pg.set_input_files("#eventFile", paths)
        pg.wait_for_timeout(1500)

        print("== 预处理面板 ==")
        check(pg.is_visible("#eventPrep"), "选完图出现预处理面板")
        check(pg.query_selector("#evAnalyzeBtn") is None, "没有预识别按钮（上传不再做 OCR）")
        check(pg.query_selector("#evGroupTags") is not None, "有「整组关键词」输入")
        check(pg.query_selector("#evSelTags") is not None, "有「加到勾选的图」输入")
        check(pg.query_selector("#evBatchTitle") is not None, "有「本次标题」输入")
        items = pg.query_selector_all("#eventPrep .prep-list .prep-item")
        check(len(items) == 2, "面板里列出 %d 张图" % len(items))

        print("== 历史关键词推荐 ==")
        suggs = pg.eval_on_selector_all("#eventPrep .chip.sugg", "els => els.map(e => e.dataset.sugg)")
        print("   推荐词:", suggs[:8])
        check(len(suggs) > 0, "按历史关键词给出推荐（%d 个）" % len(suggs))

        print("== 点推荐词 =采纳")
        if suggs:
            word = suggs[0]
            pg.click("#eventPrep .chip.sugg")
            pg.wait_for_timeout(600)
            own = pg.eval_on_selector_all("#eventPrep .prep-list .prep-item .chip.user", "els => els.map(e => e.dataset.w)")
            check(word in own, "点推荐词后进入「指定」：%s" % own)

        print("== 单图自己输入 ==")
        pg.fill("#eventPrep .prep-item:nth-child(1) .prep-input", "猫鼠游戏")
        pg.press("#eventPrep .prep-item:nth-child(1) .prep-input", "Enter")
        pg.wait_for_timeout(500)
        own1 = pg.eval_on_selector_all("#eventPrep .prep-list .prep-item:nth-child(1) .chip.user", "els => els.map(e => e.dataset.w)")
        check("猫鼠游戏" in own1, "单个图输入的词生效：%s" % own1)

        print("== 加到勾选的图 ==")
        pg.fill("#evSelTags", "电影")
        pg.click("#evApplySelBtn")
        pg.wait_for_timeout(600)
        own_all = pg.eval_on_selector_all("#eventPrep .prep-list .prep-item .chip.user", "els => els.map(e => e.dataset.w)")
        print("   指定词:", own_all)
        check(sum(1 for o in own_all if o == "电影") >= 2, "「电影」加到了勾选的图")

        print("== 整组关键词 ==")
        pg.fill("#evGroupTags", "影视")
        pg.press("#evGroupTags", "Enter")
        pg.wait_for_timeout(500)
        gchips = pg.eval_on_selector_all("#eventPrep .prep-group .chip.user", "els => els.map(e => e.textContent.trim())")
        check(any("影视" in g for g in gchips), "整组关键词已加上")

        print("== 标题 ==")
        pg.fill("#evBatchTitle", "我的影视组")
        pg.wait_for_timeout(300)

        print("== 提交 ==")
        before_ids = {e.get("id") for e in (api(base, "/api/events").get("events") or [])}
        pg.click("#createEventBtn")
        # 新流程：调查前会弹「确认关键词」，确认后才开始调查
        try:
            pg.wait_for_selector("#kwcOk", timeout=240000)
            pg.wait_for_timeout(500)
            check(pg.is_visible("#kwcOk"), "调查前弹出关键词确认框")
            pg.click("#kwcOk")
        except Exception:
            print("   （没有弹出确认框，继续）")
        fresh = []
        for _ in range(40):
            pg.wait_for_timeout(5000)
            after = api(base, "/api/events").get("events") or []
            fresh = [e for e in after if e.get("id") not in before_ids]
            if fresh:
                break
        check(len(fresh) > 0, "事件已创建（新增 %d 个）" % len(fresh))
        user_words = {"工作", "电影", "影视", "猫鼠游戏"}
        for mine in fresh:
            created.append(mine.get("id"))
            kws = [k.get("word") for k in (mine.get("keywords") or [])]
            print("   新事件:", mine.get("title"), "|", kws[:6])
            check("影视" in kws or "电影" in kws, "用户指定的词进了关键词")
            check(bool(kws) and kws[0] in user_words, "指定词排在最前（%s）" % (kws[0] if kws else "空"))
            roles = [k.get("role") for k in (mine.get("keywords") or [])[:2]]
            check(all(r == "user" for r in roles), "前排关键词标记为 user 指定词")
        check(not errs, "JS 错误：" + "; ".join(errs[:3]))
        b.close()

    for eid in created:
        try:
            api(base, "/api/events/" + eid + "/delete", b"{}")
            print("   已清理测试事件", eid)
        except Exception as exc:
            print("   清理失败", eid, exc)

    print("\n结果：", "全部通过" if ok else "存在失败用例")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
