"""把后端的英文异常翻成中文提示。

原始错误只写服务端日志（事件时间线里也留一份），页面上的提示说人话。
"""
from __future__ import annotations

RULES = [
    ("cannot schedule new futures after interpreter shutdown", "任务中断了，请点「重新调查」再试一次"),
    ("not all arguments converted during string formatting", "格式化出错了，请点「重新调查」再试一次"),
    ("cannot join non-iterable", "数据拼装出错，请点「重新调查」再试一次"),
    ("connection reset", "网络连接被中断，请重试"),
    ("connection aborted", "网络连接被中断，请重试"),
    ("timed out", "请求超时了，请稍后重试"),
    ("timeout", "请求超时了，请稍后重试"),
    ("ssl", "证书校验失败，请检查网络代理设置"),
    ("name or service not known", "域名解析失败，请检查网络"),
    ("temporary failure in name resolution", "域名解析失败，请检查网络"),
    ("no space left", "磁盘空间不足，请清理后再试"),
    ("permission denied", "没有权限，请检查文件权限"),
    ("read timed out", "读取页面超时，这个站点可能比较慢"),
    ("http error 403", "对方站点拒绝访问（403），可能需要登录 Cookie"),
    ("http error 429", "对方站点限流了（429），过一会儿再试"),
    ("certificate verify failed", "证书校验失败，请检查网络代理设置"),
    ("max retries exceeded", "对方站点连不上，请稍后重试"),
]


def friendly(text: str, fallback: str = "") -> str:
    """把异常文本翻成人话；翻不出来就给通用提示，不把英文堆给用户看。"""
    raw = str(text or "").strip()
    low = raw.lower()
    for key, msg in RULES:
        if key in low:
            return msg
    if not raw:
        return fallback or "处理时出错了，请稍后重试";
    # "TypeError: xxx" 这种前缀去掉，只留人话部分
    if ":" in raw and len(raw.split(":", 1)[0]) < 30 and not raw.startswith("http"):
        head, _, tail = raw.partition(":")
        if tail.strip():
            raw = tail.strip()
    if len(raw) > 160:
        raw = raw[:160] + "…";
    return raw or fallback or "处理时出错了，请稍后重试"
