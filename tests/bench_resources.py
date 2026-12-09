#!/usr/bin/env python3
"""资源占用基准：测量一个实例在「截图识别 → 中文分析 → 建事件自动调查」全链路下的
内存峰值 / CPU 耗时 / 线程峰值。

用法:
    python tests/bench_resources.py --port 8848 --pid 12345 --image tests/fixtures/error_shot.png

依赖：仅标准库（轻量模式 venv 也能跑）。
"""
from __future__ import annotations

import argparse
import json
import os
import time
import urllib.request

ZH_TEXT = (
    "需要一份在 Ubuntu 22.04 上用 Docker Compose 部署 FastAPI + PostgreSQL 15 的完整教程，"
    "包含 Nginx 反向代理配置和数据库连接失败的排查方法"
)


def http_json(url: str, payload=None, raw: bytes | None = None, ctype: str = "application/json"):
    data = raw if raw is not None else (json.dumps(payload).encode() if payload is not None else None)
    req = urllib.request.Request(url, data=data, headers={"Content-Type": ctype})
    with urllib.request.urlopen(req, timeout=300) as resp:
        return json.loads(resp.read().decode("utf-8", "ignore"))


def proc_stat(pid: int) -> dict:
    out = {"rss_kb": 0, "hwm_kb": 0, "threads": 0, "cpu_s": 0.0}
    try:
        with open(f"/proc/{pid}/status", "r", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("VmRSS:"):
                    out["rss_kb"] = int(line.split()[1])
                elif line.startswith("VmHWM:"):
                    out["hwm_kb"] = int(line.split()[1])
                elif line.startswith("Threads:"):
                    out["threads"] = int(line.split()[1])
        with open(f"/proc/{pid}/stat", "r", encoding="utf-8") as fh:
            parts = fh.read().split()
            ticks = os.sysconf("SC_CLK_TCK")
            out["cpu_s"] = (int(parts[13]) + int(parts[14])) / ticks
    except Exception as exc:  # pragma: no cover
        out["error"] = str(exc)
    return out


def wait_event(base: str, eid: str, timeout: float = 300.0, pid: int = 0) -> tuple[dict, dict]:
    """轮询事件直到调查结束；同时采样 /proc 记录调查期间的线程数与内存峰值。"""
    deadline = time.time() + timeout
    ev: dict = {}
    peak = {"threads": 0, "rss_kb": 0}
    while time.time() < deadline:
        ev = http_json(f"{base}/api/events/{eid}")
        if pid:
            st = proc_stat(pid)
            peak["threads"] = max(peak["threads"], st.get("threads", 0))
            peak["rss_kb"] = max(peak["rss_kb"], st.get("rss_kb", 0))
        if ev.get("status") not in ("investigating", "pending", "queued"):
            break
        time.sleep(0.5)
    return ev, peak


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8848)
    ap.add_argument("--pid", type=int, default=0)
    ap.add_argument("--image", default="tests/fixtures/error_shot.png")
    ap.add_argument("--label", default="")
    args = ap.parse_args()

    base = f"http://127.0.0.1:{args.port}"
    label = args.label or f"port {args.port}"
    report: dict = {"label": label, "port": args.port}

    report["idle"] = proc_stat(args.pid)

    # 1) 截图 OCR
    t0 = time.time()
    img = open(args.image, "rb").read()
    boundary = "----krb" + "0" * 8
    body = (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"image\"; filename=\"shot.png\"\r\n"
        f"Content-Type: image/png\r\n\r\n"
    ).encode() + img + f"\r\n--{boundary}--\r\n".encode()
    ana = http_json(f"{base}/api/analyze/image", raw=body, ctype=f"multipart/form-data; boundary={boundary}")
    report["ocr"] = {
        "seconds": round(time.time() - t0, 2),
        "ok": ana.get("ok"),
        "confidence": ana.get("confidence"),
        "text_len": len(ana.get("ocr_text") or ""),
        "keywords": [k.get("word") for k in (ana.get("keywords") or [])][:8],
        "warnings": ana.get("warnings") or [],
    }
    report["after_ocr"] = proc_stat(args.pid)

    # 2) 中文文本分析
    t0 = time.time()
    txt = http_json(f"{base}/api/analyze/text", payload={"text": ZH_TEXT})
    report["text_analyze"] = {
        "seconds": round(time.time() - t0, 2),
        "keywords": [k.get("word") for k in (txt.get("keywords") or [])][:12],
    }
    report["after_text"] = proc_stat(args.pid)

    # 3) 建事件 → 自动调查 → 报告
    t0 = time.time()
    ev = http_json(f"{base}/api/events", payload={"clue_type": "text", "clue": ZH_TEXT, "title": "资源基准事件"})
    eid = str(ev.get("id"))
    final, peak = wait_event(base, eid, pid=args.pid)
    rep = final.get("report") or {}
    hits = final.get("hits") or rep.get("hits") or []
    report["event"] = {
        "id": eid,
        "seconds": round(time.time() - t0, 2),
        "status": final.get("status"),
        "hits": len(hits),
        "sources": sorted({h.get("source") for h in hits if h.get("source")}),
    }
    report["after_event"] = proc_stat(args.pid)
    report["peak"] = {
        "hwm_mb": round(report["after_event"]["hwm_kb"] / 1024, 1),
        "rss_mb": round(report["after_event"]["rss_kb"] / 1024, 1),
        "max_threads_during_event": peak["threads"],
        "max_rss_during_event_mb": round(peak["rss_kb"] / 1024, 1),
        "cpu_s": round(report["after_event"]["cpu_s"], 2),
        "cpu_delta_s": round(report["after_event"]["cpu_s"] - report["idle"]["cpu_s"], 2),
    }

    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()