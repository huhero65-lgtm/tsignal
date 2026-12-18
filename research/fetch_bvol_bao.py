"""底部放量回测的数据（baostock 版，2026-12-18）：腾讯日K在 GitHub 机房拉到一半就被限流，改用 baostock（匿名登录）。

  python research/fetch_bvol_bao.py 输出目录 起始日期 分片k/n

输出：
- basic_k.parquet：股票基本信息（code, name, ipoDate, outDate, type, status），含已退市
- bars_k.parquet：前复权日K：symbol, date, open, high, low, close, vol（股）, amount（元）, turn（换手率 %）, pct（涨跌幅 %）, st（当天是否 ST）
  流通市值 ≈ amount ÷ (turn / 100)。股票池 = 起始日期以来上市过的沪深 A 股（含已退市），按代码分片。
"""
import sys
import time
from pathlib import Path

import baostock as bs
import pandas as pd

F = "date,open,high,low,close,volume,amount,turn,pctChg,isST,tradestatus"


def rows_of(rs):
    out = []
    while rs.error_code == "0" and rs.next():
        out.append(rs.get_row_data())
    return out


def main(out, start, shard):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    k0, n0 = (int(x) for x in shard.split("/"))
    lg = bs.login()
    print("登录", lg.error_code, lg.error_msg, flush=True)
    rs = bs.query_stock_basic()
    basic = pd.DataFrame(rows_of(rs), columns=rs.fields)
    basic = basic[(basic.type == "1") & basic.code.str.match(r"^(sh\.6|sz\.0|sz\.3)")]
    basic = basic[(basic.outDate == "") | (basic.outDate >= start)]
    basic = basic[basic.code.str[-6:].astype(int) % n0 == k0]
    basic.to_parquet(out / f"basic_{k0}.parquet")
    print("本分片股票", len(basic), flush=True)
    got, bad, t0 = [], [], time.time()
    for i, code in enumerate(basic.code):
        for k in range(3):
            try:
                rs = bs.query_history_k_data_plus(code, F, start_date=start, end_date="2030-12-31", frequency="d", adjustflag="2")
                if rs.error_code != "0":
                    raise RuntimeError(rs.error_msg)
                sym = f"{code[3:]}.{code[:2].upper()}"
                got += [[sym] + r for r in rows_of(rs)]
                break
            except Exception as e:      # noqa: BLE001
                if k == 2:
                    bad.append((code, str(e)[:60]))
                time.sleep(2 * (k + 1))
                bs.logout()
                bs.login()
        if (i + 1) % 200 == 0:
            print("日K", i + 1, "/", len(basic), "失败", len(bad), f"{time.time() - t0:.0f}s", flush=True)
            save(got, bad, out, k0)                      # 中途存一次：超时被停掉也有数据
    bs.logout()
    df = save(got, bad, out, k0)
    print("完成：行数", len(df), "股票", df.symbol.nunique(), "日期", df.date.min(), df.date.max(), "失败", len(bad), flush=True)


def save(got, bad, out, k0):
    df = pd.DataFrame(got, columns=["symbol"] + F.split(","))
    df = df.rename(columns={"volume": "vol", "pctChg": "pct", "isST": "st", "tradestatus": "trade"})
    for c in ["open", "high", "low", "close", "vol", "amount", "turn", "pct"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df[df.trade == "1"].drop(columns="trade")
    df["st"] = df.st == "1"
    for c in ["open", "high", "low", "close", "turn", "pct"]:
        df[c] = df[c].astype("float32")
    df = df.reset_index(drop=True)
    df.to_parquet(out / f"bars_{k0}.parquet", compression="zstd")
    pd.DataFrame(bad, columns=["code", "err"]).to_csv(out / f"failed_{k0}.csv", index=False)
    return df


if __name__ == "__main__":
    main(*sys.argv[1:4])
