"""大样本检验 + 改进试验（707 只研究股票池，腾讯日K）。

  python research/exp_large.py /home/claude/oos/tencent_features.parquet

区间：
- 2023-04 ~ 2023-12（数据从 2022-06 开始，前面留作指标预热）
- 2024-01 ~ 2026-11（主检验区间）
这批股票都不是管理员自选，缠论 33 / −21 是在自选 9 只上选的，所以这里是“股票外”的检验。

方案（都和同频随机做T对比；机动仓 25%；年降成本 = 25% × 每年各对价差之和）：
- 现行：缠论 33 / −21，止盈 2、止损 1.5 倍 ATR，一轮最长 15 天，双向，次日开盘成交
- 旧方案：缠论 60 / −40，止盈止损 2 / 2，最长 40 天，只做正T
- 趋势过滤：个股 20 日线在 60 日线上方且 60 日线向上时不开正T；反过来不开反T
- 尾盘成交：信号当天收盘价成交（近似 14:30 估算后尾盘集合竞价下单）
- 一轮最长 8 / 10 天
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
from engine2 import random_scores, run_pairs_x  # noqa: E402

PERIODS = {"2023": ("2023-04-03", "2023-12-29"), "2024-26": ("2024-01-02", "2026-11-26")}
SWING = 0.25


def build(f):
    f = f.sort_values(["code", "date"])
    out = {}
    for code, g in f.groupby("code", sort=False):
        g = g.reset_index(drop=True)
        c = g.aclose.to_numpy(float)
        ma20 = pd.Series(c).rolling(20).mean().to_numpy()
        ma60 = pd.Series(c).rolling(60).mean().to_numpy()
        ma60_up = ma60 > np.r_[np.full(10, np.nan), ma60[:-10]]
        up = (ma20 > ma60) & ma60_up
        dn = (ma20 < ma60) & ~ma60_up
        out[code] = {"o": g.aopen.to_numpy(float), "c": c, "atr": g.atr.fillna(0).to_numpy(float),
                     "can_sell": ~g.open_at_down.to_numpy(bool), "can_buy": ~g.open_at_up.to_numpy(bool),
                     "day": g.date.dt.strftime("%Y-%m-%d").to_numpy(),
                     "stamp": np.where(g.date.dt.strftime("%Y-%m-%d").to_numpy() < "2023-08-28", 0.001, 0.0005),
                     "up": np.nan_to_num(up, nan=0).astype(bool), "dn": np.nan_to_num(dn, nan=0).astype(bool),
                     "scores": {k: g["score_" + k].fillna(0).to_numpy(float) for k in ("chan", "composite", "chan2", "meanrev", "pattern")}}
    return out


def run(data, period, k, th, tp, sl, md, two_way=True, trend=False, fill_close=False, rnd=None, rng=None):
    a, b = PERIODS[period]
    tot, n, yrs, per_stock = 0.0, 0, 0.0, []
    for code, A in data.items():
        ii = np.flatnonzero((A["day"] >= a) & (A["day"] <= b))
        if len(ii) < 60:
            continue
        st, en = int(ii[0]), int(ii[-1]) + 1
        s = A["scores"][k]
        if rnd:
            s = random_scores(len(s), float((s >= th[0]).mean()), float((s <= th[1]).mean()) if two_way else 0.0, rng)
        ones = np.ones(len(s), bool)
        allow_s = ~A["up"] if trend else ones
        allow_l = (~A["dn"] if trend else ones) if two_way else np.zeros(len(s), bool)
        _, _, _, r, _ = run_pairs_x(A["o"], A["c"], A["atr"], s, A["can_sell"], A["can_buy"], A["stamp"],
                                    float(th[0]), float(th[1]), tp, sl, md, allow_s, allow_l, st, en, fill_close)
        y = (en - st) / 242
        tot += r.sum(); n += len(r); yrs += y
        per_stock.append(SWING * r.sum() / y * 100)
    ps = np.array(per_stock)
    return {"年降成本%": round(SWING * tot / yrs * 100, 2), "每只每年对数": round(n / yrs, 1),
            "个股为正占比": round(float((ps > 0).mean()), 3), "个股中位数%": round(float(np.median(ps)), 2)}


VARIANTS = [
    ("现行（缠论 33/−21，2/1.5，15 天，双向）", dict(k="chan", th=(33, -21), tp=2.0, sl=1.5, md=15)),
    ("旧方案（缠论 60/−40，2/2，40 天，单向）", dict(k="chan", th=(60, -40), tp=2.0, sl=2.0, md=40, two_way=False)),
    ("现行 + 趋势过滤", dict(k="chan", th=(33, -21), tp=2.0, sl=1.5, md=15, trend=True)),
    ("现行 + 尾盘成交", dict(k="chan", th=(33, -21), tp=2.0, sl=1.5, md=15, fill_close=True)),
    ("现行 + 趋势过滤 + 尾盘成交", dict(k="chan", th=(33, -21), tp=2.0, sl=1.5, md=15, trend=True, fill_close=True)),
    ("现行，一轮最长 10 天", dict(k="chan", th=(33, -21), tp=2.0, sl=1.5, md=10)),
    ("现行，一轮最长 8 天", dict(k="chan", th=(33, -21), tp=2.0, sl=1.5, md=8)),
    ("缠论 33/−47（上周五中间方案）", dict(k="chan", th=(33, -47), tp=2.0, sl=2.0, md=15)),
    ("量价 90/−60 双向 15 天", dict(k="composite", th=(90, -60), tp=2.0, sl=1.5, md=15)),
    ("背驰 50/−50 双向 15 天", dict(k="chan2", th=(50, -50), tp=2.0, sl=1.5, md=15)),
]


def main(path):
    f = pd.read_parquet(path)
    data = build(f)
    rng = np.random.default_rng(5)
    rows = []
    for name, kw in VARIANTS:
        for per in PERIODS:
            r = run(data, per, **kw)
            rr = [run(data, per, rnd=True, rng=rng, **kw)["年降成本%"] for _ in range(3)]
            rows.append({"方案": name, "区间": per, **r, "随机%": round(float(np.mean(rr)), 2),
                         "比随机": round(r["年降成本%"] - float(np.mean(rr)), 2)})
            print(rows[-1], flush=True)
    R = pd.DataFrame(rows)
    R.to_csv(Path(path).with_name("large_results.csv"), index=False)


if __name__ == "__main__":
    main(sys.argv[1])
