"""实时行情（腾讯 qt.gtimg.cn，免 Key）。只用于页面显示现价，不参与算分。

一次请求最多 60 只；结果在内存里缓存 8 秒，多个用户同时刷新也只打一次接口。
"""
import datetime as dt
import threading
import time

import httpx

from . import market

URL = "https://qt.gtimg.cn/q="
BATCH = 60
TTL = 8.0
_cache = {}            # symbol -> (fetched_at, quote)
_lock = threading.Lock()
_http = None


def _client():
    global _http
    if _http is None:
        _http = httpx.Client(timeout=6, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"})
    return _http


def _key(symbol):
    code, ex = symbol.split(".")
    return ex.lower() + code


def parse(text):
    """解析 v_sh600519="1~名称~代码~现价~昨收~今开~…~时间(30)~涨跌(31)~涨跌幅%(32)~最高(33)~最低(34)…"; """
    out = {}
    for part in text.split(";"):
        part = part.strip()
        if not part.startswith("v_") or '="' not in part:
            continue
        key, body = part[2:].split('="', 1)
        f = body.rstrip('"').split("~")
        if len(f) < 35:
            continue
        try:
            price, prev = float(f[3]), float(f[4])
        except ValueError:
            continue
        ts = f[30]
        t = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]} {ts[8:10]}:{ts[10:12]}:{ts[12:14]}" if len(ts) >= 14 else ""
        sym = f"{key[2:]}.{key[:2].upper()}"
        # 停牌或集合竞价前没有成交价：用昨收，涨跌记空。
        # 腾讯对停牌股有两种写法：现价 0；或者现价 = 昨收、今开 0、成交量 0（12-11 起停牌的珂玛科技就是这样，以前没认出来，收盘任务一直等它到 19:00）
        if price <= 0 or ((_f(f[5]) or 0) <= 0 and (_f(f[6]) or 0) <= 0):
            price = prev or price
            out[sym] = {"price": prev or None, "prev_close": prev or None, "chg": None, "time": t, "halted": True,
                        "float_shares": _f(f[72]) if len(f) > 72 else None}
            continue
        out[sym] = {"price": price, "prev_close": prev, "chg": (price / prev - 1) if prev else None,
                    "high": _f(f[33]), "low": _f(f[34]), "open": _f(f[5]), "time": t, "halted": False,
                    "amount": (_f(f[37]) or 0) * 1e4 if len(f) > 37 and _f(f[37]) is not None else None,
                    "float_shares": _f(f[72]) if len(f) > 72 else None, "turnover": _f(f[38]) if len(f) > 38 else None,
                    "pe": _f(f[39]) if len(f) > 39 else None, "mcap": _f(f[45]) if len(f) > 45 else None,     # 市盈率（TTM）、总市值（亿）
                    "pb": _f(f[46]) if len(f) > 46 else None}
    return out


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def get(symbols):
    """返回 {symbol: quote}。取不到的不在结果里（页面退回显示收盘价）。"""
    now = time.time()
    with _lock:
        need = [s for s in dict.fromkeys(symbols) if s and (s not in _cache or now - _cache[s][0] > TTL)]
    bad = 0
    for i in range(0, len(need), BATCH):
        chunk = need[i:i + BATCH]
        try:
            r = _client().get(URL + ",".join(_key(s) for s in chunk))
            r.raise_for_status()
            r.encoding = "gbk"
            got = parse(r.text)
        except (httpx.HTTPError, ValueError) as e:
            bad += 1
            err = type(e).__name__
            continue
        with _lock:
            for s, q in got.items():
                _cache[s] = (now, q)
    if need:
        from . import health
        health.mark("quotes", "ok" if not bad else "missing", "" if not bad else f"{bad} 批取不到：{err}")
    with _lock:
        return {s: _cache[s][1] for s in symbols if s in _cache}


def session_open(now=None):
    """是否在交易时段（含集合竞价）：页面据此决定要不要每 10 秒刷新。"""
    now = now or market.now()
    if not market.is_trading_day(now.date()):
        return False
    t = now.time()
    return dt.time(9, 15) <= t <= dt.time(11, 31) or dt.time(12, 59) <= t <= dt.time(15, 1)
