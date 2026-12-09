#!/usr/bin/env python3
"""从平台自己的设置里读出 GitHub Token（存在 SQLite 的 settings 表）。

平台设置页 -> 检索与识别 -> GitHub Token 粘贴保存后，这里就能读到。
用法: python3 deploy/github-token-from-db.py [数据库路径]
"""
import json
import os
import sqlite3
import sys

DEFAULT = os.path.join(os.environ.get("KR_DATA_DIR", ""), "keyword_radar.sqlite3")


def main():
    db = sys.argv[1] if len(sys.argv) > 1 else DEFAULT
    if not db or not os.path.exists(db):
        return 1
    try:
        c = sqlite3.connect(db)
        row = c.execute("SELECT value FROM settings WHERE key='github_token'").fetchone()
    except Exception:
        return 1
    if not row or not row[0]:
        return 1
    try:
        val = json.loads(row[0])
    except Exception:
        val = row[0]
    if not isinstance(val, str) or not val.strip():
        return 1
    print(val.strip())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
