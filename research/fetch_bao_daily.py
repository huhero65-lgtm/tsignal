"""研究用：baostock 日K（前复权）+ 真实换手率，在 GitHub Actions 上跑。

  python research/fetch_bao_daily.py 股票清单.csv 输出.parquet
输出列：code, date, open, high, low, close, volume, amount, turn（换手率 %）, tradestatus
"""
import sys

import baostock as bs
import pandas as pd


def main(pool, out):
    lg = bs.login(); print("登录", lg.error_code, lg.error_msg, flush=True)
    rows = []
    for code in pd.read_csv(pool).code:
        c, ex = code.split(".")
        rs = bs.query_history_k_data_plus(f"{ex.lower()}.{c}", "date,open,high,low,close,volume,amount,turn,tradestatus",
                                          start_date="2015-01-01", end_date="2030-12-31", frequency="d", adjustflag="2")
        n = 0
        while rs.error_code == "0" and rs.next():
            r = rs.get_row_data(); rows.append([code] + r); n += 1
        print(code, n, rs.error_msg, flush=True)
    d = pd.DataFrame(rows, columns=["code", "date", "open", "high", "low", "close", "volume", "amount", "turn", "tradestatus"])
    for k in ["open", "high", "low", "close", "volume", "amount", "turn"]:
        d[k] = pd.to_numeric(d[k], errors="coerce")
    d.to_parquet(out)
    print("完成", d.code.nunique(), len(d), d.date.min(), d.date.max())


if __name__ == "__main__":
    main(*sys.argv[1:3])
