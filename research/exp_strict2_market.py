"""严格版缠论第二轮 · 全市场日K笔级别：一类 / 类一买卖点加原著背驰辅助条件（0 轴、回拉 0 轴、柱子变短）。
随机 1500 只，2016-07~2023-12，排除 ST。  python research/exp_strict2_market.py
"""
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
import exp_strict as E  # noqa: E402
import exp_strict2 as E2  # noqa: E402

START, END = "2016-07-01", "2023-12-29"
FILT = {k: v for k, v in E2.FILTERS.items() if k not in ("次级别笔背驰",)}
FILT["全部条件"] = ["below0", "zero_pull", "bar_peak"]


def one(args):
    code, g = args
    g = g.sort_values("date").reset_index(drop=True)
    g["date"] = g.date.astype(str)
    if len(g) < 400:
        return None
    af = g.adj_factor.to_numpy(float)
    bars = pd.DataFrame({"date": g.date, "day": g.date, "open": g.open * af, "high": g.high * af, "low": g.low * af, "close": g.close * af})
    A = E.prep(bars, code, "bi", 1, (g.close * af).shift(1).to_numpy())
    A["group"] = "mkt"
    A["can_sell"] = A["can_sell"] & ~(g.open <= g.down_limit + 0.001).to_numpy()
    A["can_buy"] = A["can_buy"] & ~(g.open >= g.up_limit - 0.001).to_numpy()
    st_ = g.is_st.to_numpy()
    A["events"] = [e for e in A["events"] if st_[e[0]] == 0]
    out = {}
    for codes, cname in (((1, 4), "一类+类一"), ((1,), "一类")):
        for fname, need in FILT.items():
            om = {code: E2.class1_openers(A, need, codes)}
            r = E2.run({code: A}, om, None, START, END, reps=5, seed=abs(hash(code)) % 997)
            if r:
                out[(cname, fname)] = r
    return out


def main(n=1500, seed=21):
    cols = ["date", "code", "open", "high", "low", "close", "adj_factor", "up_limit", "down_limit", "is_st"]
    d = pd.concat([pd.read_parquet(f"/home/claude/data/daily_{y}.parquet", columns=cols) for y in range(2015, 2024)])
    codes = d.code.unique()
    rng = np.random.default_rng(seed); pick = set(rng.choice(codes, min(n, len(codes)), replace=False))
    agg = {}
    with Pool(2) as pool:
        for res in pool.imap_unordered(one, [(c, g) for c, g in d[d.code.isin(pick)].groupby("code")], chunksize=10):
            for k, r in (res or {}).items():
                agg.setdefault(k, []).append(r)
    rows = [{"买卖点": k[0], "条件": k[1], "每只年降成本均值": round(np.mean([r["年降成本"] for r in W]), 3),
             "比随机": round(np.mean([r["比随机"] for r in W]), 3), "每只每年笔数": round(np.mean([r["对/年"] for r in W]), 2),
             "笔数合计": sum(r["笔数"] for r in W),
             "胜率%": round(sum(r["胜率%"] * r["笔数"] for r in W) / max(1, sum(r["笔数"] for r in W)))} for k, W in agg.items()]
    R = pd.DataFrame(rows); pd.set_option("display.width", 200); print(R.to_string(index=False))
    R.to_csv("/home/claude/w10/strict2_market.csv", index=False)


if __name__ == "__main__":
    main()
