"""阈值全组合回测（管理员自选股，日K，双向做T，一轮最长 15 个交易日）。

  python research/exp_grid.py 数据目录（含 daily.parquet）

为了避免“在同一份数据上挑出运气最好的组合”，分三组数据：
- 选参：最早的 5 只自选，2020-07 ~ 2023-12
- 验证 A：同 5 只，2024-01 ~ 2026-11（时间外）
- 验证 B：后加入自选的 4 只，上市 60 个交易日后 ~ 2026-11（股票外，选参时没见过）
网格：每个指标的卖出阈值、底部阈值各按“选参数据里分数最高 / 最低的 q%”取 11 档；止盈、止损 ATR 倍数各 6 档。
"""
import itertools
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
from indicators import INDICATORS, THRESHOLDS  # noqa: E402
from engine2 import run_pairs  # noqa: E402
import exp_watch5 as W  # noqa: E402

MAX_DAYS = 15
SWING = 0.25
QS = [0.01, 0.02, 0.03, 0.05, 0.07, 0.10, 0.12, 0.15, 0.20, 0.25, 0.30]
ATRS = [1.0, 1.5, 2.0, 2.5, 3.0, 4.0]
SETS = {"选参": ("first5", "2020-07-01", "2023-12-31"), "验证A": ("first5", "2024-01-02", "2026-11-26"),
        "验证B": ("new4", "2000-01-01", "2026-11-26")}


def windows(data, group, a, b):
    out = []
    for code, A in data.items():
        if (code in FIRST5) != (group == "first5"):
            continue
        day = A["day"]
        ii = np.flatnonzero((day >= max(a, A["first_ok"])) & (day <= b))
        if len(ii) >= 60:
            out.append((A, int(ii[0]), int(ii[-1]) + 1))
    return out


def run_set(win, k, s_th, b_th, tp, sl):
    rets, yrs = [], 0.0
    for A, st, en in win:
        _, _, _, r, _ = run_pairs(A["o"], A["c"], A["atr"], A["scores"][k], A["can_sell"], A["can_buy"], A["stamp"],
                                  s_th, b_th, tp, sl, MAX_DAYS, True, True, st, en)
        rets.append(r); yrs += (en - st) / 242
    r = np.concatenate(rets) if rets else np.zeros(0)
    return {"年降成本%": SWING * r.sum() / yrs * 100 if yrs else np.nan, "每只每年对数": len(r) / yrs if yrs else np.nan,
            "胜率": float((r > 0).mean()) if len(r) else np.nan}


def main(d):
    global FIRST5
    FIRST5 = set(pd.read_csv(ROOT / "research/data/watch5.csv").code)
    daily = W.prep_daily(pd.read_parquet(Path(d) / "daily.parquet"))
    prev = {c: dict(zip(g.date, g.rclose.shift(1))) for c, g in daily.groupby("code")}
    data = {c: W.arrays(g, prev[c]) for c, g in daily.groupby("code")}
    wins = {name: windows(data, *spec) for name, spec in SETS.items()}
    rows = []
    for k in INDICATORS:
        sel = np.concatenate([A["scores"][k][st:en] for A, st, en in wins["选参"]])
        nz = sel[sel != 0] if (sel != 0).mean() < 0.5 else sel
        his = {q: float(np.quantile(nz, 1 - q)) for q in QS}
        los = {q: float(np.quantile(nz, q)) for q in QS}
        for (qi, qs), (qj, qb), tp, sl in itertools.product(enumerate(QS), enumerate(QS), ATRS, ATRS):
            s_th, b_th = max(his[qs], 1e-6), min(los[qb], -1e-6)
            row = {"指标": k, "顶部档": qi, "底部档": qj, "顶部q": qs, "底部q": qb, "卖出阈值": round(s_th, 1),
                   "底部阈值": round(b_th, 1), "止盈ATR": tp, "止损ATR": sl}
            for name, w in wins.items():
                for m, v in run_set(w, k, s_th, b_th, tp, sl).items():
                    row[f"{name}{m}"] = v
            rows.append(row)
        print(k, "完成", flush=True)
    R = pd.DataFrame(rows)
    # 稳健度：同一指标、同止盈止损下，相邻阈值档（上下左右 + 自己）的选参成绩平均
    R["选参邻域均值"] = np.nan
    for (k, tp, sl), g in R.groupby(["指标", "止盈ATR", "止损ATR"]):
        piv = g.pivot(index="顶部档", columns="底部档", values="选参年降成本%")
        sm = piv.copy()
        for i in piv.index:
            for j in piv.columns:
                vals = [piv.loc[a, b] for a in (i - 1, i, i + 1) for b in (j - 1, j, j + 1) if a in piv.index and b in piv.columns]
                sm.loc[i, j] = np.nanmean(vals)
        for idx, r in g.iterrows():
            R.at[idx, "选参邻域均值"] = sm.loc[r["顶部档"], r["底部档"]]
    R.to_parquet(Path(d) / "grid.parquet")
    print("组合数", len(R))


if __name__ == "__main__":
    main(sys.argv[1])
