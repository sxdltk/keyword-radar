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
        seen.add(k["word"].lower())
        merged.append(k)
    from app.events import _mark_intent_words
    merged = _mark_intent_words(merged[:12])
    intents = kw_mod.detect_intents(clue)
    if content.get("intent") and content["intent"] not in intents:
        intents.append(content["intent"])
    return ts, merged, intents


def main():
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

    # 打分：主体词命中应该压过热度和泛词
    kws = [
        {"word": "流浪地球2", "score": 1.35, "role": "work"},
        {"word": "在线观看", "score": 0.2, "role": "intent"},
    ]
    cases = [
        ("流浪地球2 在线观看 完整版 - 哔哩哔哩", 4.0, "media"),
        ("地球科普：流浪动物的一百种叫法", 1.0, "web"),
        ("npm 包 earth-online 安装教程", 4.0, "package"),
    ]
    print("=" * 72)
    for title, heat, htype in cases:
        hit = {"title": title, "snippet": "", "heat": heat, "type": htype, "source": "bing", "url": "u"}
        classify_mod.score_hit(hit, kws, ["media"], 1.15)
        print("  %-42s score=%.3f subject=%s" % (title[:40], hit["score"], hit.get("subject_matched")))


if __name__ == "__main__":
    main()
