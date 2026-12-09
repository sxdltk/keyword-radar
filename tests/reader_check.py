#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""读页面健壮性验收：乱码 / 反爬 / 报错 / 正常，四种情况都要有可读反馈。

用法：
    python3 tests/reader_check.py [base_url]
    base_url 默认 http://127.0.0.1:8848
"""
from __future__ import annotations

import json
import sys
import urllib.parse
import urllib.request

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8848").rstrip("/")

CASES = [
    # (名称, URL, 期望: 期望状态)
    ("GBK 站点(宽带技术网)", "http://www.chinadsl.net/forum.php", "ok"),
    ("UTF-8 站点(恩山首页)", "https://www.right.com.cn/", "any"),
    ("反爬站点(吾爱破解版块)", "https://www.52pojie.cn/", "any"),
    ("不存在的域名", "https://this-domain-does-not-exist-kr.invalid/x", "error"),
]


def get(path: str) -> dict:
    req = urllib.request.Request(BASE + path, headers={"User-Agent": "keyword-radar-test"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def main() -> int:
    print("== 读页面验收 ·", BASE, "==")
    failed = 0
    for name, url, expect in CASES:
        try:
            d = get("/api/summary?url=" + urllib.parse.quote(url, safe=""))
        except Exception as exc:
            print("[FAIL] %-24s 请求异常 %s" % (name, exc))
            failed += 1
            continue
        title = (d.get("title") or "").strip()
        tlen = int(d.get("text_len") or len(d.get("preview") or ""))
        blocked = (d.get("blocked") or "").strip()
        err = (d.get("error") or "").strip()
        garbage = ("�" in title) or ("�" in (d.get("preview") or ""))
        print("[%-4s] %-24s 标题=%r 字数=%d 拦截=%r 错误=%r"
              % ("OK" if not (garbage and expect != "ok") else "FAIL",
                 name, title[:40], tlen, blocked[:40], err[:40]))
        if garbage:
            print("        → 出现乱码字符，编码判断失败")
            failed += 1
        if expect == "ok":
            if not title or tlen <= 0:
                print("        → 期望抓到正文，实际为空")
                failed += 1
            elif blocked or err:
                print("        → 期望正常，实际被拦截：%s" % (blocked or err))
                failed += 1
        if expect == "error" and not (blocked or err):
            print("        → 期望有可读错误提示，实际为空")
            failed += 1

    # 读过的页面必须进历史
    try:
        h = get("/api/history")
        entries = h.get("entries") or []
        reads = [e for e in entries if e.get("kind") in ("read", "read_fail")]
        print("[%-4s] 历史留档：读页面记录 %d 条" % ("OK" if reads else "FAIL", len(reads)))
        if not reads:
            failed += 1
    except Exception as exc:
        print("[FAIL] 历史接口异常", exc)
        failed += 1

    print("== 结果：%s ==" % ("全部通过" if not failed else "失败 %d 项" % failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
