"""Global configuration and paths."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT / "web"
DATA_DIR = Path(os.environ.get("KR_DATA_DIR", ROOT / "data")).resolve()
DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR = DATA_DIR / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "keyword_radar.sqlite3"

HOST = os.environ.get("KR_HOST", "127.0.0.1")
PORT = int(os.environ.get("KR_PORT", "8848"))
MAX_UPLOAD_BYTES = int(os.environ.get("KR_MAX_UPLOAD", str(48 * 1024 * 1024)))
REQUEST_TIMEOUT = float(os.environ.get("KR_TIMEOUT", "18"))

# 轻量模式：不装/不载入 jieba(约省 150MB 内存) 与 Pillow(省 15MB 磁盘), 用内置分词器与 html.parser
LITE = os.environ.get("KR_LITE", "").strip().lower() in ("1", "true", "yes", "on")
OCR_ENABLED = os.environ.get("KR_DISABLE_OCR", "").strip().lower() not in ("1", "true", "yes", "on")
# OCR 走 tesseract 子进程：轻量模式默认开启；完整模式可用 KR_OCR_CLI=1 打开
# （省 10 倍 CPU 时间与 Pillow 内存，代价是极小字/低清图精度略降）
OCR_CLI = os.environ.get("KR_OCR_CLI", "").strip().lower() in ("1", "true", "yes", "on")
# 访问口令：公网暴露（Cloudflare Tunnel / 反代）时建议开启，默认关闭
AUTH_USER = os.environ.get("KR_AUTH_USER", "").strip()
AUTH_PASS = os.environ.get("KR_AUTH_PASS", "")
AUTH_TOKEN = os.environ.get("KR_AUTH_TOKEN", "").strip()
AUTH_ENABLED = bool((AUTH_USER and AUTH_PASS) or AUTH_TOKEN)
# tesseract 可执行文件：轻量模式直接调子进程，不依赖 pytesseract/Pillow
TESSERACT_BIN = os.environ.get("KR_TESSERACT", "").strip() or (shutil.which("tesseract") or "tesseract")
HTML_PARSER = "html.parser" if LITE else "lxml"
MAX_WORKERS = int(os.environ.get("KR_MAX_WORKERS", "4" if LITE else "12"))

DEFAULT_SETTINGS = {
    "llm": {
        "enabled": bool(os.environ.get("KR_LLM_API_KEY")),
        "base_url": os.environ.get("KR_LLM_BASE_URL", "https://api.minimaxi.com/v1"),
        "api_key": os.environ.get("KR_LLM_API_KEY", ""),
        "chat_model": os.environ.get("KR_LLM_CHAT_MODEL", "MiniMax-M3.1"),
        "vision_model": os.environ.get("KR_LLM_VISION_MODEL", "MiniMax-VL-01"),
    },
    "github_token": os.environ.get("KR_GITHUB_TOKEN", ""),
    "ocr_lang": os.environ.get("KR_OCR_LANG", "chi_sim+eng"),
    "result_limit": int(os.environ.get("KR_RESULT_LIMIT", "120")),
    "per_source_limit": int(os.environ.get("KR_PER_SOURCE_LIMIT", "8")),
    "max_keywords": 12,
}


def get_settings() -> dict:
    from app.store import get_setting

    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in DEFAULT_SETTINGS.items()}
    for key in list(out.keys()):
        val = get_setting(key)
        if val is None:
            continue
        if isinstance(out.get(key), dict):
            merged = dict(out[key])
            merged.update(val)
            out[key] = merged
        else:
            out[key] = val
    return out


def save_settings(patch: dict) -> dict:
    from app.store import set_setting

    for key, val in (patch or {}).items():
        set_setting(key, val)
    return get_settings()