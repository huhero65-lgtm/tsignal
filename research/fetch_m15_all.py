"""研究用：全部沪深 A 股最近 320 根 15 分钟线（约 20 个交易日，腾讯接口，不复权）+ 实时行情摘要。在 GitHub Actions 上跑。

  python research/fetch_m15_all.py 输出目录
输出：m15.parquet（code, dt, open, high, low, close, vol[股]）、quotes.parquet（code, name, price, chg, turnover, amount_wan, mcap_float, mcap_total）
"""
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.instruments import fetch_all  # noqa: E402

URL = "https://ifzq.gtimg.cn/appstock/app/kline/mkline"
HTTP = httpx.Client(timeout=15, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"},
                    limits=httpx.Limits(max_connections=32))


def f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def one(sym):
    code, ex = sym.split(".")
    key = ex.lower() + code
    lot = 1 if code[:3] in ("688", "689") else 100
    for _ in range(3):
        try:
            js = HTTP.get(URL, params={"param": f"{key},m15,,320"}).json()
            d = js["data"][key]
            bars = [(sym, str(x[0]), f(x[1]), f(x[3]), f(x[4]), f(x[2]), (f(x[5]) or 0) * lot) for x in d.get("m15") or []]
            q = (d.get("qt") or {}).get(key) or []
            quote = (sym, q[1] if len(q) > 1 else "", f(q[3]) if len(q) > 3 else None, f(q[32]) if len(q) > 32 else None,
                     f(q[38]) if len(q) > 38 else None, f(q[37]) if len(q) > 37 else None,
                     f(q[44]) if len(q) > 44 else None, f(q[45]) if len(q) > 45 else None)
            return bars, quote
        except Exception:      # noqa: BLE001
            continue
    return [], None


def main(out):
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    syms = sorted(s for s, c, n, k in fetch_all() if k == "stock" and s.endswith((".SH", ".SZ")))
    print("股票数", len(syms), flush=True)
    bars, quotes = [], []
    with ThreadPoolExecutor(24) as ex:
        for i, (b, q) in enumerate(ex.map(one, syms)):
            bars += b
            if q:
                quotes.append(q)
            if i % 500 == 0:
                print(i, len(bars), flush=True)
    B = pd.DataFrame(bars, columns=["code", "dt", "open", "high", "low", "close", "vol"])
    Q = pd.DataFrame(quotes, columns=["code", "name", "price", "chg", "turnover", "amount_wan", "mcap_float", "mcap_total"])
    B.to_parquet(out / "m15.parquet"); Q.to_parquet(out / "quotes.parquet")
    print("完成", B.code.nunique(), len(B), B.dt.min(), B.dt.max())


if __name__ == "__main__":
    main(sys.argv[1])
