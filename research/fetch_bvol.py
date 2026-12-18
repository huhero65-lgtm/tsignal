"""底部放量回测的数据（2026-12-18）：在 GitHub Actions 上跑（沙盒连不上行情网站），不带任何账号凭证。

  python research/fetch_bvol.py 输出目录 [起始日期=2021-06-01]

输出：
- universe.csv：现在的沪深 A 股列表（新浪）：symbol, name, price（最新价）, nmc（流通市值，万元）
- bars_0.parquet … bars_3.parquet：前复权日K（腾讯），列 symbol, date, open, high, low, close, vol
  （vol 单位：科创板是股，其余是手；同一只股票内部一致，只用来算量比）
只有现在还在交易的股票（退市的不在），结果会偏乐观一点。
"""
import datetime as dt
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pandas as pd

TX = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
HDR = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36", "Connection": "close"}
HTTP = httpx.Client(timeout=15, headers=HDR, limits=httpx.Limits(max_keepalive_connections=0))


def sina_list():
    url = "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData"
    rows, page = {}, 1
    while page < 150:
        js = None
        for k in range(4):
            try:
                js = HTTP.get(url, params={"page": page, "num": 100, "sort": "symbol", "asc": 1, "node": "hs_a"},
                              headers={"Referer": "https://finance.sina.com.cn/"}).json()
                break
            except Exception:      # noqa: BLE001
                time.sleep(1 + k)
        if not js:
            break
        for x in js:
            c = str(x.get("code", ""))
            if len(c) == 6 and c[0] in "036":
                s = f"{c}.{'SH' if c[0] == '6' else 'SZ'}"
                rows[s] = (s, x.get("name", ""), float(x.get("trade") or 0), float(x.get("nmc") or 0))
        if len(js) < 100:
            break
        page += 1
        time.sleep(0.2)
    return pd.DataFrame(sorted(rows.values()), columns=["symbol", "name", "price", "nmc"])


def bars(sym, start):
    code, ex = sym.split(".")
    key = ex.lower() + code
    rows, end = [], ""
    for _ in range(6):
        js = None
        for k in range(4):
            try:
                js = HTTP.get(TX, params={"param": f"{key},day,{start},{end},640,qfq"}, headers={"Referer": "https://gu.qq.com/"}).json()
                break
            except Exception:      # noqa: BLE001
                time.sleep(0.6 * (k + 1))
        if js is None:
            raise RuntimeError("腾讯日K失败")
        d = ((js.get("data") or {}).get(key)) or {}
        page = d.get("qfqday") or d.get("day") or []
        rows = page + rows
        if len(page) < 640 or not page or page[0][0] <= start:
            break
        end = str(dt.date.fromisoformat(page[0][0]) - dt.timedelta(days=1))
    out, seen = [], set()
    for x in rows:
        try:
            if x[0] in seen or x[0] < start:
                continue
            o, c, h, lo, v = (float(x[i]) for i in range(1, 6))
        except (TypeError, ValueError, IndexError):
            continue
        seen.add(x[0])
        out.append((sym, x[0], o, h, lo, c, v))
    return out


def main(out, start="2021-06-01"):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    uni = sina_list()
    uni.to_csv(out / "universe.csv", index=False)
    print("股票", len(uni), flush=True)
    syms = list(uni.symbol)
    got, bad = [], []

    def one(s):
        try:
            return bars(s, start)
        except Exception as e:      # noqa: BLE001
            bad.append((s, str(e)[:60]))
            return []
    with ThreadPoolExecutor(8) as ex:
        for i, r in enumerate(ex.map(one, syms)):
            got += r
            if (i + 1) % 500 == 0:
                print("日K", i + 1, "/", len(syms), "失败", len(bad), flush=True)
    retry = [s for s, _ in bad]
    bad.clear()
    for s in retry:                 # 失败的慢速再试一次
        got += one(s)
        time.sleep(0.5)
    print("日K完成，失败", len(bad), bad[:5], flush=True)
    df = pd.DataFrame(got, columns=["symbol", "date", "open", "high", "low", "close", "vol"])
    for c in ["open", "high", "low", "close", "vol"]:
        df[c] = df[c].astype("float32")
    df["k"] = df.symbol.map(lambda s: int(s[:6]) % 4)
    for k, g in df.groupby("k"):
        g.drop(columns="k").reset_index(drop=True).to_parquet(out / f"bars_{k}.parquet", compression="zstd")
    pd.DataFrame(bad, columns=["symbol", "err"]).to_csv(out / "failed.csv", index=False)
    print("行数", len(df), "日期", df.date.min(), df.date.max(), flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:])
