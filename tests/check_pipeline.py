"""相关性管线的本地自检：关键词定性 -> 检索计划 -> 打分（不联网）。

跑：python3 tests/check_pipeline.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import classify as classify_mod
from app import collect as collect_mod
from app import content as content_mod
from app import keywords as kw_mod

CLUES = [
    "流浪地球2 在线观看",
    "Python requests 库怎么安装和使用",
    "SyncPilot 局域网传输",
    "汇丰银行 信用卡 额度",
    "剪映 特效 教程",
]


def analyze(clue):
    """跟事件层一致：先认主体，再抽关键词，再标意图信号。"""
    ts = content_mod.detect_text_subject(clue)
    content = content_mod.detect_content(clue)
    subjects = content_mod.subject_keywords(ts.get("subjects") or [], limit=4)
    flat = kw_mod.extract_keywords(clue, topn=12, subjects=ts.get("subjects") or None)
    seen = {k["word"].lower() for k in subjects}
    merged = list(subjects)
    for k in flat:
        if k["word"].lower() in seen:
            continue
        seen.add(k.lower()) if False else seen.add(k["word"].lower())
        merged.append(k)
    from app.events import _mark_intent_words
    merged = _mark_intent_words(merged[:12])
    intents = kw_mod.detect_intents(clue)
    if content.get("intent") and content["intent"] not in intents:
        intents.append(content["intent"])
    return ts, merged, intents


def score(title, url, source, kws, intents=(), heat=1.0, htype="web"):
    hit = {"title": title, "snippet": "", "heat": heat, "type": htype,
           "source": source, "url": url, "meta": {}}
    classify_mod.score_hit(hit, kws, list(intents), 1.0)
    return hit


def main():
    ok = True

    def check(cond, msg):
        nonlocal ok
        print(("  OK   " if cond else "  FAIL ") + msg)
        if not cond:
            ok = False

    for clue in CLUES:
        ts, kws, intents = analyze(clue)
        sources = collect_mod.allowed_sources(list(collect_mod.PROVIDERS.keys()), intents)
        plan = collect_mod.build_plan(kws, [], {}, sources, intents)
        print("=" * 72)
        print("线索:", clue)
        print("  主体:", [(s["word"], s["role"]) for s in ts["subjects"]], "| 语境:", ts["context"])
        print("  意图:", intents)
        print("  关键词:", [(k["word"], k.get("role") or "-", round(k["score"], 2)) for k in kws])
        print("  渠道:", sources)
        print("  检索式:", [(p["provider"], p["query"]) for p in plan][:6])

    print("=" * 72)
    print("== 银行 / 生活类渠道屏蔽 ==")
    bank = collect_mod.allowed_sources(list(collect_mod.PROVIDERS.keys()), ["bank"])
    check("github" not in bank, "银行意图不含 github")
    check("huggingface" not in bank, "银行意图不含 huggingface")
    check("npm" not in bank and "pypi" not in bank and "dockerhub" not in bank, "银行意图不含包仓库")
    life = collect_mod.allowed_sources(list(collect_mod.PROVIDERS.keys()), ["life"])
    check("github" not in life, "生活意图不含 github")
    tech = collect_mod.allowed_sources(list(collect_mod.PROVIDERS.keys()), ["tutorial"])
    check("media" not in tech and "znds" not in tech, "技术意图不含 media / znds")
    media = collect_mod.allowed_sources(list(collect_mod.PROVIDERS.keys()), ["media"])
    check("npm" not in media and "github" not in media, "影视意图不含 npm / github")

    print("== 英文主体词整词匹配 ==")
    kws = [{"word": "BOCHK", "score": 1.0, "role": "subject"}]
    check(not score("bochkov/bochk-monitor", "https://github.com/bochkov/bochk-monitor",
                    "github", kws).get("subject_matched"), "BOCHK 不命中 bochk-monitor")
    check(not score("bochka demo", "https://x.com/bochka", "bing", kws).get("subject_matched"),
          "BOCHK 不命中 bochka")
    check(bool(score("BOCHK 中银香港", "https://x.com/bochk", "bing", kws).get("subject_matched")),
          "BOCHK 命中独立的 BOCHK")

    print("== 官方仓库加权 / 镜像降权 ==")
    kws = [{"word": "requests", "score": 1.0, "role": "subject"}]
    repo = score("psf/requests", "https://github.com/psf/requests", "github", kws, ("tutorial",))
    mirror = score("requests wheel", "https://huggingface.co/datasets/requests", "huggingface", kws, ("tutorial",))
    npm = score("requests", "https://www.npmjs.com/package/requests", "npm", kws, ("tutorial",))
    check(repo["score"] > mirror["score"], "官方仓库(%.2f) 高于镜像(%.2f)" % (repo["score"], mirror["score"]))
    check(repo["score"] > npm["score"], "官方仓库(%.2f) 高于 npm 包(%.2f)" % (repo["score"], npm["score"]))

    print("== 语境词做二次排序 ==")
    kws = [
        {"word": "SyncPilot", "score": 1.0, "role": "subject"},
        {"word": "文件", "score": 0.85, "role": "intent"},
        {"word": "传输", "score": 0.63, "role": "intent"},
    ]
    same_name = score("FMS SyncPilot 头追套装", "https://www.bilibili.com/video/BV1", "bilibili", kws)
    real = score("SyncPilot 手机电脑互传大文件",
                 "https://www.bilibili.com/video/BV2", "bilibili", kws)
    check(real["score"] > same_name["score"],
          "讲文件传输的(%.2f) 高于同名航模套装(%.2f)" % (real["score"], same_name["score"]))

    print("\n结果：", "全部通过" if ok else "有失败项")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
