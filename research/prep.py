"""数据准备：读取全A日K，构造复权价格，选出"长期持有"股票池，保存为单个 parquet。"""
import glob
import os
import numpy as np
import pandas as pd

DATA = os.environ.get("ASTOCK_DIR", "../data/astock")  # astock-data release data-v1 解压目录
cols = ["date", "code", "open", "high", "low", "close", "amount", "total_mv",
        "adj_factor", "up_limit", "down_limit", "is_st"]
d = pd.concat([pd.read_parquet(f, columns=cols) for f in sorted(glob.glob(f"{DATA}/daily_20*.parquet"))],
              ignore_index=True)
d["date"] = pd.to_datetime(d["date"])
d = d.sort_values(["code", "date"]).reset_index(drop=True)
stocks = pd.read_parquet(f"{DATA}/stocks.parquet")
stocks["list_date"] = pd.to_datetime(stocks["list_date"])

# ---- 股票池：2015-07-01 前上市、2016 年首个交易日在交易且非 ST ----
first = d[d.date == d.loc[d.date >= "2016-01-01", "date"].min()]
first = first[(first.is_st == 0) & first.total_mv.notna()]
first = first.merge(stocks[["code", "list_date", "industry"]], on="code")
first = first[first.list_date < "2015-01-01"]
first = first.sort_values("total_mv", ascending=False).reset_index(drop=True)
first["mv_rank"] = np.arange(1, len(first) + 1)
pool = first[first.mv_rank <= 800][["code", "mv_rank", "industry"]]
pool["group"] = np.where(pool.mv_rank <= 300, "large", "mid")

d = d[d.code.isin(pool.code)].copy()
# 复权（后复权）价格：同一套价格用于持有和波段，二者可比
for c in ["open", "high", "low", "close"]:
    d["a" + c] = d[c] * d["adj_factor"]
# 一字涨跌停 / 开盘涨跌停标记（不复权价判断）
d["open_at_up"] = d.open >= d.up_limit - 0.005
d["open_at_down"] = d.open <= d.down_limit + 0.005

# 复权因子异常检查：单日复权收益 > 25% 或 < -25% 的股票剔除（数据缺陷）
d["aret"] = d.groupby("code")["aclose"].pct_change()
bad = d.loc[d.aret.abs() > 0.25, "code"].unique()
# 新股/复牌首日可能 >25%，但池内都是老股，直接剔除更稳妥
print("adj-factor anomalies removed:", len(bad))
d = d[~d.code.isin(bad)]
pool = pool[~pool.code.isin(bad)]

d = d.merge(pool[["code", "group", "mv_rank"]], on="code")
d.drop(columns=["aret"]).to_parquet("panel.parquet")
pool.to_csv("pool.csv", index=False)
print(pool.group.value_counts(), d.shape, d.date.min(), d.date.max())
