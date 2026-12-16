"""量价因子选股研究（2026-12-16，用户：研究下量化量价类的策略）。

股票池（每个调仓日）：全 A（无北交所），非 ST，上市满 120 个交易日，近 20 日日均成交额 ≥ 3000 万，当天有成交。
调仓：每 5 个交易日一次。第 t 天收盘算因子，t+1 开盘买，下一次调仓日的次日开盘卖（持有 5 天）。
t+1 开盘涨停的买不到，剔除；卖出日开盘跌停按开盘价记（偏乐观，少见）。
因子（越大越好的方向由数据定，下表给出 IC 符号）：
  REV5 / REV20   近 5 / 20 日涨幅（反转）           MOM    第 120 到第 20 天前的涨幅（剔除最近一个月的动量）
  TURN20         20 日平均换手                       VOL20  20 日日收益波动
  ILLIQ          20 日平均 |日收益| / 成交额（非流动性）
  MAX20          20 日里最大单日涨幅（彩票效应）     AMP20  20 日平均振幅 (高-低)/收
  CPV20          20 日收盘价和换手的相关系数（量价相关）
  TSTD20         20 日换手标准差                     ABNT   5 日均换手 / 60 日均换手（异常换手）
  SIZE           对数流通市值
评价：每期 RankIC（因子和未来 5 日收益的秩相关），IC 均值 / ICIR / 为正比例；五分组相对股票池等权的超额（年化）；
前后两段（2015-2020 / 2021-2026）分开。
  在 research 目录下：python exp_pv.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exp_hot as H  # noqa: E402
import exp_dbl3 as D3  # noqa: E402

LOC, FET = "/home/claude/data", "/home/claude/hot_p"
OUT = Path("/home/claude/pv"); OUT.mkdir(exist_ok=True)
STEP = 5


def rank_rows(a):
    """逐行百分位秩（NaN 保留）。"""
    df = pd.DataFrame(a)
    return df.rank(axis=1, pct=True).to_numpy()


def load():
    W = H.load_panel(LOC, FET)
    dates, syms = W["close"].index, W["close"].columns
    _, fc = D3.raw_panel(LOC, FET, dates, syms)
    return W, fc


def factors(W, fc):
    C, O, Hh, L = W["close"], W["open"], W["high"], W["low"]
    to, amt = W["to"], W["amt"]
    r1 = C / C.shift(1) - 1
    f = {}
    f["REV5"] = C / C.shift(5) - 1
    f["REV20"] = C / C.shift(20) - 1
    f["MOM"] = C.shift(20) / C.shift(120) - 1
    f["TURN20"] = to.rolling(20, min_periods=15).mean()
    f["VOL20"] = r1.rolling(20, min_periods=15).std()
    f["ILLIQ"] = (r1.abs() / amt.replace(0, np.nan)).rolling(20, min_periods=15).mean() * 1e8
    f["MAX20"] = r1.rolling(20, min_periods=15).max()
    f["AMP20"] = ((Hh - L) / C.shift(1)).rolling(20, min_periods=15).mean()
    mx, my = C.rolling(20).mean(), to.rolling(20).mean()
    cov = (C * to).rolling(20).mean() - mx * my
    f["CPV20"] = cov / (C.rolling(20).std(ddof=0) * to.rolling(20).std(ddof=0))
    f["TSTD20"] = to.rolling(20, min_periods=15).std()
    f["ABNT"] = to.rolling(5).mean() / to.rolling(60, min_periods=40).mean()
    f["SIZE"] = np.log(fc)
    return {k: v.replace([np.inf, -np.inf], np.nan).to_numpy() for k, v in f.items()}


def universe(W):
    C = W["close"].to_numpy()
    age = np.isfinite(C).cumsum(axis=0)
    amt20 = W["amt"].rolling(20, min_periods=15).mean().to_numpy()
    return (~W["st"].to_numpy()) & (age >= 120) & (amt20 >= 3e7) & np.isfinite(C) & (W["amt"].to_numpy() > 0)


def main():
    W, fc = load()
    dates = np.array(W["close"].index)
    O = W["open"].to_numpy()
    UO, DO = W["up_open"].to_numpy(), W["dn_open"].to_numpy()
    U = universe(W)
    F = factors(W, fc)
    n = len(dates)
    rb = list(range(130, n - STEP - 1, STEP))
    rows, qrows = [], []
    for t in rb:
        b, s = t + 1, t + 1 + STEP
        fr = O[s] / O[b] - 1
        ok = U[t] & np.isfinite(fr) & ~UO[b] & np.isfinite(O[b])
        if ok.sum() < 300:
            continue
        frr = fr[ok]
        mu = frr.mean()
        rk_fr = pd.Series(frr).rank(pct=True).to_numpy()
        for k, v in F.items():
            x = v[t][ok]
            m = np.isfinite(x)
            if m.sum() < 300:
                continue
            rx = pd.Series(x[m]).rank(pct=True).to_numpy()
            ic = np.corrcoef(rx, rk_fr[m])[0, 1]
            q = np.minimum((rx * 5).astype(int), 4)
            qr = [frr[m][q == i].mean() - mu for i in range(5)]
            rows.append({"date": dates[t], "f": k, "ic": ic, **{f"q{i+1}": qr[i] for i in range(5)}})
    R = pd.DataFrame(rows)
    R.to_csv(OUT / "pv_ic.csv", index=False)
    per_year = 244 / STEP
    out = []
    for k, g in R.groupby("f"):
        h1, h2 = g[g.date < "2021"], g[g.date >= "2021"]
        yrs = g.groupby(g.date.str[:4]).ic.mean()
        out.append({"因子": k, "IC均值": g.ic.mean(), "ICIR": g.ic.mean() / g.ic.std(), "IC为正比例": (g.ic > 0).mean(),
                    "IC 2015-20": h1.ic.mean(), "IC 2021-26": h2.ic.mean(), "IC同号年份": f"{(np.sign(yrs) == np.sign(g.ic.mean())).sum()}/{len(yrs)}",
                    **{f"Q{i}年化超额": g[f"q{i}"].mean() * per_year for i in range(1, 6)},
                    "Q5-Q1年化": (g.q5 - g.q1).mean() * per_year})
    S = pd.DataFrame(out).sort_values("ICIR")
    S.to_csv(OUT / "pv_factor_summary.csv", index=False, encoding="utf-8-sig")
    pd.set_option("display.width", 320); pd.set_option("display.max_columns", 20)
    print(S.round(4).to_string(index=False))


if __name__ == "__main__":
    main()
