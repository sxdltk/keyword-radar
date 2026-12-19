"""用户指定关键词：单图 / 整组都能指定，指定词主导关键词与调查方向。"""

import os
import sys

os.environ.setdefault("KR_DATA_DIR", "/tmp/kr_tags_test")
os.environ.setdefault("KR_OCR_CLI", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import events, store

store.init_db()

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "batch10")
files = sorted(f for f in os.listdir(FIX) if f.endswith(".jpg"))[:3]
images = []
for f in files:
    with open(os.path.join(FIX, f), "rb") as fh:
        images.append({"data": fh.read(), "name": f})

# 测试里不真的联网调查
events.start_investigation = lambda *a, **k: None

ok = True


def check(cond, msg):
    global ok
    print(("  OK   " if cond else "  FAIL ") + msg)
    ok = ok and bool(cond)


print("== 单图指定 + 整组指定 ==")
res = events.create_batch(
    images=images,
    texts=[],
    tags={"0": ["电影"]},
    group_tags=["电影"],
    title="",
)
evs = res["events"]
print("   事件数:", len(evs))
for ev in evs:
    kws = ev.get("keywords") or []
    print("   %s | %s | %s" % (ev.get("id"), ev.get("title"), [k.get("word") for k in kws[:5]]))
    check("电影" in [k.get("word") for k in kws], "关键词里带用户指定的「电影」")
    if ev.get("keywords"):
        top = ev["keywords"][0]
        check(top.get("word") == "电影", "「电影」排在第一位（score %s）" % top.get("score"))
    check("media" in (ev.get("intents") or []), "意图含 media（走影视资源那条线）")
    check("电影" in (ev.get("title") or ""), "标题以用户指定的词打头：%s" % ev.get("title"))

print("== 自定义标题 ==")
res2 = events.create_batch(images=images[:1], texts=[], tags={"0": ["电影"]}, group_tags=[], title="我的电影合集")
ev2 = res2["events"][0]
print("   标题:", ev2.get("title"))
check(ev2.get("title") == "我的电影合集", "用了自己写的标题")

print("")
print("结果：", "全部通过" if ok else "有失败用例")
raise SystemExit(0 if ok else 1)
