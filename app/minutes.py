"""分钟线留存（2026-11-30 起）：每个交易日收盘任务把自选股的 1 分钟、5 分钟线存进库，供以后研究分时买卖点。

腾讯 mkline 接口每个周期只给最近 320 根（1 分钟约 1.3 天、5 分钟约 6.7 天），所以必须每天存。
价格不复权；成交量统一换成"股"（沪深主板 / 创业板接口单位是手，科创板是股）。
"""
import logging

import httpx

from . import db

log = logging.getLogger("tsignal.minutes")
URL = "https://ifzq.gtimg.cn/appstock/app/kline/mkline"
FREQS = ("m1", "m5")
INDEXES = ("000001.SH", "399001.SZ", "399006.SZ", "000688.SH", "000852.SH")     # 上证、深成指、创业板指、科创50、中证1000


def parse(symbol, freq, js):
    code, ex = symbol.split(".")
    key = ex.lower() + code
    rows = (((js or {}).get("data") or {}).get(key) or {}).get(freq) or []
    lot = 1 if code[:3] in ("688", "689") else 100
    out = []
    for x in rows:
        try:
            t = str(x[0])
            out.append((symbol, freq, f"{t[:4]}-{t[4:6]}-{t[6:8]} {t[8:10]}:{t[10:12]}",
                        float(x[1]), float(x[3]), float(x[4]), float(x[2]), float(x[5]) * lot))
        except (TypeError, ValueError, IndexError):
            continue
    return out


def save(symbols, http=None):
    """返回 (成功只数, 写入行数)。单只失败不影响其他。"""
    http = http or httpx.Client(timeout=15, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"})
    ok, n = 0, 0
    for s in symbols:
        code, ex = s.split(".")
        try:
            rows = []
            for f in FREQS:
                r = http.get(URL, params={"param": f"{ex.lower()}{code},{f},,320"})
                r.raise_for_status()
                rows += parse(s, f, r.json())
            with db.tx() as c:
                c.executemany("INSERT OR REPLACE INTO minute_bar(symbol,freq,dt,open,high,low,close,vol) VALUES(?,?,?,?,?,?,?,?)", rows)
            ok += 1; n += len(rows)
        except Exception as e:      # noqa: BLE001
            log.warning("分钟线保存失败 %s：%s", s, e)
    return ok, n
