"""量价图 + 养家心法（2026-12-17）：量 = 分歧、缩量 = 一致；买在分歧、卖在一致；同一个量价形态放在不同情绪周期意思不同。

情绪周期（主板非 ST 每天收盘涨停家数 U）：U 在过去 250 天的分位 ≤ 20% 冰点、≥ 80% 高潮，中间按 U 比前 5 日均值升 / 降分修复 / 退潮。
人气股：近 5 天有过涨停。
检验（次日开盘买、开盘涨停买不进的剔除；收益相对同日全部股票平均）：
- 图的顶部 / 底部形态分情绪周期
- 买在分歧：人气股放量分歧日（量 ≥ 前 5 日均额 1.5 倍、没封住涨停、炸板或振幅 ≥ 6%、跌幅不超过 3%）
- 分歧转一致：分歧日次日收盘站上分歧日最高价（或涨停）且缩量 → 第三天开盘买；分歧转弱：次日收盘跌破分歧日最低价
- 卖在一致：人气股缩量涨停（量 ≤ 前 5 日均额 0.6）
"""
import numpy as np
import pandas as pd

import exp_hot as H

LOC, FET = "/home/claude/data", "/home/claude/hot_p"
HS = (1, 3, 5, 10, 20)


def roll_mean(a, n, shift=0):
    r = pd.DataFrame(a).rolling(n, min_periods=n).mean()
    return r.shift(shift).to_numpy() if shift else r.to_numpy()


def main():
    W = H.load_panel(LOC, FET)
    dates = np.array(W["close"].index)
    syms = W["close"].columns
    o, h, l, c, v = (W[k].to_numpy() for k in ("open", "high", "low", "close", "amt"))
    upc, uph, upo, st = (W[k].to_numpy() for k in ("up_close", "up_hit", "up_open", "st"))
    T, N = c.shape
    mainb = np.array([s[:2] in ("60", "00") for s in syms])
    ok = ~st & np.isfinite(c)
    age = np.cumsum(np.isfinite(c), axis=0)
    ok &= age > 60
    pc = np.vstack([np.full(N, np.nan), c[:-1]])
    # 情绪周期
    U = (upc & ok & mainb[None, :]).sum(axis=1).astype(float)
    Us = pd.Series(U)
    Q = Us.rolling(250, min_periods=120).apply(lambda x: (x[:-1] < x[-1]).mean(), raw=True).to_numpy()
    dU = U - Us.rolling(5).mean().shift(1).to_numpy()
    phase = np.where(Q <= 0.2, "冰点", np.where(Q >= 0.8, "高潮", np.where(dU > 0, "修复", "退潮")))
    # 前瞻收益（次日开盘买）
    fo = np.vstack([o[1:], np.full(N, np.nan)])
    can = ~np.vstack([upo[1:], np.zeros(N, bool)])          # 次日开盘涨停买不进
    X = {}
    for hz in HS:
        fc = np.vstack([c[hz:], np.full((hz, N), np.nan)])
        f = np.clip(fc / fo - 1, -0.7, 2.0)
        f[~ok] = np.nan
        X[hz] = f - np.nanmean(f, axis=1, keepdims=True)
    # 形态
    v5 = roll_mean(v, 5)
    v5p1 = roll_mean(v, 5, 1)
    v20p = roll_mean(v, 20, 5)
    r10 = c / np.vstack([np.full((10, N), np.nan), c[:-10]]) - 1
    r20 = c / np.vstack([np.full((20, N), np.nan), c[:-20]]) - 1
    v_early = roll_mean(np.vstack([np.full((15, N), np.nan), v[:-15]]), 5)
    hi120 = pd.DataFrame(h).rolling(120).max().to_numpy(); lo120 = pd.DataFrame(l).rolling(120).min().to_numpy()
    v120 = roll_mean(v, 120)
    v10 = roll_mean(v, 10)
    rng10 = pd.DataFrame(h).rolling(10).max().to_numpy() / pd.DataFrame(l).rolling(10).min().to_numpy() - 1
    pop = pd.DataFrame(upc.astype(float)).rolling(5).sum().to_numpy() >= 1          # 人气股
    ret = c / pc - 1
    rng = (h - l) / pc
    E = {}
    E["放量拉升末端（顶）"] = (r10 >= 0.20) & (v5 >= 2 * v20p)
    E["量价同步放大上涨波（顶）"] = (r20 >= 0.25) & (v5 >= 2 * v_early)
    E["放量杀跌末端（底）"] = (r10 <= -0.20) & (v5 >= 1.5 * v20p)
    E["地量区（底）"] = (c <= 0.7 * hi120) & (v10 <= 0.5 * v120) & (rng10 <= 0.08)
    div = pop & (v >= 1.5 * v5p1) & ~upc & (uph | (rng >= 0.06)) & (ret >= -0.03)
    E["人气股放量分歧（买在分歧）"] = div
    div_y = np.vstack([np.zeros(N, bool), div[:-1]])
    h_y, l_y, v_y = (np.vstack([np.full(N, np.nan), a[:-1]]) for a in (h, l, v))
    E["分歧转一致（次日站上分歧日高点且缩量）"] = div_y & ((c >= h_y) | upc) & (v <= v_y)
    E["分歧转弱（次日跌破分歧日低点）"] = div_y & (c < l_y)
    E["缩量涨停（卖在一致）"] = pop & upc & (v <= 0.6 * v5p1)
    rows = []
    per = np.where(dates < "2016-01-01", "", np.where(dates <= "2021-12-31", "样本内", "样本外"))
    for k, m in E.items():
        m = m & ok & can & np.isfinite(X[10])
        for pname in ("样本内", "样本外"):
            for ph in ("全部", "冰点", "修复", "高潮", "退潮"):
                sel = (per == pname)[:, None] & m
                if ph != "全部":
                    sel &= (phase == ph)[:, None]
                n = int(sel.sum())
                if n < 30:
                    continue
                r = {"形态": k, "区间": pname, "情绪": ph, "次数": n}
                for hz in HS:
                    x = X[hz][sel]
                    x = x[np.isfinite(x)]
                    r[f"超额{hz}"] = round(float(x.mean()) * 100, 2)
                    if hz in (5, 10):
                        r[f"t{hz}"] = round(float(x.mean() / (x.std() / np.sqrt(len(x)))), 1)
                rows.append(r)
                print(r, flush=True)
    pd.DataFrame(rows).to_csv("results/vp_yj_events.csv", index=False)
    ph = pd.Series(phase[per != ""]).value_counts()
    print("情绪周期天数", ph.to_dict(), flush=True)


if __name__ == "__main__":
    main()
