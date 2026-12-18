"""《涨停擒拿术》课件里能用日线检验的说法（2026-12-18）。
全市场 2016–2026（exp_hot.load_panel），事件日 t 收盘涨停（或大阳线），次日开盘买（开盘一字涨停买不进的剔除），
看第 1 / 5 / 10 天收盘相对同日全部股票平均的超额。
"""
import numpy as np
import pandas as pd

import exp_hot as H

LOC, FET = "/home/claude/data", "/home/claude/hot_p"
HS = (1, 5, 10)


def shift(a, k):
    out = np.full_like(a, np.nan, dtype=float)
    if k > 0:
        out[k:] = a[:-k]
    elif k < 0:
        out[:k] = a[-k:]
    else:
        out = a.astype(float)
    return out


def ma(a, n):
    return pd.DataFrame(a).rolling(n, min_periods=n).mean().to_numpy()


def main():
    W = H.load_panel(LOC, FET)
    dates = np.array(W["close"].index)
    o, h, l, c, v = (W[k].to_numpy() for k in ("open", "high", "low", "close", "amt"))
    upc, uph, upo, st = (W[k].to_numpy() for k in ("up_close", "up_hit", "up_open", "st"))
    T, N = c.shape
    age = np.cumsum(np.isfinite(c), axis=0)
    ok = ~st & np.isfinite(c) & (age > 120)
    pc = shift(c, 1)
    fo = shift(o, -1)
    can = ~np.vstack([upo[1:], np.zeros(N, bool)])
    X = {}
    for k in HS:
        f = np.clip(shift(c, -k) / fo - 1, -0.7, 2.0)
        f[~ok] = np.nan
        X[k] = f - np.nanmean(f, axis=1, keepdims=True)
    XC = {}                                                  # 涨停当天按收盘价（涨停价）买入：假设排队都能成交（偏乐观）
    for k in HS:
        f = np.clip(shift(c, -k) / c - 1, -0.7, 2.0)
        f[~ok] = np.nan
        XC[k] = f - np.nanmean(f, axis=1, keepdims=True)
    m5, m10, m20, m60 = ma(c, 5), ma(c, 10), ma(c, 20), ma(c, 60)
    m20_up = m20 > shift(m20, 5)
    bull = (m5 > m10) & (m10 > m20) & (m20 > m60) & m20_up & (c > m20)
    bear = (m5 < m10) & (m10 < m20) & (m20 < m60) & ~m20_up
    low30 = pd.DataFrame(l).rolling(30, min_periods=20).min().to_numpy()
    run = c / low30 - 1                                    # 波段涨幅（30 日低点起）
    yz = upo & upc & (l >= h * 0.999)                      # 一字
    gap = o / pc - 1
    zt = upc & ok
    E = {}
    E["全部涨停（对照）"] = zt
    E["二讲 趋势：均线多头 + 20 日线上行的涨停"] = zt & bull
    E["二讲 趋势：均线空头的涨停（课件说禁止）"] = zt & bear
    E["二讲 种类：波段涨幅 < 20% 的涨停（建仓 / 洗盘）"] = zt & (run < 0.2)
    E["二讲 种类：波段涨幅 > 50% 的涨停（出货型）"] = zt & (run > 0.5)
    E["三讲 等级：一字涨停（钻石级）"] = zt & yz
    E["三讲 等级：高开 3% 以上非一字涨停（近似黄金级）"] = zt & ~yz & (gap >= 0.03)
    E["三讲 等级：平开 / 低开后涨停"] = zt & (gap < 0.01)
    E["八讲 涨停打开没封回（炸板）"] = uph & ~upc & ok
    E["八讲 涨停打开后又封回（烂板）"] = zt & (l < h * 0.97) & ~yz
    # 双响炮：前炮涨停，间隔 3–9 天小K线调整，调整期收盘不破前炮最低价、在 20 日线上，后炮涨停
    dbl = np.zeros_like(zt)
    for gap_d in range(4, 11):
        first = shift(zt.astype(float), gap_d) == 1
        lo_first = shift(l, gap_d)
        mid_ok = np.ones_like(zt)
        mid_zt = np.zeros_like(zt)
        for j in range(1, gap_d):
            cj = shift(c, j)
            mid_ok &= (cj >= lo_first) & (cj >= shift(m20, j))
            mid_zt |= shift(zt.astype(float), j) == 1
        dbl |= first & mid_ok & ~mid_zt & zt
    E["五讲 涨停双响炮（前后两炮涨停、调整 3–9 天不破前炮低点、在 20 日线上）"] = dbl
    # 芙蓉出水：120 日高点下跌 ≥ 25%，20 日振幅 ≤ 15%，20 日均额 ≤ 120 日均额 0.7，5/10/20/60 日线相差 ≤ 4%，当天涨停且站上全部均线
    hi120 = pd.DataFrame(h).rolling(120, min_periods=100).max().to_numpy()
    rng20 = pd.DataFrame(h).rolling(20).max().shift(1).to_numpy() / pd.DataFrame(l).rolling(20).min().shift(1).to_numpy() - 1
    v20, v120 = ma(v, 20), ma(v, 120)
    mx = np.fmax(np.fmax(m5, m10), np.fmax(m20, m60)); mn = np.fmin(np.fmin(m5, m10), np.fmin(m20, m60))
    lotus = (pc <= 0.75 * hi120) & (rng20 <= 0.15) & (shift(v20, 1) <= 0.7 * shift(v120, 1)) & (shift(mx / mn - 1, 1) <= 0.04) & (c > mx)
    E["五讲 芙蓉出水涨停板"] = zt & lotus
    E["五讲 芙蓉出水大阳线（涨 ≥ 5% 非涨停）"] = ok & lotus & ~upc & (c / pc - 1 >= 0.05)
    # 有效性：涨停后 5 天内收盘跌破涨停当天最低价（吞掉涨停K线）→ 跌破那天的次日开盘
    eat = np.zeros_like(zt)
    for j in range(1, 6):
        z = shift(zt.astype(float), j) == 1
        lz = shift(l, j)
        prev_ok = np.ones_like(zt)
        for i in range(1, j):
            prev_ok &= shift(c, i) >= shift(l, j - i + i) if False else prev_ok
        eat |= z & (c < lz)
    E["三讲 有效性：涨停后 5 天内吞掉涨停K线（课件说无条件止损）"] = eat & ok
    per = np.where(dates < "2016-01-01", "", np.where(dates <= "2021-12-31", "样本内16-21", "样本外22-26"))
    rows = []
    for name, m in E.items():
        m0 = m.copy()
        m = m & can & np.isfinite(X[5])
        for p in ("样本内16-21", "样本外22-26"):
            sel = (per == p)[:, None] & m
            n = int(sel.sum())
            if n < 30:
                continue
            r = {"说法": name, "区间": p, "次数": n}
            for k in HS:
                x = X[k][sel]; x = x[np.isfinite(x)]
                r[f"超额{k}"] = round(float(x.mean()) * 100, 2)
                r[f"跑赢{k}"] = round(float((x > 0).mean()) * 100, 1)
            for k in (1, 5, 10):
                sel2 = (per == p)[:, None] & m0 & np.isfinite(XC[k])
                x = XC[k][sel2]
                r[f"板上买超额{k}"] = round(float(x.mean()) * 100, 2) if len(x) else None
            rows.append(r)
            print(r, flush=True)
    pd.DataFrame(rows).to_csv("results/ztqn_claims.csv", index=False)


if __name__ == "__main__":
    main()
