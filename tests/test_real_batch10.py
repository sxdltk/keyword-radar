"""真实场景回归：一次上传 10 张不同主题的小红书截图，必须拆成多个事件。

背景：用户一次性上传 10 张截图（旧版被揉成 1 个事件，关键词全是 Sul / 开源 / 办理 / NE / QD）。
数据：tests/fixtures/batch10/ocr10.json —— 这批图的真实 OCR 文本与关键词。
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import cluster  # noqa: E402
from app.keywords import is_latin_noise  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "batch10" / "ocr10.json"

NOISE = ["Sul", "NE", "QD", "GS", "SII", "BV", "TRF", "BRS", "PR", "ES", "YN", "ie"]


def main():
    if not FIX.exists():
        print("跳过：这批真实截图只在本地保留，不入库")
        return 0
    data = json.load(open(FIX, encoding="utf-8"))
    items = [{"index": i, "text": d.get("text", ""), "keywords": d.get("keywords", [])}
             for i, d in enumerate(data)]
    res = cluster.group(items)
    groups = res["groups"]
    ok = True
    print("分组数：", len(groups))
    for g in groups:
        print("   组%d 成员%s · %s" % (g["index"], g["members"], g["title"]))

    if len(groups) < 9:
        print("   !! 10 张不同主题的截图至少该拆成 9 组，实际 %d 组" % len(groups))
        ok = False
    for g in groups:
        if len(g["members"]) > 2:
            print("   !! 组%d 塞了 %d 张不该合在一起的图" % (g["index"], len(g["members"])))
            ok = False
        for w in NOISE:
            if w in g["title"]:
                print("   !! 标题里出现 OCR 碎片：%s（%s）" % (w, g["title"]))
                ok = False
    # 两个银行相关的事件应该互相关联，而不是被揉成一个
    rels = res.get("relations") or []
    tokens = set()
    for r in rels:
        tokens |= set(r.get("tokens") or [])
    if not ({"银行", "材料"} & tokens):
        print("   !! 缺少银行/材料之间的关联")
        ok = False
    print("关联：", [(r["a"], r["b"], r["tokens"]) for r in rels])

    print("\n结果：", "全部通过" if ok else "存在失败用例")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())


def noise_check():
    """OCR 拉丁碎片识别：真实词留下，碎片丢掉。"""
    keep = ["Cloudflare", "Translator", "Webmin", "PHP", "PPT", "HSBC", "BOCHK",
            "musicdl", "SyncPilot", "CrossDesk", "E-Mail", "README"]
    drop = ["Sul", "Sul GOs", "wove Ovorviow", "My.aree", "ill ull", "ull COO",
            "NE", "GS", "SII", "BV", "QD", "ES", "YN", "Ml", "ee", "O1"]
    bad = [t for t in keep if is_latin_noise(t)]
    leak = [t for t in drop if not is_latin_noise(t)]
    if bad:
        print("   !! 被误杀：", bad)
    if leak:
        print("   !! 漏网：", leak)
    return not bad and not leak
