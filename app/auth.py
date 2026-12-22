"""访问保护：网页登录页 + 签名会话 Cookie。

账号密码来自环境变量（KR_AUTH_USER / KR_AUTH_PASS），主机上写在 .kr-auth 文件里，
既不进 Git 仓库，也不写进日志。会话用 HMAC 签名的 Cookie：
"用户名.过期时间.签名"，改密码即让旧会话全部失效，不需要服务端存会话表。
"""
from __future__ import annotations

import hashlib
import hmac
import time

COOKIE_NAME = "kr_sid"
SESSION_TTL = 7 * 24 * 3600  # 7 天


def is_enabled() -> bool:
    """是否启用了登录保护（没配账号密码就等于不保护）。"""
    from app.config import AUTH_PASS, AUTH_USER

    return bool(AUTH_USER and AUTH_PASS)


def check_credentials(user: str, pwd: str) -> bool:
    """校验账号密码，恒定时间比较。"""
    from app.config import AUTH_PASS, AUTH_USER

    if not is_enabled():
        return True
    ok_user = hmac.compare_digest(str(user or ""), AUTH_USER)
    ok_pass = hmac.compare_digest(str(pwd or ""), AUTH_PASS)
    return bool(ok_user and ok_pass)


def _sign_key() -> bytes:
    """会话签名密钥：跟口令绑定，口令改了旧会话立刻作废。"""
    from app.config import AUTH_PASS, AUTH_TOKEN

    raw = (AUTH_PASS or "") + "|" + (AUTH_TOKEN or "")
    return hashlib.sha256(("kr-session-v1|" + raw).encode("utf-8")).digest()


def make_session(user: str = "", ttl: int = SESSION_TTL) -> str:
    """签发会话令牌。"""
    exp = int(time.time() + max(60, int(ttl or SESSION_TTL)))
    payload = "%s.%d" % (user or "", exp)
    sig = hmac.new(_sign_key(), payload.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    return "%s.%s" % (payload, sig)


def verify_session(token: str) -> str:
    """校验会话令牌，返回用户名；无效返回空串。"""
    if not token:
        return ""
    parts = str(token).split(".")
    if len(parts) != 3:
        return ""
    user, exp_s, sig = parts
    payload = "%s.%s" % (user, exp_s)
    try:
        exp = int(exp_s)
    except Exception:
        return ""
    if exp < time.time():
        return ""
    want = hmac.new(_sign_key(), payload.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(sig, want):
        return ""
    return user


def cookie_header(token: str, max_age: int = SESSION_TTL) -> str:
    """写会话 Cookie（HttpOnly，前端 JS 读不到）。"""
    return "%s=%s; Path=/; Max-Age=%d; HttpOnly; SameSite=Lax" % (COOKIE_NAME, token, max_age)


def clear_cookie_header() -> str:
    return "%s=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax" % COOKIE_NAME



# ---- 登录失败次数限制（防暴力破解）----
_FAILS: dict = {}
_FAIL_WINDOW = 300.0   # 5 分钟内累计
_MAX_FAILS = 10


def too_many_failures(key: str) -> bool:
    """这个来源是不是试错太多次了。"""
    now = time.time()
    hits = [t for t in _FAILS.get(key, []) if now - t < _FAIL_WINDOW]
    _FAILS[key] = hits
    return len(hits) >= _MAX_FAILS


def note_failure(key: str) -> None:
    _FAILS.setdefault(key, []).append(time.time())


def clear_failures(key: str) -> None:
    _FAILS.pop(key, None)
