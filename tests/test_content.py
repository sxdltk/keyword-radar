"""主要内容识别的回归测试（用例子数据，不包含真实截图内容）。"""

import os
import sys

os.environ.setdefault("KR_DATA_DIR", "/tmp/kr_content_test")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import collect, content, keywords

# 片精的短视频 App 截图（例子）
OCR = """
09:41 © 示例

@示例影视号

第3集 | 一口气看完漂亮韩影
《示例片》，顶级特工为了复仇

热点 直播 商城 推荐

合集 示例动画系列 |免费

"""

ok = True


def check(cond, msg):
    global ok
    print(("  OK   " if cond else "  FAIL ") + msg)
    ok = ok and bool(cond)


print("== 主要内容识别 ==")
res = content.detect_content(OCR)
words = [s["word"] for s in res["subjects"]]
roles = {s["role"]: s["word"] for s in res["subjects"]}
print("   主体:", words)
check(roles.get("channel") == "示例影视号", "识别出发布者「示例影视号」")
check(roles.get("work") == "示例片", "识别出作品「示例片」")
check(roles.get("series") == "示例动画", "识别出系列「示例动画」")
check(res["intent"] == "media", "判定内容类型 = media")
check(res["title"] == "示例影视号 · 示例片", "标题 = %s" % res["title"])
check(all(w not in words for w in ("热点", "直播", "商城", "推荐")), "界面词不算内容")

print("== OCR 碎片不算主体 ==")
junk = content.detect_content("10:14 ©@VUASe\n\n热点 直播 商城\n@Jll 堆")
jw = [s["word"] for s in junk["subjects"]]
print("   主体:", jw)
check(not jw, "拉丁碎片不会被当成账号")

print("== 常规关键词不受界面词干扰 ==")
kws = keywords.extract_keywords("热点 直播 商城 推荐 Docker 网络中心", noisy=True)
kw_words = [k["word"] for k in kws]
print("   关键词:", kw_words)
check(not any(w in kw_words for w in ("热点", "直播", "商城", "推荐")), "界面词被过滤")
check("Docker" in kw_words, "技术词仍然保留")

print("== 影视类调查走网页渠道 ==")
plan = collect.build_plan(content.subject_keywords(res["subjects"]), [], {}, list(collect.MEDIA_SOURCES), ["media"])
queries = [p["query"] for p in plan]
providers = sorted({p["provider"] for p in plan})
print("   检索式:", queries[:5])
print("   渠道:", providers)
check(all(q not in ("github", "npm", "pypi", "dockerhub") for q in providers), "不查软件源")
check(any("在线观看" in q for q in queries), "检索式里有「在线观看」")
check(any("下载" in q for q in queries), "检索式里有「下载」")

print("")
print("结果：", "全部通过" if ok else "有失败用例")
raise SystemExit(0 if ok else 1)
