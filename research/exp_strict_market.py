"""严格版缠论 · 全市场日K笔级别检验（2016-07 ~ 2023-12，随机 1500 只，排除 ST），与同样股票上的缠论 v2 对比。

  python research/exp_strict_market.py
"""
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
import indicators.core as C  # noqa: E402
import exp_strict as E  # noqa: E402
from engine2 import run_pairs  # noqa: E402

START = "2016-07-01"


def one(args):
    code, g = args
    g = g.sort_values("date").reset_index(drop=True)
    g["date"] = g.date.astype(str)
    if len(g) < 400:
        return None
    af = g.adj_factor.to_numpy(float)
    bars = pd.DataFrame({"date": g.date, "day": g.date, "open": g.open * af, "high": g.high * af, "low": g.low * af,
                         "close": g.close * af, "amount": g.amount})
    A = E.prep(bars, code, "bi", 1, (g.close * af).shift(1).to_numpy())
    A["group"] = "mkt"
    A["can_sell"] = A["can_sell"] & ~(g.open <= g.down_limit + 0.001).to_numpy()
    A["can_buy"] = A["can_buy"] & ~(g.open >= g.up_limit - 0.001).to_numpy()
    A["is_st"] = g.is_st.to_numpy()
    f = C.base_features(bars[["date", "open", "high", "low", "close", "amount"]])
    A["v2"] = pd.Series(C.score_chan(f)).fillna(0).to_numpy().copy()
    A["v2"][A["is_st"] == 1] = 0
    for i in [i for i in A["ev"] if A["is_st"][i] == 1]:
        del A["ev"][i]
    out = {}
    D = {code: A}
    for mode in ("原著出场", "线上出场"):
        for cname, cls in E.CLASSES.items():
            out[(mode, cname)] = E.evaluate(D, None, START, "2023-12-29", cls, mode, reps=5, seed=hash(code) % 1000)
    # 缠论 v2
    ii = np.flatnonzero((A["day"] >= max(START, A["first_ok"])) & (A["day"] <= "2023-12-29"))
    if len(ii) > 30:
        st, en = int(ii[0]), int(ii[-1]) + 1
        r = run_pairs(A["o"], A["c"], A["atr"], A["v2"], A["can_sell"], A["can_buy"], A["stamp"], 40, -40, 2.0, 1.5, 15,
                      True, True, st, en)[3]
        yrs = len(np.unique(A["day"][st:en])) / 242
        out[("线上（日K缠论 v2）", "缠论 v2")] = {"年降成本": 0.25 * r.sum() / yrs * 100, "比随机": np.nan, "对/年": len(r) / yrs,
                                            "胜率%": float((r > 0).mean() * 100) if len(r) else np.nan}
    return out


def main(n=1500, seed=21):
    cols = ["date", "code", "open", "high", "low", "close", "amount", "adj_factor", "up_limit", "down_limit", "is_st"]
    d = pd.concat([pd.read_parquet(f"/home/claude/data/daily_{y}.parquet", columns=cols) for y in range(2015, 2024)])
    codes = d.code.unique()
    rng = np.random.default_rng(seed); pick = set(rng.choice(codes, min(n, len(codes)), replace=False))
    groups = [(c, g) for c, g in d[d.code.isin(pick)].groupby("code")]
    agg = {}
    with Pool(2) as pool:
        for k, res in enumerate(pool.imap_unordered(one, groups, chunksize=10)):
            if not res:
                continue
            for key, r in res.items():
                if r is not None:
                    agg.setdefault(key, []).append(r)
            if k % 200 == 0:
                print(k, flush=True)
    rows = []
    for key, W in agg.items():
        rows.append({"出场": key[0], "买卖点": key[1], "每只年降成本均值": round(np.mean([w["年降成本"] for w in W]), 2),
                     "比随机": round(np.nanmean([w["比随机"] for w in W]), 2) if key[1] != "缠论 v2" else None,
                     "对/年": round(np.mean([w["对/年"] for w in W]), 1), "胜率%": round(np.nanmean([w["胜率%"] for w in W]), 0),
                     "股票数": len(W)})
    R = pd.DataFrame(rows)
    pd.set_option("display.width", 220)
    print(R.to_string(index=False))
    R.to_csv("/home/claude/w10/strict_market.csv", index=False)


if __name__ == "__main__":
    main()
