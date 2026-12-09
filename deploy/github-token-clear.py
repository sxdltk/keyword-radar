#!/usr/bin/env python3
"""清掉平台设置里保存的 GitHub Token（用完即焚）。

用法: python3 deploy/github-token-clear.py [数据库路径]
"""
import json
import os
import sqlite3
import sys

DEFAULT = os.path.join(os.environ.get("KR_DATA_DIR", ""), "keyword_radar.sqlite3")


def main():
    db = sys.argv[1] if len(sys.argv) > 1 else DEFAULT
    if not db or not os.path.exists(db):
        print("找不到数据库", db)
        return 1
    c = sqlite3.connect(db)
    c.execute("UPDATE settings SET value=? WHERE key='github_token'", (json.dumps(""),))
    c.commit()
    print("已清空平台设置里的 GitHub Token")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
