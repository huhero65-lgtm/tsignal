"""因子库 + 单因子检验（2026-12-18）：按量化公司的流程，先把想法做成每只股票每天一个数（因子），逐个检验。

数据：exp_hot.load_panel，全市场日线 2016–2026-11（2015-07 起用来热身）。2024 年以后来自腾讯，只有现在还在上市的股票（有幸存者偏差，
对小市值、低价股因子偏有利，结果里注明）。只用量价数据，财务数据 2024 年以后没有，没做价值 / 质量类因子。

股票池（每天）：非 ST、非北交所、上市满 120 个交易日、当天有成交。
标签：t 日收盘算因子，t+1 开盘买、t+1+h 开盘卖的收益（h = 1 / 5 / 20），t+1 开盘一字涨停买不进的剔除。
检验：
- RankIC：每天截面上因子排名和未来收益排名的相关系数，取均值；t 值用每 h 天取一次（不重叠）算。
- 市值中性 RankIC：先把因子排名对流通市值排名做截面回归取残差再算（A 股很多因子其实是市值）。
- 分组：每天按因子分 10 组，看各组未来 5 天超额（相对股票池等权平均），最高组 − 最低组。
- 样本内 2016–2021，样本外 2022–2026-11。
因子存到 /home/claude/fac_cache（float32），exp_factors_bt.py 接着做合成和组合回测。
"""
import time
from pathlib import Path

import numpy as np
import pandas as pd

import exp_hot as H

LOC, FET = "/home/claude/data", "/home/claude/hot_p"
CACHE = Path("/home/claude/fac_cache")
OUT = Path(__file__).parent / "results"
IS_END, OOS_START, START = "2021-12-31", "2022-01-01", "2016-01-01"
HS = (1, 5, 20)

NAMES = {
    "ret1": "1 日涨幅（短期反转）", "ret5": "5 日涨幅", "ret20": "20 日涨幅", "mom": "中期动量（20–120 日前）",
    "vol20": "20 日波动率", "ivol20": "20 日特质波动（扣掉大盘）", "max20": "20 日最大单日涨幅", "skew20": "20 日收益偏度",
    "to20": "20 日平均换手", "to_ratio": "换手放大（5 日 ÷ 60 日）", "to_std": "换手波动（20 日标准差 ÷ 均值）",
    "amihud": "非流动性（|涨跌| ÷ 成交额）", "size": "流通市值（对数）", "pvcorr": "量价相关（收盘价和换手 20 日相关）",
    "rvcorr": "涨跌和换手的相关（20 日）", "pos60": "60 日区间位置", "ma20": "偏离 20 日线", "hi250": "离一年最高点",
    "amp20": "20 日平均振幅", "ushadow": "20 日平均上影线", "lshadow": "20 日平均下影线", "intra20": "20 日平均日内涨幅（开→收）",
    "night20": "20 日平均隔夜涨幅（昨收→开）", "clpos20": "收盘在日内的位置（20 日平均）", "zt20": "20 日涨停次数",
    "zb20": "20 日炸板次数",
}


def shift(a, k):
    out = np.full(a.shape, np.nan, dtype=np.float64)
    if k > 0:
        out[k:] = a[:-k]
    elif k < 0:
        out[:k] = a[-k:]
    else:
        out[:] = a
    return out


def roll(a, n, how, minp=None):
    r = pd.DataFrame(a).rolling(n, min_periods=minp or n)
    return getattr(r, how)().to_numpy()


def build():
    """读面板、算因子和标签，存缓存。"""
    t0 = time.time()
    W = H.load_panel(LOC, FET)
    dates = np.array(W["close"].index)
    syms = np.array(W["close"].columns)
    o, h, l, c, amt, to = (W[k].to_numpy(np.float64) for k in ("open", "high", "low", "close", "amt", "to"))
    upo, upc, uph, st = (W[k].to_numpy() for k in ("up_open", "up_close", "up_hit", "st"))
    print(f"面板 {c.shape}，{time.time() - t0:.0f}s", flush=True)
    T, N = c.shape
    bj = np.array([s.endswith(".BJ") or s[:1] in ("4", "8") for s in syms])
    age = np.cumsum(np.isfinite(c), axis=0)
    traded = np.isfinite(c) & np.isfinite(o) & (amt > 0)
    U = ~st & ~bj[None, :] & traded & (age > 120)
    pc = shift(c, 1)
    r = c / pc - 1
    r[~traded] = np.nan
    r = np.clip(r, -0.3, 0.3)
    mkt = np.nanmean(np.where(U, r, np.nan), axis=1)
    CACHE.mkdir(exist_ok=True)

    def save(k, v):
        v = np.where(np.isfinite(v), v, np.nan).astype(np.float32)
        np.save(CACHE / k, v)

    np.save(CACHE / "dates.npy", dates)
    np.save(CACHE / "syms.npy", syms)
    np.save(CACHE / "U.npy", U)
    # 标签：t+1 开盘买、t+1+h 开盘卖；t+1 开盘一字涨停买不进的剔除
    fo1 = shift(o, -1)
    buy_ok = np.isfinite(fo1) & ~np.vstack([upo[1:], np.zeros((1, N), bool)])
    np.save(CACHE / "buy_ok.npy", buy_ok)
    for hh in HS:
        y = np.clip(shift(o, -(1 + hh)) / fo1 - 1, -0.8, 3.0)
        y[~(U & buy_ok)] = np.nan
        save(f"y_{hh}.npy", y)
    del fo1, y
    mcap = amt / (to / 100)                                   # 流通市值 ≈ 成交额 ÷ 换手率
    for k, v in (("open", o), ("close", c), ("amt", amt), ("mcap", mcap)):
        save(f"p_{k}.npy", v)
    np.save(CACHE / "p_upo.npy", upo)
    np.save(CACHE / "p_dno.npy", W["dn_open"].to_numpy())
    del W
    save("f_ret1.npy", r)
    save("f_ret5.npy", c / shift(c, 5) - 1)
    save("f_ret20.npy", c / shift(c, 20) - 1)
    save("f_mom.npy", shift(c, 20) / shift(c, 120) - 1)
    save("f_vol20.npy", roll(r, 20, "std", 15))
    save("f_ivol20.npy", roll(r - mkt[:, None], 20, "std", 15))
    save("f_max20.npy", roll(r, 20, "max", 15))
    save("f_skew20.npy", roll(r, 20, "skew", 15))
    m20 = roll(to, 20, "mean", 15)
    save("f_to20.npy", m20)
    save("f_to_ratio.npy", roll(to, 5, "mean", 4) / roll(to, 60, "mean", 40))
    save("f_to_std.npy", roll(to, 20, "std", 15) / m20)
    del m20
    save("f_amihud.npy", np.log(roll(np.abs(r) / np.where(amt > 0, amt, np.nan) * 1e8, 20, "mean", 15) + 1e-6))
    save("f_size.npy", np.log(roll(mcap, 20, "median", 10)))
    del mcap
    save("f_pvcorr.npy", pd.DataFrame(c).rolling(20, min_periods=15).corr(pd.DataFrame(to)).to_numpy())
    save("f_rvcorr.npy", pd.DataFrame(r).rolling(20, min_periods=15).corr(pd.DataFrame(to)).to_numpy())
    save("f_pos60.npy", (c - roll(l, 60, "min", 40)) / (roll(h, 60, "max", 40) - roll(l, 60, "min", 40)))
    save("f_ma20.npy", c / roll(c, 20, "mean", 20) - 1)
    save("f_hi250.npy", c / roll(c, 250, "max", 120) - 1)
    save("f_amp20.npy", roll((h - l) / pc, 20, "mean", 15))
    save("f_ushadow.npy", roll((h - np.maximum(o, c)) / pc, 20, "mean", 15))
    save("f_lshadow.npy", roll((np.minimum(o, c) - l) / pc, 20, "mean", 15))
    save("f_intra20.npy", roll(c / o - 1, 20, "mean", 15))
    save("f_night20.npy", roll(o / pc - 1, 20, "mean", 15))
    rng = h - l
    save("f_clpos20.npy", roll(np.where(rng > 0, (c - l) / np.where(rng > 0, rng, 1), 0.5), 20, "mean", 15))
    save("f_zt20.npy", roll(upc.astype(float), 20, "sum", 20))
    save("f_zb20.npy", roll((uph & ~upc).astype(float), 20, "sum", 20))
    print(f"缓存好了 {time.time() - t0:.0f}s", flush=True)


def load():
    d = {"dates": np.load(CACHE / "dates.npy", allow_pickle=True), "syms": np.load(CACHE / "syms.npy", allow_pickle=True),
         "U": np.load(CACHE / "U.npy")}
    d["F"] = {k: np.load(CACHE / f"f_{k}.npy") for k in NAMES}
    d["Y"] = {hh: np.load(CACHE / f"y_{hh}.npy") for hh in HS}
    return d


def rank_pct(a):
    """每行排名百分位（0–1），NaN 保持 NaN。"""
    return pd.DataFrame(a).rank(axis=1, pct=True).to_numpy()


def row_corr(a, b):
    m = np.isfinite(a) & np.isfinite(b)
    a = np.where(m, a, np.nan)
    b = np.where(m, b, np.nan)
    a = a - np.nanmean(a, axis=1, keepdims=True)
    b = b - np.nanmean(b, axis=1, keepdims=True)
    num = np.nansum(a * b, axis=1)
    den = np.sqrt(np.nansum(a * a, axis=1) * np.nansum(b * b, axis=1))
    n = m.sum(axis=1)
    out = np.where((den > 0) & (n >= 100), num / np.where(den > 0, den, 1), np.nan)
    return out


def neutral(fr, sr):
    """因子排名对市值排名截面回归取残差。"""
    m = np.isfinite(fr) & np.isfinite(sr)
    f = np.where(m, fr, np.nan)
    s = np.where(m, sr, np.nan)
    f = f - np.nanmean(f, axis=1, keepdims=True)
    s = s - np.nanmean(s, axis=1, keepdims=True)
    b = np.nansum(f * s, axis=1) / np.nansum(s * s, axis=1)
    return f - b[:, None] * s


def ic_stats(ic, dates, hh, lo, hi):
    sel = (dates >= lo) & (dates <= hi) & np.isfinite(ic)
    x = ic[sel]
    xs = x[::hh]
    t = xs.mean() / xs.std(ddof=1) * np.sqrt(len(xs)) if len(xs) > 2 else np.nan
    return x.mean(), t, (x > 0).mean()


def deciles(fr, y):
    """每天按因子分 10 组，各组未来收益（相对当天平均）的时间平均。返回 (组均值 10 个, 每天 最高组 − 最低组)。"""
    m = np.isfinite(fr) & np.isfinite(y)
    ye = np.where(m, y, np.nan)
    ye = ye - np.nanmean(ye, axis=1, keepdims=True)
    g = np.where(m, np.minimum(np.floor(np.where(m, fr, 0) * 10), 9), -1)
    out = np.full((len(y), 10), np.nan)
    for k in range(10):
        sel = g == k
        cnt = sel.sum(axis=1)
        s = np.nansum(np.where(sel, ye, 0), axis=1)
        out[:, k] = np.where(cnt >= 10, s / np.maximum(cnt, 1), np.nan)
    return out


def single():
    t0 = time.time()
    d = load()
    dates, U = d["dates"], d["U"]
    size_r = rank_pct(np.where(U, d["F"]["size"], np.nan))
    rows, dec_rows = [], []
    periods = (("样本内", START, IS_END), ("样本外", OOS_START, "2026-12-31"))
    for k, name in NAMES.items():
        f = np.where(U, d["F"][k].astype(np.float64), np.nan)
        rec = {"因子": k, "说明": name}
        for hh in HS:
            y = d["Y"][hh].astype(np.float64)
            fm = np.where(np.isfinite(y), f, np.nan)
            fr = rank_pct(fm)
            yr = rank_pct(np.where(np.isfinite(fm), y, np.nan))
            ic = row_corr(fr, yr)
            for pn, lo, hi in periods:
                m_, t_, pos = ic_stats(ic, dates, hh, lo, hi)
                rec[f"IC{hh}_{pn}"] = m_
                rec[f"t{hh}_{pn}"] = t_
            if hh == 5:
                for pn, lo, hi in periods:
                    rec[f"IC正比例5_{pn}"] = ic_stats(ic, dates, hh, lo, hi)[2]
                nz = neutral(fr, np.where(np.isfinite(fr), size_r, np.nan))
                icn = row_corr(rank_pct(nz), yr)
                for pn, lo, hi in periods:
                    m_, t_, _ = ic_stats(icn, dates, hh, lo, hi)
                    rec[f"中性IC5_{pn}"] = m_
                    rec[f"中性t5_{pn}"] = t_
                dec = deciles(fr, y)
                for pn, lo, hi in periods:
                    sel = (dates >= lo) & (dates <= hi)
                    gm = np.nanmean(dec[sel], axis=0)
                    rec[f"高减低5_{pn}"] = gm[9] - gm[0]
                    dec_rows.append({"因子": k, "区间": pn, **{f"组{i + 1}": gm[i] for i in range(10)}})
                ICS[k] = ic
        rows.append(rec)
        print(f"{k:9s} IC5 内 {rec['IC5_样本内']:+.4f} 外 {rec['IC5_样本外']:+.4f} | 中性 内 {rec['中性IC5_样本内']:+.4f} 外 {rec['中性IC5_样本外']:+.4f}"
              f" | 高−低 内 {rec['高减低5_样本内'] * 100:+.2f}% 外 {rec['高减低5_样本外'] * 100:+.2f}%  {time.time() - t0:.0f}s", flush=True)
    res = pd.DataFrame(rows)
    res.to_csv(OUT / "factors_ic.csv", index=False, float_format="%.5f")
    pd.DataFrame(dec_rows).to_csv(OUT / "factors_deciles.csv", index=False, float_format="%.5f")
    # 因子之间的相关性（样本内，截面排名相关的时间平均，每 20 天取一天）
    sel = np.where((dates >= START) & (dates <= IS_END))[0][::20]
    R = {k: rank_pct(np.where(U[sel], d["F"][k][sel].astype(np.float64), np.nan)) for k in NAMES}
    cm = pd.DataFrame(index=list(NAMES), columns=list(NAMES), dtype=float)
    for a in NAMES:
        for b in NAMES:
            cm.loc[a, b] = np.nanmean(row_corr(R[a], R[b])) if a <= b else np.nan
    cm = cm.combine_first(cm.T)
    cm.to_csv(OUT / "factors_corr.csv", float_format="%.3f")
    np.savez(CACHE / "ic5.npz", **ICS)
    return res


ICS = {}

if __name__ == "__main__":
    import sys
    if "build" in sys.argv or not (CACHE / "y_20.npy").exists():
        build()
    single()
