"""管理员自选 5 只股票：日K / 60 分钟 / 120 分钟，单向（只做正T）vs 双向（正T + 反T），各指标对比同频随机。

  python research/exp_watch5.py 数据目录（含 daily.parquet、minute60.parquet）

时间切分：前段（上市 ~ 2023-12-31）用来看/选参数，后段（2024-01-02 ~ 2026-11-26）只用来验证。
只有 5 只股票、其中 3 只 2020 年后上市，样本很小，结论只对这 5 只有参考意义。
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "research"))
from indicators import INDICATORS, THRESHOLDS, compute_all  # noqa: E402
from engine2 import run_pairs, summarize, random_scores  # noqa: E402

END = "2026-11-27"          # 不含当天（下载时是盘中实时 K 线）
PERIODS = {"前段": ("2020-07-01", "2023-12-31"), "后段": ("2024-01-02", "2026-11-26")}
MAX_DAYS = 10               # 一轮最长 2 周（用户要求）
SWING = 0.25                # 机动仓：持仓的 25%（例如 10 万股里拿 2.5 万股反复做）
QUANTS = [0.02, 0.05, 0.10, 0.15, 0.20]   # 灵敏度：分数最高 / 最低的这个比例的 K 线算看顶 / 看底
BARS_PER_DAY = {"日K": 1, "120分钟": 2, "60分钟": 4}
NAMES = dict(pd.read_csv(ROOT / "research/data/watch5.csv")[["code", "name"]].values)


def limit_pct(code):
    return 0.20 if code.startswith(("688", "300", "301")) else 0.10


def prep_daily(d):
    d = d[d.date < END].sort_values(["code", "date"]).copy()
    d["amount"] = d.vol * 100 * (d.open + d.high + d.low + d.close) / 4
    d["day"] = d.date
    return d


def prep_minute(m):
    m = m[(m.dt < END) & (m.open > 0) & (m.close > 0) & (m.vol > 0)].dropna(subset=["open", "close"]).sort_values(["code", "dt"]).copy()   # 去掉停牌时段
    m["date"], m["day"] = m.dt, m.dt.str[:10]
    m["factor"] = m.rclose / m.close                     # 不复权 / 前复权，用来还原不复权开盘价
    m["ropen"] = m.open * m.factor
    return m


def to_120(m):
    m = m.copy()
    m["half"] = np.where(m.dt.str[11:13].astype(int) <= 12, "11:30", "15:00")
    g = m.groupby(["code", "day", "half"], sort=True)
    out = g.agg(open=("open", "first"), high=("high", "max"), low=("low", "min"), close=("close", "last"),
                vol=("vol", "sum"), amount=("amount", "sum"), rclose=("rclose", "last"), ropen=("ropen", "first")).reset_index()
    out["date"] = out.day + " " + out.half
    out["dt"] = out.date
    return out


def arrays(g, daily_raw_close):
    """一只股票一个周期的数组：分数、ATR、能否成交、印花税。daily_raw_close: {日期: 前一交易日不复权收盘}"""
    g = g.reset_index(drop=True)
    sc = compute_all(g[["date", "open", "high", "low", "close", "amount"]])
    pc = g.close.shift(1)
    tr = pd.concat([g.high - g.low, (g.high - pc).abs(), (g.low - pc).abs()], axis=1).max(axis=1)
    atr = tr.rolling(20, min_periods=20).mean().fillna(0).to_numpy()
    pct = limit_pct(g.code.iloc[0])
    prev = g.day.map(daily_raw_close).to_numpy(float)
    ro = g.ropen.to_numpy(float)
    up = np.round(prev * (1 + pct), 2); dn = np.round(prev * (1 - pct), 2)
    can_sell = ~(ro <= dn + 0.005)          # 跌停开盘卖不出（保守：这里只拦跌停；涨停时卖出是可以的）
    can_buy = ~(ro >= up - 0.005)           # 涨停开盘买不进
    can_sell = np.where(np.isnan(prev), True, can_sell); can_buy = np.where(np.isnan(prev), True, can_buy)
    stamp = np.where(g.day.to_numpy() < "2023-08-28", 0.001, 0.0005)
    days = pd.Series(g.day.unique())
    first_ok = days.iloc[min(60, len(days) - 1)]           # 上市后前 60 个交易日不做（新股波动失真）
    return {"first_ok": first_ok, "o": g.open.to_numpy(float), "c": g.close.to_numpy(float), "atr": atr, "can_sell": can_sell, "can_buy": can_buy,
            "stamp": stamp, "day": g.day.to_numpy(), "scores": {k: sc["score_" + k].fillna(0).to_numpy(float) for k in INDICATORS}}


def run(A, score, th, bpd, a, b, allow_long, tp=2.0, sl=2.0, max_days=MAX_DAYS):
    day = A["day"]
    ii = np.flatnonzero((day >= max(a, A["first_ok"])) & (day <= b))
    if len(ii) < 30:
        return None
    st, en = int(ii[0]), int(ii[-1]) + 1
    k, op, cl, r, rs = run_pairs(A["o"], A["c"], A["atr"], score, A["can_sell"], A["can_buy"], A["stamp"],
                                 float(th[0]), float(th[1]), tp, sl, int(max_days * bpd), True, allow_long, st, en)
    years = (en - st) / bpd / 242
    return k, r, years, op, cl, rs


def thresholds_by_quantile(data, k, q):
    """前段里分数最高 q 比例的值作卖出阈值、最低 q 比例的值作底部阈值（5 只合在一起算）。"""
    a, b = PERIODS["前段"]
    v = np.concatenate([A["scores"][k][(A["day"] >= max(a, A["first_ok"])) & (A["day"] <= b)] for A in data.values()])
    v = v[v != 0] if (v != 0).mean() < 0.5 else v          # 大部分是 0 的指标（缠论/形态/背驰）按非零值算
    if len(v) == 0:
        return None
    hi, lo = float(np.quantile(v, 1 - q)), float(np.quantile(v, q))
    return (max(hi, 1e-6), min(lo, -1e-6))


def evaluate_one(data, tf, k, th, allow_long, per, rng, seeds):
    bpd = BARS_PER_DAY[tf]
    a, b = PERIODS[per]
    ks, rs, yrs, rnd = [], [], 0.0, 0.0
    for code, A in data.items():
        x = run(A, A["scores"][k], th, bpd, a, b, allow_long)
        if x is None:
            continue
        ks.append(x[0]); rs.append(x[1]); yrs += x[2]
        s = A["scores"][k]
        p_hi, p_lo = float((s >= th[0]).mean()), float((s <= th[1]).mean())
        for _ in range(seeds):
            rnd += run(A, random_scores(len(s), p_hi, p_lo, rng), th, bpd, a, b, allow_long)[1].sum() / seeds
    if not ks or yrs == 0:
        return None
    kk, rr = np.concatenate(ks), np.concatenate(rs)
    sm = summarize(kk, rr, yrs, SWING)
    return {"每只每年对数": round(len(rr) / yrs, 1), "胜率": sm["全部"]["胜率"], "平均每对%": sm["全部"]["平均每对%"],
            "年降成本%": sm["全部"]["年化贡献%"], "随机年降成本%": round(rnd * SWING / yrs * 100, 2),
            "正T对数": sm["正T"]["对数"], "正T平均%": sm["正T"]["平均每对%"], "反T对数": sm["反T"]["对数"], "反T平均%": sm["反T"]["平均每对%"]}


def evaluate(data, tf, seeds=10):
    rng = np.random.default_rng(11)
    rows = []
    for k in INDICATORS:
        cands = [("线上阈值", THRESHOLDS[k])] + [(f"前后各{int(q * 100)}%", thresholds_by_quantile(data, k, q)) for q in QUANTS]
        for tname, th in cands:
            if th is None:
                continue
            for mode, allow_long in (("单向", False), ("双向", True)):
                for per in PERIODS:
                    r = evaluate_one(data, tf, k, th, allow_long, per, rng, seeds)
                    if r:
                        rows.append({"周期": tf, "指标": INDICATORS[k][0], "灵敏度": tname, "阈值": f"{th[0]:.1f}/{th[1]:.1f}",
                                     "方式": mode, "区间": per, **r})
    return pd.DataFrame(rows)


def per_stock(data, tf, k, th, allow_long=True):
    bpd = BARS_PER_DAY[tf]
    rows = []
    for code, A in data.items():
        for per, (a, b) in PERIODS.items():
            x = run(A, A["scores"][k], th, bpd, a, b, allow_long)
            if x is None:
                continue
            sm = summarize(x[0], x[1], x[2], SWING)["全部"]
            rows.append({"股票": NAMES.get(code, code), "区间": per, "年数": round(x[2], 1), **sm})
    return pd.DataFrame(rows)


def main(d):
    d = Path(d)
    daily = prep_daily(pd.read_parquet(d / "daily.parquet"))
    prev_close = {c: dict(zip(g.date, g.rclose.shift(1))) for c, g in daily.groupby("code")}
    sets = {"日K": {c: arrays(g, prev_close[c]) for c, g in daily.groupby("code")}}
    m = prep_minute(pd.read_parquet(d / "minute60.parquet"))
    sets["120分钟"] = {c: arrays(g, prev_close[c]) for c, g in to_120(m).groupby("code")}
    sets["60分钟"] = {c: arrays(g, prev_close[c]) for c, g in m.groupby("code")}
    R = pd.concat([evaluate(data, tf) for tf, data in sets.items()], ignore_index=True)
    R.to_csv(d / "watch5_results.csv", index=False)
    import pickle
    pickle.dump(sets, open(d / "watch5_sets.pkl", "wb"))
    print("完成", len(R))


if __name__ == "__main__":
    main(sys.argv[1])
