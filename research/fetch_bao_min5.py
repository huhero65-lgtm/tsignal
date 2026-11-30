"""研究用：baostock 5 分钟线（前复权），在 GitHub Actions 上跑。

  python research/fetch_bao_min5.py 股票清单.csv 输出.parquet [起始日期]
输出列：code, date, time(HHMM，该 5 分钟结束时刻), open, high, low, close, volume, amount
"""
import sys
import time

import baostock as bs
import pandas as pd


def main(pool, out, start="2019-01-01"):
    for i in range(8):                      # baostock 偶尔登录失败（网络接收错误），重试
        lg = bs.login(); print("登录", lg.error_code, lg.error_msg, flush=True)
        if lg.error_code == "0":
            break
        time.sleep(15)
    rows = []
    for code in pd.read_csv(pool).code:
        c, ex = code.split(".")
        rs = bs.query_history_k_data_plus(f"{ex.lower()}.{c}", "date,time,open,high,low,close,volume,amount",
                                          start_date=start, end_date="2030-12-31", frequency="5", adjustflag="2")
        n = 0
        while rs.error_code == "0" and rs.next():
            r = rs.get_row_data(); rows.append([code] + r); n += 1
        print(code, n, rs.error_msg, flush=True)
    d = pd.DataFrame(rows, columns=["code", "date", "time", "open", "high", "low", "close", "volume", "amount"])
    d["time"] = d.time.str[8:12]
    for k in ["open", "high", "low", "close", "volume", "amount"]:
        d[k] = pd.to_numeric(d[k], errors="coerce")
    d.to_parquet(out)
    print("完成", d.code.nunique(), len(d), d.date.min(), d.date.max())


if __name__ == "__main__":
    main(*sys.argv[1:4])
