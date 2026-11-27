"""研究用：从腾讯行情下载股票池的日K（前复权 + 不复权），供 2024 年以后的样本外检验。

在 GitHub Actions 上跑（沙盒连不上腾讯）：工作流「研究数据下载」，结果推到 research-data 分支。
  python research/fetch_tencent.py research/data/pool.csv 2022-06-01 out.parquet

输出列：code, date, open, high, low, close（前复权）, vol（手）, ropen, rclose（不复权）, name
"""
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import pandas as pd

URL = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
PAGE = 640


def key_of(code):
    c, ex = code.split(".")
    return ex.lower() + c


def fetch(http, key, start, fq):
    rows_all, end, name = [], "", ""
    for _ in range(20):
        for attempt in range(5):
            try:
                r = http.get(URL, params={"param": f"{key},day,{start},{end},{PAGE},{fq}"})
                r.raise_for_status()
                d = r.json()["data"][key]
                break
            except Exception:
                if attempt == 4:
                    raise
                time.sleep(3 * (attempt + 1) ** 2)
        rows = d.get("qfqday" if fq else "day") or d.get("day") or []
        qt = (d.get("qt") or {}).get(key) or []
        name = name or (qt[1] if len(qt) > 1 else "")
        rows_all = list(rows) + rows_all
        if len(rows) < PAGE or rows[0][0] <= start:
            break
        end = str((pd.Timestamp(rows[0][0]) - pd.Timedelta(days=1)).date())
    df = pd.DataFrame([x[:6] for x in rows_all], columns=["date", "open", "close", "high", "low", "vol"])
    df = df[df.date >= start].drop_duplicates("date", keep="last")
    for c in ["open", "close", "high", "low", "vol"]:
        df[c] = df[c].astype(float)
    return df, name


def one(http, code, start):
    key = key_of(code)
    q, name = fetch(http, key, start, "qfq")
    r, _ = fetch(http, key, start, "")
    r = r[["date", "open", "close"]].rename(columns={"open": "ropen", "close": "rclose"})
    m = q.merge(r, on="date", how="inner")
    m.insert(0, "code", code)
    m["name"] = name
    return m


def main(pool_csv, start, out):
    codes = pd.read_csv(pool_csv).code.tolist()
    http = httpx.Client(timeout=20, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"})
    parts, failed = [], []

    def job(cd):
        try:
            return one(http, cd, start)
        except Exception as e:
            failed.append((cd, repr(e)[:80]))
            return None

    with ThreadPoolExecutor(3) as ex:
        for i, df in enumerate(ex.map(job, codes), 1):
            if df is not None and len(df):
                parts.append(df)
            if i % 100 == 0:
                print(f"{i}/{len(codes)}", flush=True)
    d = pd.concat(parts, ignore_index=True)
    d.to_parquet(out)
    print(f"完成：{d.code.nunique()} 只，{len(d)} 行，{d.date.min()} ~ {d.date.max()}；失败 {len(failed)}")
    for cd, e in failed[:20]:
        print("  失败", cd, e)


if __name__ == "__main__":
    main(*sys.argv[1:4])
