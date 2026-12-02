"""热点打法回测的数据（2026-12-02）：在 GitHub Actions 上跑，东方财富公开接口（不带任何账号凭证）。

  python research/fetch_hot.py 输出目录 [--stocks]

输出：
- concepts.parquet：概念板块列表（code, name）
- board_bars.parquet：概念板块日K（code, date, open, close, high, low, amount），不复权指数
- members.parquet：概念成分（code, symbol），当前成分（用今天的成分回看过去，结果偏乐观）
- stocks_2024.parquet：全部沪深 A 股 2023-12-01 起的前复权日K（--stocks 时）
  列：symbol, date, open, close, high, low, vol, amount, pct（东财涨跌幅，%）
"""
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pandas as pd

EM = ["push2.eastmoney.com", "82.push2.eastmoney.com", "17.push2.eastmoney.com", "29.push2.eastmoney.com"]
EMH = ["push2his.eastmoney.com", "33.push2his.eastmoney.com", "63.push2his.eastmoney.com"]
HDR = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36",
       "Referer": "https://quote.eastmoney.com/", "Connection": "close"}
HTTP = httpx.Client(timeout=15, headers=HDR, limits=httpx.Limits(max_keepalive_connections=0), follow_redirects=False)
STAT = {"ok": 0, "fail": 0}


def get(hosts, path, params, tries=3):
    last = None
    for k in range(tries):
        for h in hosts:
            try:
                r = HTTP.get(f"https://{h}{path}", params=params)
                if r.status_code != 200:
                    last = f"HTTP {r.status_code}"
                    continue
                STAT["ok"] += 1
                return (r.json() or {}).get("data") or {}
            except Exception as e:      # noqa: BLE001
                last = type(e).__name__
        time.sleep(0.5 * (k + 1))
    STAT["fail"] += 1
    raise RuntimeError(f"{path} {params.get('secid') or params.get('fs')}: {last}")


def clist(fs, fields="f12,f13,f14"):
    rows, pn = [], 1
    while True:
        d = get(EM, "/api/qt/clist/get", {"pn": pn, "pz": 100, "po": 1, "np": 1, "fltt": 2, "invt": 2, "fid": "f12",
                                          "fs": fs, "fields": fields})
        diff, total = d.get("diff") or [], d.get("total") or 0
        rows += diff
        if not diff or pn * 100 >= total:
            break
        pn += 1
        time.sleep(0.1)
    return rows


def kline(secid, fqt, beg="0", fields2="f51,f52,f53,f54,f55,f56,f57"):
    d = get(EMH, "/api/qt/stock/kline/get", {"secid": secid, "klt": 101, "fqt": fqt, "beg": beg, "end": "20500101",
                                             "lmt": 5000, "fields1": "f1,f2,f3", "fields2": fields2})
    return d.get("klines") or []


def board_bars(code):
    rows = []
    for k in kline(f"90.{code}", 0):
        x = k.split(",")
        rows.append((code, x[0], float(x[1]), float(x[2]), float(x[3]), float(x[4]), float(x[6])))
    return rows


def members(code):
    out = []
    for x in clist(f"b:{code}"):
        c = str(x.get("f12", ""))
        if len(c) == 6 and c[0] in "036":
            out.append((code, f"{c}.{'SH' if int(x.get('f13') or 0) == 1 else 'SZ'}"))
    return out


def stock_bars(sym):
    code, ex = sym.split(".")
    rows = []
    for k in kline(("1." if ex == "SH" else "0.") + code, 1, "20231201", "f51,f52,f53,f54,f55,f56,f57,f59"):
        x = k.split(",")
        rows.append((sym, x[0], float(x[1]), float(x[2]), float(x[3]), float(x[4]), float(x[5]), float(x[6]), float(x[7])))
    return rows


def pmap(fn, items, workers=6, label=""):
    out, bad = [], []
    def one(it):
        try:
            return fn(it)
        except Exception as e:      # noqa: BLE001
            bad.append((it, str(e)[:80]))
            return []
    with ThreadPoolExecutor(workers) as ex:
        for i, r in enumerate(ex.map(one, items)):
            out += r
            if (i + 1) % 200 == 0:
                print(label, i + 1, "/", len(items), "失败", len(bad), flush=True)
    print(label, "完成", len(items), "失败", len(bad), bad[:5], flush=True)
    return out, bad


def main(out, with_stocks):
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    cs = clist("m:90+t:3")
    con = pd.DataFrame([(x["f12"], x["f14"]) for x in cs], columns=["code", "name"]).drop_duplicates("code")
    con.to_parquet(out / "concepts.parquet")
    print("概念", len(con), flush=True)
    bb, bad1 = pmap(board_bars, con.code.tolist(), 6, "板块日K")
    pd.DataFrame(bb, columns=["code", "date", "open", "close", "high", "low", "amount"]).to_parquet(out / "board_bars.parquet")
    mm, bad2 = pmap(members, con.code.tolist(), 4, "成分股")
    pd.DataFrame(mm, columns=["code", "symbol"]).to_parquet(out / "members.parquet")
    if with_stocks:
        al = clist("m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23")
        syms = sorted({f"{x['f12']}.{'SH' if int(x.get('f13') or 0) == 1 else 'SZ'}" for x in al
                       if len(str(x.get('f12', ''))) == 6 and str(x['f12'])[0] in "036"})
        print("A股", len(syms), flush=True)
        sb, bad3 = pmap(stock_bars, syms, 8, "个股日K")
        pd.DataFrame(sb, columns=["symbol", "date", "open", "close", "high", "low", "vol", "amount", "pct"]).to_parquet(out / "stocks_2024.parquet")
        pd.DataFrame(bad3, columns=["symbol", "err"]).to_csv(out / "stocks_failed.csv", index=False)
    print("请求", STAT, flush=True)


if __name__ == "__main__":
    main(sys.argv[1], "--stocks" in sys.argv)
