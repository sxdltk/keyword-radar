"""截图 OCR：多预处理 + 多 psm 择优。

两种引擎：
- 完整模式：Pillow 多预处理 + pytesseract 多 psm 择优。
- 轻量模式（KR_LITE=1）：不装 Pillow / pytesseract，直接调用 tesseract 子进程
  （tsv 输出拿到逐词置信度），常驻内存零增长，OCR 峰值只体现在子进程。
"""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import tempfile
import time

from app.config import LITE, OCR_CLI, OCR_ENABLED, TESSERACT_BIN

_PIL = None
_PYTESS = None


def _pil():
    global _PIL
    if _PIL is None:
        try:
            from PIL import Image, ImageOps, ImageFilter  # type: ignore

            _PIL = (Image, ImageOps, ImageFilter)
        except Exception:  # pragma: no cover
            _PIL = False
    return _PIL


def _pytesseract():
    global _PYTESS
    if _PYTESS is None:
        try:
            import pytesseract  # type: ignore

            _PYTESS = pytesseract
        except Exception:  # pragma: no cover
            _PYTESS = False
    return _PYTESS


def available() -> bool:
    if not OCR_ENABLED:
        return False
    if LITE or OCR_CLI:
        return bool(shutil.which(TESSERACT_BIN) or os.path.exists(TESSERACT_BIN))
    return bool(_pil() and _pytesseract())


MAX_EDGE = 2200
# OCR 时间预算：小机器上别让一张图把整批拖死
OCR_BUDGET = float(os.environ.get("KR_OCR_BUDGET", "150") or 150)
OCR_PASS_TIMEOUT = float(os.environ.get("KR_OCR_PASS_TIMEOUT", "45") or 45)


def _prepare(img):
    Image, ImageOps, ImageFilter = _pil()
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.split()[-1])
        img = bg
    else:
        img = img.convert("RGB")
    w, h = img.size
    longest = max(w, h)
    if longest > MAX_EDGE:
        scale = MAX_EDGE / longest
        img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)
    elif longest < 1400:
        scale = min(2.5, 1400 / longest)
        img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)
    return img


def _variants(img):
    Image, ImageOps, ImageFilter = _pil()
    out = [("color", img)]
    gray = ImageOps.grayscale(img)
    gray = ImageOps.autocontrast(gray, cutoff=1)
    out.append(("gray", gray))
    out.append(("sharp", gray.filter(ImageFilter.SHARPEN)))
    return out


def _quality(text: str) -> float:
    if not text:
        return 0.0
    chars = [c for c in text if not c.isspace()]
    if not chars:
        return 0.0
    alnum = sum(1 for c in chars if c.isalnum() or ("\u4e00" <= c <= "\u9fff"))
    ratio = alnum / len(chars)
    return (len(chars) ** 0.5) * (0.4 + 0.6 * ratio)


LOW_CONF = 75.0  # 低于这个置信度的词段，多半是识别错了


def _parse_tsv(raw: str) -> tuple[str, float, list]:
    """解析 tesseract tsv 输出：还原行文本 + 逐词平均置信度 + 低置信的词段。"""
    lines: list[str] = []
    confs: list[float] = []
    low: list[dict] = []
    cur_key = None
    buf: list[str] = []
    for line in raw.splitlines()[1:]:
        parts = line.split("\t", 11)
        if len(parts) < 12:
            continue
        try:
            conf = float(parts[10])
        except ValueError:
            continue
        word = parts[11].strip()
        if conf < 0 or not word:
            continue
        if conf < LOW_CONF and len(word) >= 2:
            low.append({"word": word, "conf": round(conf, 1)})
        key = (parts[1], parts[2], parts[3], parts[4])
        if cur_key is not None and key != cur_key:
            lines.append(" ".join(buf))
            buf = []
        cur_key = key
        buf.append(word)
        confs.append(conf)
    if buf:
        lines.append(" ".join(buf))
    text = "\n".join(lines).strip()
    return text, (sum(confs) / len(confs) if confs else 0.0), low


def _suffix(data: bytes) -> str:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if data[:2] == b"\xff\xd8":
        return ".jpg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data[:2] == b"BM":
        return ".bmp"
    return ".img"


def _ocr_cli(data: bytes, lang: str) -> dict:
    """tesseract 子进程 OCR：不依赖 Pillow / pytesseract，轻量模式与 KR_OCR_CLI=1 共用。"""
    bin_path = shutil.which(TESSERACT_BIN) or (TESSERACT_BIN if os.path.exists(TESSERACT_BIN) else "")
    if not bin_path:
        return {
            "ok": False,
            "error": "未找到 tesseract 可执行文件（apt install tesseract-ocr tesseract-ocr-chi-sim），"
                     "或用 KR_TESSERACT 指定绝对路径",
            "text": "",
            "confidence": 0,
        }
    fd, path = tempfile.mkstemp(prefix="kr_ocr_", suffix=_suffix(data))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        best_text, best_conf, best_psm = "", 0.0, 0
        best_low: list = []
        deadline = time.time() + OCR_BUDGET
        for psm in (6, 11):
            if time.time() > deadline:
                break
            try:
                proc = subprocess.run(
                    [bin_path, path, "stdout", "-l", lang, "--psm", str(psm), "tsv"],
                    capture_output=True,
                    timeout=OCR_PASS_TIMEOUT,
                )
            except Exception:
                continue
            text, conf, low = _parse_tsv(proc.stdout.decode("utf-8", "ignore"))
            score = conf if conf > 0 else min(99.0, _quality(text))
            if score > best_conf:
                best_text, best_conf, best_psm = text, score, psm
                best_low = low
            if best_conf >= 85:
                break
        return {
            "ok": bool(best_text),
            "text": best_text,
            "confidence": round(best_conf, 1),
            "low": best_low,
            "variant": "tesseract-cli",
            "psm": best_psm,
            "error": "" if best_text else "图片中未识别到文字，可改用云端视觉模型",
        }
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def ocr_image_cached(data: bytes, lang: str = "chi_sim+eng") -> dict:
    """带缓存的 OCR：同一张图只识别一次（推荐阶段 / 提交阶段共用结果）。"""
    import hashlib

    from app.store import get_ocr_cache, set_ocr_cache

    h = hashlib.sha256(data or b"").hexdigest()
    cached = get_ocr_cache(h)
    if cached:
        try:
            obj = json.loads(cached)
            if isinstance(obj, dict) and obj.get("text"):
                return {"ok": True, "text": obj.get("text") or "", "confidence": 0,
                        "low": obj.get("low") or [], "variant": "cache", "psm": 0, "error": ""}
        except Exception:
            pass
        # 老格式缓存（纯文本，没有低置信词）：重新识别一次，把新格式写回去
        cached = ""
    out = ocr_image(data, lang)
    if out.get("text"):
        set_ocr_cache(h, out["text"], out.get("low"))
    return out


def ocr_image(data: bytes, lang: str = "chi_sim+eng") -> dict:
    if not OCR_ENABLED:
        return {
            "ok": False,
            "error": "截图 OCR 已被禁用（KR_DISABLE_OCR=1）",
            "text": "",
            "confidence": 0,
        }
    if LITE or OCR_CLI:
        return _ocr_cli(data, lang)
    pil = _pil()
    pytesseract = _pytesseract()
    if not pil:
        return {"ok": False, "error": "缺少 Pillow，请先 pip install pillow", "text": "", "confidence": 0}
    if not pytesseract:
        return {"ok": False, "error": "缺少 pytesseract / tesseract，请安装后重试", "text": "", "confidence": 0}
    Image = pil[0]
    try:
        img = Image.open(io.BytesIO(data))
    except Exception as exc:
        return {"ok": False, "error": f"图片无法解析: {exc}", "text": "", "confidence": 0}

    img = _prepare(img)
    best = {"text": "", "score": 0.0, "variant": "", "psm": 0}
    deadline = time.time() + OCR_BUDGET
    for vname, variant in _variants(img):
        for psm in (6, 11):
            if time.time() > deadline:
                break
            try:
                cfg = f"--psm {psm} -c preserve_interword_spaces=1"
                try:
                    text = pytesseract.image_to_string(variant, lang=lang, config=cfg, timeout=OCR_PASS_TIMEOUT)
                except TypeError:
                    # 老版本 pytesseract 没有 timeout 参数
                    text = pytesseract.image_to_string(variant, lang=lang, config=cfg)
            except Exception:
                continue
            score = _quality(text)
            if score > best["score"]:
                best = {"text": text, "score": score, "variant": vname, "psm": psm}
            if best["score"] > 120:
                break
        if best["score"] > 180 or time.time() > deadline:
            break

    text = best["text"].strip()
    confidence = 0.0
    low: list = []
    if text:
        try:
            frame = pytesseract.image_to_data(
                Image.open(io.BytesIO(data)), lang=lang, output_type=pytesseract.Output.DICT
            )
            vals = [
                float(v)
                for v in frame.get("conf", [])
                if str(v).lstrip("-").isdigit() and float(v) >= 0
            ]
            confidence = round(sum(vals) / len(vals), 1) if vals else 0.0
            for w, cv in zip(frame.get("text", []), frame.get("conf", [])):
                try:
                    c = float(cv)
                except (TypeError, ValueError):
                    continue
                ww = str(w or "").strip()
                if ww and 0 <= c < LOW_CONF and len(ww) >= 2:
                    low.append({"word": ww, "conf": round(c, 1)})
        except Exception:
            confidence = 0.0
    return {
        "ok": bool(text),
        "text": text,
        "confidence": confidence,
        "low": low,
        "variant": best["variant"],
        "psm": best["psm"],
        "size": list(img.size),
        "error": "" if text else "图片中未识别到文字，可改用云端视觉模型",
    }
