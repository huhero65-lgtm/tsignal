"""信号计算：所有信号都只用 t 日收盘及以前的数据，执行在 t+1 开盘。"""
import numpy as np
import pandas as pd
from numba import njit


@njit(cache=True)
def chan_fractals(h, l):
    """缠论包含处理后的顶/底分型。返回在原始K线序号上的确认信号（确认日 = 新合并K线开始的那天）。"""
    n = len(h)
    top = np.zeros(n, np.bool_)
    bot = np.zeros(n, np.bool_)
    mh = np.empty(n); ml = np.empty(n)  # 合并后的K线
    m = 0
    mh[0] = h[0]; ml[0] = l[0]; m = 1
    for i in range(1, n):
        ph, pl = mh[m - 1], ml[m - 1]
        contained = (h[i] <= ph and l[i] >= pl) or (h[i] >= ph and l[i] <= pl)
        if contained:
            up = True
            if m >= 2:
                up = mh[m - 1] > mh[m - 2]
            if up:
                mh[m - 1] = max(ph, h[i]); ml[m - 1] = max(pl, l[i])
            else:
                mh[m - 1] = min(ph, h[i]); ml[m - 1] = min(pl, l[i])
        else:
            mh[m] = h[i]; ml[m] = l[i]; m += 1
            if m >= 3:
                a, b, c = m - 3, m - 2, m - 1
                if mh[b] > mh[a] and mh[b] > mh[c]:
                    top[i] = True
                elif ml[b] < ml[a] and ml[b] < ml[c]:
                    bot[i] = True
    return top, bot


def rsi(c, n=14):
    d = c.diff()
    g = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    s = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    return 100 - 100 / (1 + g / s.replace(0, np.nan))


def compute(g):
    g = g.sort_values("date").reset_index(drop=True).copy()
    o, h, l, c, v = g.aopen, g.ahigh, g.alow, g.aclose, g.amount
    pc = c.shift(1)
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    atr = tr.rolling(20, min_periods=20).mean()
    g["atr"] = atr
    g["ma20"] = c.rolling(20).mean()
    g["ma60"] = c.rolling(60).mean()
    g["dev20"] = (c - g.ma20) / atr
    hh60, ll60 = h.rolling(60).max(), l.rolling(60).min()
    g["pos60"] = (c - ll60) / (hh60 - ll60)
    g["rsi"] = rsi(c)
    g["ma60_slope"] = (g.ma60 / g.ma60.shift(10) - 1) / (atr / c) / 10 * 10  # 10日MA60变化 / ATR%
    v5p = v.rolling(5).mean().shift(1)
    v20 = v.rolling(20).mean()
    body = (c - o).abs()
    rng = (h - l)
    up_sh = h - np.maximum(o, c)
    dn_sh = np.minimum(o, c) - l
    ret_atr = (c - pc) / atr
    clv = (c - l) / rng.replace(0, np.nan)  # 收盘在当日振幅中的位置

    # ---- 顶部信号 ----
    tf = (h.shift(1) > h.shift(2)) & (h.shift(1) > h) & (l.shift(1) > l.shift(2)) & (l.shift(1) > l)
    g["T_frac"] = tf
    g["T_frac_strong"] = tf & (c < l.shift(2))
    ct, cb = chan_fractals(h.to_numpy(np.float64), l.to_numpy(np.float64))
    g["T_chan"] = ct
    g["T_upshadow"] = (up_sh >= 2 * body) & (up_sh >= 0.5 * rng) & (rng >= atr) & ((h - pc) / atr >= 1)
    g["T_volfall"] = (c < o) & (ret_atr <= -1) & (v >= 2 * v5p) & (clv <= 0.33)
    g["T_engulf"] = (c.shift(1) > o.shift(1)) & (c < o) & (o >= c.shift(1)) & (c <= o.shift(1)) & (body >= 0.5 * atr)
    hh20 = h.rolling(20).max()
    g["T_voldiv"] = (h >= hh20) & (v.rolling(5).mean() < 0.8 * v20)
    g["T_rsi"] = g.rsi >= 75
    ema12, ema26 = c.ewm(span=12, adjust=False).mean(), c.ewm(span=26, adjust=False).mean()
    dif = ema12 - ema26
    g["T_macddiv"] = (h >= hh20) & (dif < dif.rolling(20).max().shift(1)) & (dif > 0)
    g["T_maxvol"] = (v >= v.rolling(60).max()) & (c < o)

    # ---- 底部信号 ----
    bf = (l.shift(1) < l.shift(2)) & (l.shift(1) < l) & (h.shift(1) < h.shift(2)) & (h.shift(1) < h)
    g["B_frac"] = bf
    g["B_frac_strong"] = bf & (c > h.shift(2))
    g["B_chan"] = cb
    g["B_dnshadow"] = (dn_sh >= 2 * body) & (dn_sh >= 0.5 * rng) & (rng >= atr) & ((pc - l) / atr >= 1)
    shrink_before = v5p < 0.8 * v20.shift(1)
    g["B_volrise"] = (c > o) & (ret_atr >= 1) & (v >= 2 * v5p) & (clv >= 0.67)
    g["B_volrise_q"] = g["B_volrise"] & shrink_before  # 地量后放量
    g["B_engulf"] = (c.shift(1) < o.shift(1)) & (c > o) & (o <= c.shift(1)) & (c >= o.shift(1)) & (body >= 0.5 * atr)
    ll20 = l.rolling(20).min()
    g["B_voldiv"] = (l <= ll20) & (v.rolling(5).mean() < 0.8 * v20)
    g["B_rsi"] = g.rsi <= 25
    g["B_macddiv"] = (l <= ll20) & (dif > dif.rolling(20).min().shift(1)) & (dif < 0)
    g["B_minvol"] = v <= v.rolling(60).min()

    # ---- 前瞻收益（仅用于研究，回测不使用）：t+1 开盘买入，t+h 收盘 ----
    for hz in (1, 3, 5, 10, 20):
        g[f"f{hz}"] = c.shift(-hz) / o.shift(-1) - 1
    return g


SIG_T = ["T_frac", "T_frac_strong", "T_chan", "T_upshadow", "T_volfall", "T_engulf",
         "T_voldiv", "T_rsi", "T_macddiv", "T_maxvol"]
SIG_B = ["B_frac", "B_frac_strong", "B_chan", "B_dnshadow", "B_volrise", "B_volrise_q", "B_engulf",
         "B_voldiv", "B_rsi", "B_macddiv", "B_minvol"]

if __name__ == "__main__":
    p = pd.read_parquet("panel.parquet")
    out = pd.concat([compute(g) for _, g in p.groupby("code", sort=False)], ignore_index=True)
    # 市场调整：减去当日股票池等权平均的同期收益
    for hz in (1, 3, 5, 10, 20):
        out[f"x{hz}"] = out[f"f{hz}"] - out.groupby("date")[f"f{hz}"].transform("mean")
    out.to_parquet("features.parquet")
    print(out.shape)
    print(out[SIG_T + SIG_B].mean().round(4))
