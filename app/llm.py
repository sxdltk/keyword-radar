"""Optional cloud LLM (OpenAI-compatible) for screenshot understanding and page summaries."""
from __future__ import annotations

import base64
import json
import re


def _cfg() -> dict:
    from app.config import get_settings

    return get_settings().get("llm", {}) or {}


def available() -> bool:
    c = _cfg()
    return bool(c.get("enabled") and c.get("api_key"))


def status() -> dict:
    c = _cfg()
    return {
        "enabled": bool(c.get("enabled")),
        "configured": bool(c.get("api_key")),
        "base_url": c.get("base_url", ""),
        "chat_model": c.get("chat_model", ""),
        "vision_model": c.get("vision_model", ""),
    }


def _post(messages: list, model: str, max_tokens: int = 1400, temperature: float = 0.2) -> str:
    import urllib.request

    c = _cfg()
    base = (c.get("base_url") or "").rstrip("/")
    key = c.get("api_key") or ""
    if not base or not key:
        raise RuntimeError("未配置云端模型 API Key")
    if "anthropic" in base:
        url = base + "/v1/messages"
        sys_msg = [m for m in messages if m.get("role") == "system"]
        user_msg = [m for m in messages if m.get("role") != "system"]
        payload = {
            "model": model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "system": " ".join(str(m.get("content")) for m in sys_msg),
            "messages": [
                {
                    "role": m.get("role", "user"),
                    "content": (
                        m.get("content")
                        if isinstance(m.get("content"), list)
                        else [{"type": "text", "text": str(m.get("content"))}]
                    ),
                }
                for m in user_msg
            ],
        }
        headers = {
            "Content-Type": "application/json",
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
        }
    else:
        url = base + "/chat/completions"
        payload = {
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        headers = {"Content-Type": "application/json", "Authorization": "Bearer " + key}
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers)
    with urllib.request.urlopen(req, timeout=90) as resp:
        body = resp.read().decode("utf-8", "ignore")
    data = json.loads(body)
    if "choices" in data:
        msg = data["choices"][0].get("message", {})
        content = msg.get("content")
        if isinstance(content, list):
            content = " ".join(p.get("text", "") for p in content if isinstance(p, dict))
        return str(content or "")
    if "content" in data:
        parts = data["content"]
        if isinstance(parts, list):
            return " ".join(p.get("text", "") for p in parts if isinstance(p, dict))
        return str(parts)
    return ""


def _json_from(text: str) -> dict:
    if not text:
        return {}
    cleaned = text.strip()
    cleaned = re.sub(r"^\x60\x60\x60(?:json)?", "", cleaned).strip()
    cleaned = re.sub(r"\x60\x60\x60$", "", cleaned).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start >= 0 and end > start:
        cleaned = cleaned[start : end + 1]
    try:
        return json.loads(cleaned)
    except Exception:
        return {}


JSON_EXAMPLE = (
    '{"keywords":[{"word":"FastAPI","type":"tech","score":0.9}],'
    '"summary":"","intents":["deployment"],"entities":[]}'
)

ANALYZE_PROMPT = (
    "你是技术情报分析助手。根据用户提供的截图 OCR 文本或文字描述，抽取技术关键词。\n"
    "keywords 每项包含 word(关键词)、type(tech|concept|error_code|command|term|product)、score(0-1 相对重要性)。\n"
    "另外给出 summary(一句话说明这段内容讲了什么)、intents(可选值: deployment/source/tutorial/troubleshoot/download/comparison/api)、"
    "entities(软件名、版本、URL 等)。\n"
    "只输出 JSON，不要解释。格式示例: " + JSON_EXAMPLE
)


def analyze_image(image_bytes: bytes, mime: str = "image/png", ocr_text: str = "") -> dict:
    if not available():
        raise RuntimeError("云端模型未启用")
    c = _cfg()
    model = c.get("vision_model") or c.get("chat_model") or "MiniMax-VL-01"
    b64 = base64.b64encode(image_bytes).decode("ascii")
    extra = ("\nOCR 文本参考:\n" + ocr_text[:2000]) if ocr_text else ""
    content = [
        {"type": "text", "text": ANALYZE_PROMPT + extra},
        {"type": "image_url", "image_url": {"url": "data:" + mime + ";base64," + b64}},
    ]
    raw = _post([{"role": "user", "content": content}], model=model, max_tokens=1600)
    return _json_from(raw) or {"keywords": [], "summary": raw[:500], "intents": [], "entities": []}


def analyze_text(text: str) -> dict:
    if not available():
        raise RuntimeError("云端模型未启用")
    c = _cfg()
    model = c.get("chat_model") or c.get("vision_model") or "MiniMax-M3.1"
    raw = _post(
        [
            {"role": "system", "content": "你是技术情报分析助手，只输出 JSON。"},
            {"role": "user", "content": ANALYZE_PROMPT + "\n\n用户内容:\n" + (text or "")[:6000]},
        ],
        model=model,
        max_tokens=1600,
    )
    return _json_from(raw) or {"keywords": [], "summary": raw[:500], "intents": [], "entities": []}


def summarize(text: str, url: str = "", max_bullets: int = 6) -> dict:
    """Summarize a page body; uses the cloud model when configured, else extractive fallback."""
    body = (text or "").strip()
    if not body:
        return {"summary": "", "bullets": [], "engine": "none"}
    if available():
        try:
            c = _cfg()
            model = c.get("chat_model") or "MiniMax-M3.1"
            raw = _post(
                [
                    {
                        "role": "system",
                        "content": "你是技术资料摘要助手，用中文输出要点，控制在 6 条以内。",
                    },
                    {
                        "role": "user",
                        "content": (
                            "请总结以下网页内容，先给一句话总述，再给要点列表。\nURL: "
                            + (url or "")
                            + "\n\n"
                            + body[:12000]
                        ),
                    },
                ],
                model=model,
                max_tokens=1200,
            )
            lines = [l.strip(" -•\t") for l in raw.splitlines() if l.strip()]
            bullets = [l for l in lines if len(l) > 3][:max_bullets]
            summary = bullets[0] if bullets else raw[:300]
            bullets = bullets[1:] if len(bullets) > 1 else bullets
            return {"summary": summary, "bullets": bullets, "engine": "llm"}
        except Exception as exc:  # pragma: no cover
            fallback = _extractive(body, max_bullets)
            fallback["engine"] = "fallback:" + type(exc).__name__
            return fallback
    fallback = _extractive(body, max_bullets)
    fallback["engine"] = "extractive"
    return fallback


def _extractive(body: str, max_bullets: int) -> dict:
    text = re.sub(r"\s+", " ", body)
    sentences = [s.strip() for s in re.split(r"(?<=[。！？!?\.])", text) if len(s.strip()) > 12]
    bullets = sentences[:max_bullets]
    return {"summary": bullets[0] if bullets else text[:200], "bullets": bullets, "engine": "extractive"}
