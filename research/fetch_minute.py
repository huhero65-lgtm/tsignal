"""研究用：下载股票池 60 分钟线（前复权 + 不复权），在 GitHub Actions 上跑。

  python research/fetch_minute.py research/data/pool.csv out_dir

先用 3 只股票实测各数据源能取到多长历史，再按最长的来源下载全部。
输出 out_dir/minute60.parquet：code, dt(YYYY-MM-DD HH:MM), open, high, low, close（前复权）, vol, amount, rclose（不复权）, src
"""
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pandas as pd

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}


def em(http, code, fqt):
    c, ex = code.split(".")
    secid = ("1." if ex == "SH" else "0.") + c
    last = None
    for host in ("push2his.eastmoney.com", "7.push2his.eastmoney.com", "33.push2his.eastmoney.com"):
        try:
            r = http.get(f"https://{host}/api/qt/stock/kline/get",
                         params={"secid": secid, "klt": 60, "fqt": fqt, "beg": "20150101", "end": "20500101", "lmt": 100000,
                                 "fields1": "f1,f2,f3", "fields2": "f51,f52,f53,f54,f55,f56,f57"},
                         headers={**UA, "Referer": "https://quote.eastmoney.com/"}, timeout=30)
            r.raise_for_status()
            kl = ((r.json() or {}).get("data") or {}).get("klines") or []
            rows = [k.split(",") for k in kl]
            return pd.DataFrame([{"dt": x[0], "open": float(x[1]), "close": float(x[2]), "high": float(x[3]), "low": float(x[4]),
                                  "vol": float(x[5]), "amount": float(x[6])} for x in rows])
        except Exception as e:
            last = e
    raise last


def sina(http, code):
    c, ex = code.split(".")
    r = http.get("https://quotes.sina.cn/cn/api/jsonp_v2.php/var/CN_MarketDataService.getKLineData",
                 params={"symbol": ex.lower() + c, "scale": 60, "ma": "no", "datalen": 10000}, headers=UA, timeout=30)
    r.raise_for_status()
    t = r.text
    js = json.loads(t[t.index("(") + 1:t.rindex(")")])
    return pd.DataFrame([{"dt": x["day"][:16], "open": float(x["open"]), "close": float(x["close"]), "high": float(x["high"]),
                          "low": float(x["low"]), "vol": float(x["volume"]), "amount": float("nan")} for x in js])


def one(http, code, src):
    if src == "eastmoney":
        q = em(http, code, 1)
        r = em(http, code, 0)[["dt", "close"]].rename(columns={"close": "rclose"})
        d = q.merge(r, on="dt", how="left")
    else:
        d = sina(http, code)                      # 新浪只有不复权；前复权在研究里按日线复权因子换算
        d["rclose"] = d["close"]
    d.insert(0, "code", code)
    d["src"] = src
    return d


def probe(http, codes):
    rep = {}
    for name, fn in (("eastmoney", lambda c: em(http, c, 1)), ("sina", lambda c: sina(http, c))):
        res = []
        for c in codes:
            try:
                d = fn(c)
                res.append((c, len(d), d.dt.min() if len(d) else None, d.dt.max() if len(d) else None))
            except Exception as e:
                res.append((c, 0, repr(e)[:80], None))
        rep[name] = res
        print(name, res, flush=True)
    return rep


def main(pool_csv, out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    http = httpx.Client(timeout=30)
    codes = pd.read_csv(pool_csv).code.tolist()
    rep = probe(http, ["600519.SH", "000001.SZ", "300059.SZ"])
    score = {k: sum(n for _, n, *_ in v) for k, v in rep.items()}
    src = max(score, key=score.get)
    print("选用数据源：", src, score, flush=True)
    (out / "probe.json").write_text(json.dumps(rep, ensure_ascii=False, default=str, indent=1))
    if score[src] == 0:
        raise SystemExit("所有数据源都取不到")
    parts, failed = [], []

    def job(c):
        for attempt in range(4):
            try:
                return one(http, c, src)
            except Exception as e:
                if attempt == 3:
                    failed.append((c, repr(e)[:80]))
                    return None
                time.sleep(3 * (attempt + 1) ** 2)

    with ThreadPoolExecutor(4) as ex:
        for i, d in enumerate(ex.map(job, codes), 1):
            if d is not None and len(d):
                parts.append(d)
            if i % 100 == 0:
                print(f"{i}/{len(codes)}", flush=True)
    d = pd.concat(parts, ignore_index=True)
    d.to_parquet(out / "minute60.parquet")
    print(f"完成：{d.code.nunique()} 只，{len(d)} 行，{d.dt.min()} ~ {d.dt.max()}；失败 {len(failed)}")
    for c, e in failed[:20]:
        print("  失败", c, e)


if __name__ == "__main__":
    main(*sys.argv[1:3])
