"""筹码分试验：筹码分布特征做T信号，并与缠论结合。

  python research/exp_chip.py

数据：
- 自选 9 只（/home/claude/w9/daily.parquet）：换手率 = 成交量 / 当前流通股本（腾讯行情 2026-11-30 取得；历史解禁会让早期换手率偏低）
- 全市场 2019-2023（/home/claude/data，真实换手率）：科创 / 创业 300 只、主板 300 只（随机，排除自选）
算法见 VARIANTS；相同出信号频率（3 档）下比较；双向做T，15 天，止盈 2 / 止损 1.5，次日开盘成交，机动仓 25%。
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
import indicators.core as C  # noqa: E402
from chip import chip_features  # noqa: E402
from engine2 import run_pairs  # noqa: E402
import exp_watch5 as W  # noqa: E402

FLOAT = {"301201.SZ": 108544304, "603613.SH": 718742313, "601020.SH": 819964698, "688228.SH": 67050178,
         "688230.SH": 117600000, "688622.SH": 70465521, "301577.SZ": 18841155, "301611.SZ": 146581068, "300666.SZ": 221443642}
FREQS = [(0.05, 0.15), (0.03, 0.10), (0.07, 0.20)]


def feats(bars, turn, avgp):
    g = C.base_features(bars)
    h, l, c = (g[k].to_numpy(float) for k in ("high", "low", "close"))
    atr = g.atr.fillna(0).to_numpy(float)
    win, cdev, conc, above, below = chip_features(h, l, c, avgp, turn, atr)
    v = g.amount.to_numpy(float)
    vr = v / pd.Series(v).rolling(20).mean().to_numpy()
    ret1 = (c - np.r_[np.nan, c[:-1]]) / np.where(atr > 0, atr, np.nan)
    F = {"g": g, "atr": atr, "win": np.nan_to_num(win, nan=0.5), "cdev": np.nan_to_num(cdev), "conc": conc,
         "vr": np.nan_to_num(vr, nan=1.0), "ret1": np.nan_to_num(ret1),
         "pos60": g.pos60.fillna(0.5).to_numpy(), "T_chan": g.T_chan.to_numpy(float), "B_chan": g.B_chan.to_numpy(float),
         "T_k23": g.T_chan_k23.to_numpy(float), "B_k23": g.B_chan_k23.to_numpy(float),
         "chan_v2": pd.Series(C.score_chan(g)).fillna(0).to_numpy()}
    return F


def decay(x):
    y = x.copy()
    y[1:] = np.maximum(y[1:], 0.6 * x[:-1]); y[2:] = np.maximum(y[2:], 0.3 * x[:-2])
    return y


def chan_with(F, loc):
    hi, lo = loc
    t = decay(F["T_chan"]) * hi + decay(F["T_chan"] * 0.3 * F["T_k23"])
    b = decay(F["B_chan"]) * lo + decay(F["B_chan"] * 0.3 * F["B_k23"])
    return np.clip(100 * (t - b), -100, 100)


def v_chan_v2(F):
    return F["chan_v2"]


def v_chan_winner(F):
    w = F["win"]
    return chan_with(F, (np.clip((w - 0.5) * 2, 0, 1), np.clip((0.5 - w) * 2, 0, 1)))


def v_chan_mix(F):
    w, p = F["win"], F["pos60"]
    hi = 0.5 * np.clip((w - 0.5) * 2, 0, 1) + 0.5 * np.clip((p - 0.5) * 2, 0, 1)
    lo = 0.5 * np.clip((0.5 - w) * 2, 0, 1) + 0.5 * np.clip((0.5 - p) * 2, 0, 1)
    return chan_with(F, (hi, lo))


def v_chan_costdev(F):
    d = F["cdev"]
    return chan_with(F, (np.clip(d / 4, 0, 1), np.clip(-d / 4, 0, 1)))


def v_chip(F):
    """纯筹码：获利盘偏离 0.5 × 0.6 + 偏离平均成本 × 0.4，−100 ~ 100。"""
    return 100 * (0.6 * (F["win"] - 0.5) * 2 + 0.4 * np.clip(F["cdev"] / 4, -1, 1))


def v_chip_vol(F):
    """纯筹码 + 量能：看顶要放量（量比 ≥ 1.3）或放量滞涨，看底要缩量（量比 ≤ 0.7）。"""
    s = v_chip(F)
    top_ok = (F["vr"] >= 1.3)
    bot_ok = (F["vr"] <= 0.7)
    return np.where(s > 0, np.where(top_ok, s, 0.0), np.where(bot_ok, s, 0.0))


def v_chip_stall(F):
    """筹码高位放量滞涨看顶（量比 ≥ 1.5 且当天涨幅 < 0.5 ATR），低位地量看底（量比 ≤ 0.6）。"""
    s = v_chip(F)
    top_ok = (F["vr"] >= 1.5) & (F["ret1"] < 0.5)
    bot_ok = F["vr"] <= 0.6
    return np.where(s > 0, np.where(top_ok, s, 0.0), np.where(bot_ok, s, 0.0))


VARIANTS = {"缠论 v2（线上，对照）": v_chan_v2, "缠论分型 × 获利盘位置": v_chan_winner, "缠论分型 × 区间位置/获利盘各半": v_chan_mix,
            "缠论分型 × 偏离平均成本": v_chan_costdev, "纯筹码分": v_chip, "纯筹码分 + 放量看顶/缩量看底": v_chip_vol,
            "纯筹码分 + 放量滞涨看顶/地量看底": v_chip_stall, "量价分（线上，对照）": None}


def watch_data():
    """自选 10 只：baostock 前复权日K + 真实换手率。开盘涨跌停按前复权价相对前收的涨跌幅判断（除权日会有小偏差）。"""
    d = pd.read_parquet("/home/claude/w10/bao_daily.parquet")
    d = d[(d.tradestatus == "1") & (d.volume > 0) & (d.date < "2026-11-27")].sort_values(["code", "date"])
    first5 = set(pd.read_csv(ROOT / "research/data/watch5.csv").code)
    out = {}
    for code, g in d.groupby("code"):
        g = g.reset_index(drop=True)
        bars = g[["date", "open", "high", "low", "close", "amount"]].copy()
        avgp = (g.amount / g.volume).to_numpy(float)
        # 前复权均价：成交额/成交量是不复权均价，按当天 前复权收盘 / 不复权收盘 ≈ 1 处理会有偏差，改用 (o+h+l+c)/4
        avgp = ((g.open + g.high + g.low + g.close) / 4).to_numpy(float)
        F = feats(bars, (g.turn / 100).to_numpy(float), avgp)
        day = g.date.to_numpy()
        pc = g.close.shift(1).to_numpy()
        pct = 0.2 if code[:3] in ("688", "300", "301") else 0.1
        ro = g.open.to_numpy() / pc - 1
        A = {"o": g.open.to_numpy(float), "c": g.close.to_numpy(float), "atr": F["atr"],
             "can_sell": ~(ro <= -pct + 0.003), "can_buy": ~(ro >= pct - 0.003),
             "stamp": np.where(day < "2023-08-28", 0.001, 0.0005), "day": day, "first_ok": day[min(60, len(day) - 1)], "F": F,
             "composite": pd.Series(C.score_composite(F["g"])).fillna(0).to_numpy(),
             "group": "first5" if code in first5 else "new5"}
        out[code] = A
    return out


def market_data(n=300, seed=4):
    d = pd.concat([pd.read_parquet(f"/home/claude/data/daily_{y}.parquet") for y in range(2018, 2024)], ignore_index=True)
    d["date"] = pd.to_datetime(d.date).dt.strftime("%Y-%m-%d")
    cnt = d.groupby("code").date.count()
    codes = [c for c in cnt[cnt >= 900].index if c not in FLOAT]
    rng = np.random.default_rng(seed)
    gem = [c for c in codes if c[:3] in ("688", "300", "301")]
    main = [c for c in codes if c[:3] not in ("688", "300", "301")]
    pick = {"科创创业": list(rng.choice(gem, min(n, len(gem)), replace=False)), "主板": list(rng.choice(main, min(n, len(main)), replace=False))}
    out = {k: {} for k in pick}
    sub = d[d.code.isin(pick["科创创业"] + pick["主板"])]
    for code, g in sub.groupby("code"):
        g = g.sort_values("date").reset_index(drop=True)
        adj = g.adj_factor.astype(float)
        bars = pd.DataFrame({"date": g.date, "open": g.open * adj, "high": g.high * adj, "low": g.low * adj,
                             "close": g.close * adj, "amount": g.amount.astype(float)})
        F = feats(bars, (g.turnover.astype(float) / 100).to_numpy(), (g.vwap * adj).to_numpy(float))
        day = g.date.to_numpy()
        A = {"o": bars.open.to_numpy(float), "c": bars.close.to_numpy(float), "atr": F["atr"],
             "can_sell": ~(g.open <= g.down_limit + 0.001).to_numpy(), "can_buy": ~(g.open >= g.up_limit - 0.001).to_numpy(),
             "stamp": np.where(day < "2023-08-28", 0.001, 0.0005), "day": day, "first_ok": day[min(250, len(day) - 1)], "F": F,
             "composite": pd.Series(C.score_composite(F["g"])).fillna(0).to_numpy()}
        out["科创创业" if code in pick["科创创业"] else "主板"][code] = A
    return out


def evaluate_rand(stocks, a, b, sc, th, rng, reps=5):
    from engine2 import random_scores
    tot, yrs = 0.0, 0.0
    for code, A in stocks.items():
        ii = np.flatnonzero((A["day"] >= max(a, A["first_ok"])) & (A["day"] <= b))
        if len(ii) < 40:
            continue
        st, en = int(ii[0]), int(ii[-1]) + 1
        s = sc[code]
        ph, pl = float((s >= th[0]).mean()), float((s <= th[1]).mean())
        for _ in range(reps):
            _, _, _, r, _ = run_pairs(A["o"], A["c"], A["atr"], random_scores(len(s), ph, pl, rng), A["can_sell"], A["can_buy"],
                                      A["stamp"], th[0], th[1], 2.0, 1.5, 15, True, True, st, en)
            tot += r.sum() / reps
        yrs += (en - st) / 242
    return 0.25 * tot / yrs * 100 if yrs else np.nan


def evaluate(stocks, a, b, sc, th):
    tot, yrs, n = 0.0, 0.0, 0
    for code, A in stocks.items():
        ii = np.flatnonzero((A["day"] >= max(a, A["first_ok"])) & (A["day"] <= b))
        if len(ii) < 40:
            continue
        st, en = int(ii[0]), int(ii[-1]) + 1
        _, _, _, r, _ = run_pairs(A["o"], A["c"], A["atr"], sc[code], A["can_sell"], A["can_buy"], A["stamp"],
                                  th[0], th[1], 2.0, 1.5, 15, True, True, st, en)
        tot += r.sum(); n += len(r); yrs += (en - st) / 242
    return (0.25 * tot / yrs * 100 if yrs else np.nan), (n / yrs if yrs else np.nan)


def thq(scores, stocks, a, b, qt, qb):
    v = np.concatenate([scores[c][(A["day"] >= max(a, A["first_ok"])) & (A["day"] <= b)] for c, A in stocks.items()])
    nz = v[v != 0] if (v != 0).mean() < 0.5 else v
    return max(float(np.quantile(nz, 1 - qt)), 1e-6), min(float(np.quantile(nz, qb)), -1e-6)


def main():
    watch = watch_data()
    mk = market_data()
    print("数据就绪", len(watch), {k: len(v) for k, v in mk.items()}, flush=True)
    f5 = {c: A for c, A in watch.items() if A["group"] == "first5"}
    n4 = {c: A for c, A in watch.items() if A["group"] == "new5"}
    rows = []
    for name, fn in VARIANTS.items():
        get = (lambda A: A["composite"]) if fn is None else (lambda A, fn=fn: fn(A["F"]))
        sw = {c: get(A) for c, A in watch.items()}
        sm = {k: {c: get(A) for c, A in v.items()} for k, v in mk.items()}
        for qt, qb in FREQS:
            th = thq(sw, f5, "2020-07-01", "2023-12-31", qt, qb)
            row = {"算法": name, "频率": f"{int(qt * 100)}%/{int(qb * 100)}%"}
            rng = np.random.default_rng(8)
            for col, stocks, a, b in (("选参", f5, "2020-07-01", "2023-12-31"), ("验证A", f5, "2024-01-02", "2026-11-26"),
                                      ("验证B", n4, "2000-01-01", "2026-11-26")):
                row[col], nn = evaluate(stocks, a, b, sw, th)
                row[col + "比随机"] = row[col] - evaluate_rand(stocks, a, b, sw, th, rng)
                if col == "验证A":
                    row["对数"] = nn
            for k, stocks in mk.items():
                thm = thq(sm[k], stocks, "2019-01-01", "2020-12-31", qt, qb)      # 各自用 2019-20 定同频率阈值
                for per, a, b in (("19-20", "2019-01-01", "2020-12-31"), ("21-23", "2021-01-01", "2023-12-29")):
                    row[f"{k}{per}"], _ = evaluate(stocks, a, b, sm[k], thm)
                    row[f"{k}{per}比随机"] = row[f"{k}{per}"] - evaluate_rand(stocks, a, b, sm[k], thm, rng, reps=2)
            rows.append({k: (round(v, 2) if isinstance(v, float) else v) for k, v in row.items()})
            print(rows[-1], flush=True)
    pd.DataFrame(rows).to_csv("/home/claude/w10/chip_results.csv", index=False)


if __name__ == "__main__":
    main()
