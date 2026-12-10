"""链接推送范围：只推最好的一条，别把一百多条原始命中全推过去。"""

import os
import sys

os.environ.setdefault("KR_DATA_DIR", "/tmp/kr_push_test")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import notify

ok = True


def check(cond, msg):
    global ok
    print(("  OK   " if cond else "  FAIL ") + msg)
    ok = ok and bool(cond)


HITS = [
    {"title": "网页结果", "url": "https://example.com/a", "type": "web", "score": 3},
    {"title": "素材站", "url": "https://www.rrdynb.com/movie/1.html", "type": "resource", "score": 9},
    {"title": "磁力", "url": "magnet:?xt=urn:btih:abc", "type": "resource", "score": 8},
    {"title": "重复", "url": "https://example.com/a", "type": "web", "score": 1},
]

print("== best（默认）==")
got = notify.pick_links(HITS, mode="best", limit=5)
print("   选中:", [h["url"] for h in got])
check(len(got) == 1, "只推 1 条")
check(got[0]["url"] == "https://www.rrdynb.com/movie/1.html", "推的是资源链接")

print("== resource ==")
got = notify.pick_links(HITS, mode="resource", limit=5)
check(len(got) == 2, "只推资源链接（%s 条）" % len(got))

print("== all ==")
got = notify.pick_links(HITS, mode="all", limit=10)
check(len(got) == 3, "全部推且去重（%s 条）" % len(got))

print("== 没有资源时退回最好的一条 ==")
web_only = [{"title": "a", "url": "https://example.com/a", "type": "web", "score": 9},
             {"title": "b", "url": "https://example.com/b", "type": "web", "score": 3}]
got = notify.pick_links(web_only, mode="best", limit=5)
check(len(got) == 1 and got[0]["url"] == "https://example.com/a", "推评分最高的那条")

print("== 搜索页 / 首页往后排 ==")
searchish = [
    {"title": "搜索页", "url": "https://tv.360kan.com/s?q=嫌疑人", "type": "resource", "score": 9},
    {"title": "内容页", "url": "https://v.qq.com/x/cover/mzc00100uxyp7dy.html", "type": "resource", "score": 6},
]
got = notify.pick_links(searchish, mode="best", limit=5)
check(got[0]["url"] == "https://v.qq.com/x/cover/mzc00100uxyp7dy.html", "选了内容页而不是搜索页")

print("== 上限生效 ==")
got = notify.pick_links(HITS, mode="all", limit=2)
check(len(got) == 2, "上限 2 就只推 2 条")

print("")
print("结果：", "全部通过" if ok else "有失败用例")
raise SystemExit(0 if ok else 1)
