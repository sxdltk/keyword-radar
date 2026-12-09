import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app import cluster  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixtures", "batch10", "ocr10.json")


def main():
    data = json.load(open(FIX, encoding="utf-8"))
    items = [{"index": i, "text": d.get("text", ""), "keywords": d.get("keywords", [])}
             for i, d in enumerate(data)]

    res = cluster.group(items)
    print("分组数:", len(res["groups"]))
    for g in res["groups"]:
        print("--- 组%d 成员=%s 标题=%s" % (g["index"], g["members"], g["title"]))
        print("    关键词:", [k.get("word") for k in g["keywords"]])
    print("关联:")
    for r in res.get("relations", []):
        print("   ", r)

    if "--pairs" in sys.argv:
        prepared = [{"tokens": cluster.token_set(it["keywords"])} for it in items]
        wmap, df, chrome = cluster._weights(prepared)
        print(chr(10) + "chrome(界面通用词): " + str(sorted(chrome)))
        print(chr(10) + "逐对:")
        for i in range(len(prepared)):
            for j in range(i + 1, len(prepared)):
                m = cluster.pair_metrics(prepared[i]["tokens"], prepared[j]["tokens"], wmap, df, chrome)
                if m["pairs"]:
                    print("  %d-%d pairs=%s merge=%s rel=%s" % (
                        i, j, m["pairs"], m["merge_evidence"], m["rel_tokens"]))


if __name__ == "__main__":
    main()

