"""因子合成 + 选股组合回测（2026-12-18，接 exp_factors.py 的缓存和单因子结果）。

合成：只用样本内（2016–2021）的单因子结果挑因子、定方向：5 日 RankIC 的 |t| ≥ 3 且 1 / 5 / 20 日 IC 同号；
  每个因子每天在股票池里排名（0–1）减 0.5，乘方向，等权相加（缺的当 0，缺一半以上不打分）。
  另做两版对照：IC 加权；去掉市值和流动性类因子（看合成分是不是只是在买小盘）。
组合：每 R 个交易日（5 = 每周）收盘打分，下一个交易日开盘买分数最高的 N 只（开盘一字涨停 / 停牌的跳过、往后顺延），
  等权持有到下一次调仓的开盘；卖出那天停牌的等复牌第一个开盘价。
  费用：买卖佣金各万 2.5、印花税卖出 0.1%（2023-08-28 起 0.05%）、冲击 / 滑点每边 0.1%，按换手比例扣。
对照：股票池等权（≈ 全市场平均股票）、流通市值加权（≈ 大盘指数）、最小 20% 市值等权（纯小盘）。
样本内 2016–2021，样本外 2022–2026-11（2024 年以后的数据只有现在还在上市的股票，小盘偏乐观）。
"""
import time

import numpy as np
import pandas as pd

import exp_factors as E

OUT = E.OUT
COST_BUY, COST_SELL0, COST_SELL1, SLIP = 0.00025, 0.00125, 0.00075, 0.001   # 卖出 = 佣金 + 印花税（2023-08-28 前 / 后）
SIZE_LIQ = ("size", "to20", "amihud")


def ranks(d, keys):
    U = d["U"]
    return {k: E.rank_pct(np.where(U, d["F"][k].astype(np.float64), np.nan)) - 0.5 for k in keys}


def composite(R, w):
    s = np.zeros_like(next(iter(R.values())))
    n = np.zeros(s.shape)
    for k, wk in w.items():
        x = R[k]
        m = np.isfinite(x)
        s += np.where(m, x * wk, 0)
        n += m
    s[n < len(w) / 2] = np.nan
    return s


def pick_weights(ic):
    sel = ic[(ic["t5_样本内"].abs() >= 3) & (np.sign(ic["IC1_样本内"]) == np.sign(ic["IC5_样本内"]))
             & (np.sign(ic["IC20_样本内"]) == np.sign(ic["IC5_样本内"]))]
    eq = {r["因子"]: float(np.sign(r["IC5_样本内"])) for _, r in sel.iterrows()}
    icw = {r["因子"]: float(r["IC5_样本内"]) for _, r in sel.iterrows()}
    s = sum(abs(v) for v in icw.values())
    icw = {k: v / s * len(icw) for k, v in icw.items()}
    return eq, icw


def eval_ic(score, d, tag):
    dates = d["dates"]
    out = {"版本": tag}
    size_r = E.rank_pct(np.where(d["U"], d["F"]["size"].astype(np.float64), np.nan))
    for hh in E.HS:
        y = d["Y"][hh].astype(np.float64)
        fm = np.where(np.isfinite(y), score, np.nan)
        fr = E.rank_pct(fm)
        yr = E.rank_pct(np.where(np.isfinite(fm), y, np.nan))
        ic = E.row_corr(fr, yr)
        for pn, lo, hi in (("样本内", E.START, E.IS_END), ("样本外", E.OOS_START, "2026-12-31")):
            m_, t_, _ = E.ic_stats(ic, dates, hh, lo, hi)
            out[f"IC{hh}_{pn}"], out[f"t{hh}_{pn}"] = m_, t_
        if hh == 5:
            icn = E.row_corr(E.rank_pct(E.neutral(fr, np.where(np.isfinite(fr), size_r, np.nan))), yr)
            for pn, lo, hi in (("样本内", E.START, E.IS_END), ("样本外", E.OOS_START, "2026-12-31")):
                out[f"中性IC5_{pn}"] = E.ic_stats(icn, dates, hh, lo, hi)[0]
            dec = E.deciles(fr, y)
            for pn, lo, hi in (("样本内", E.START, E.IS_END), ("样本外", E.OOS_START, "2026-12-31")):
                sel = (dates >= lo) & (dates <= hi)
                gm = np.nanmean(dec[sel], axis=0)
                for i in range(10):
                    out[f"组{i + 1}_{pn}"] = gm[i]
    return out


def backtest(score, P, d, R=5, N=50, liq_cut=0.0, label=""):
    """返回 (每期记录 DataFrame)。score 在 t 日收盘可得；t+1 开盘调仓。"""
    dates, U = d["dates"], d["U"]
    o, upo, mcap, amt = P["open"], P["upo"], P["mcap"], P["amt"]
    T, Nn = o.shape
    # 卖出价：当天开盘，停牌就用之后第一个开盘价
    o_b = pd.DataFrame(o).bfill().to_numpy()
    amt20 = pd.DataFrame(amt).rolling(20, min_periods=10).mean().to_numpy()
    start = np.searchsorted(dates, E.START)
    days = list(range(start, T - 2, R))
    held = np.array([], dtype=int)
    recs = []
    for i, t in enumerate(days):
        t_in = t + 1                                          # 买入开盘
        t_out = days[i + 1] + 1 if i + 1 < len(days) else None
        if t_out is None or t_out >= T:
            break
        sc = score[t].copy()
        ok = U[t] & np.isfinite(sc) & np.isfinite(o[t_in]) & ~upo[t_in]
        if liq_cut > 0:
            a = np.where(U[t], amt20[t], np.nan)
            ok &= a >= np.nanquantile(a, liq_cut)
        idx = np.where(ok)[0]
        if len(idx) < N * 2:
            continue
        top = idx[np.argsort(-sc[idx])[:N]]
        # 已经持有、今天还在前 N（放宽到前 1.5N 不卖，减少换手）
        keep = np.intersect1d(held, idx[np.argsort(-sc[idx])[:int(N * 1.5)]])
        new = np.concatenate([keep, np.setdiff1d(top, keep)])[:N] if len(keep) else top
        turn = 1.0 if not len(held) else len(np.setdiff1d(new, held)) / N
        held = new
        px_in, px_out = o[t_in, held], o_b[t_out, held]
        r = np.clip(px_out / px_in - 1, -0.8, 3.0)
        r = np.nanmean(r)
        sell = COST_SELL0 if dates[t_in] < "2023-08-28" else COST_SELL1
        cost = turn * (COST_BUY + SLIP + sell + SLIP)
        # 对照
        base = U[t] & np.isfinite(o[t_in]) & ~upo[t_in]
        rb = np.clip(o_b[t_out] / o[t_in] - 1, -0.8, 3.0)
        ew = np.nanmean(np.where(base, rb, np.nan))
        w = np.where(base & np.isfinite(rb) & np.isfinite(mcap[t]), mcap[t], 0)
        cw = np.nansum(np.where(w > 0, rb, 0) * w) / w.sum()
        ms = np.where(base, mcap[t], np.nan)
        small = base & (ms <= np.nanquantile(ms, 0.2))
        sm = np.nanmean(np.where(small, rb, np.nan))
        recs.append({"date": dates[t_in], "ret": r - cost, "gross": r, "cost": cost, "turn": turn, "ew": ew, "cw": cw, "small": sm,
                     "msize": np.nanmean(E.rank_pct(np.where(U[t], mcap[t], np.nan)[None, :])[0, held])})
    df = pd.DataFrame(recs)
    df["label"] = label
    return df


def summarize(df, R):
    per = 242 / R
    out = {}
    for pn, lo, hi in (("样本内", E.START, E.IS_END), ("样本外", E.OOS_START, "2026-12-31"), ("全部", E.START, "2026-12-31")):
        x = df[(df.date >= lo) & (df.date <= hi)]
        if not len(x):
            continue
        nav = (1 + x.ret).cumprod()
        yrs = len(x) / per
        ann = nav.iloc[-1] ** (1 / yrs) - 1
        mdd = (nav / nav.cummax() - 1).min()
        for b in ("ew", "cw", "small"):
            nb = (1 + x[b]).cumprod()
            out[f"{b}年化_{pn}"] = nb.iloc[-1] ** (1 / yrs) - 1
        ex = x.ret - x.ew
        out[f"年化_{pn}"] = ann
        out[f"超额等权_{pn}"] = ann - out[f"ew年化_{pn}"]
        out[f"信息比_{pn}"] = ex.mean() / ex.std() * np.sqrt(per)
        out[f"回撤_{pn}"] = mdd
        out[f"换手_{pn}"] = x.turn.mean()
        out[f"费用年化_{pn}"] = x.cost.mean() * per
        out[f"市值分位_{pn}"] = x.msize.mean()
    return out


def yearly(df):
    df = df.copy()
    df["year"] = df.date.str[:4]
    g = df.groupby("year")
    return pd.DataFrame({"组合": g.ret.apply(lambda s: (1 + s).prod() - 1), "股票池等权": g.ew.apply(lambda s: (1 + s).prod() - 1),
                         "市值加权": g.cw.apply(lambda s: (1 + s).prod() - 1), "最小20%市值": g.small.apply(lambda s: (1 + s).prod() - 1)})


def main():
    t0 = time.time()
    d = E.load()
    ic = pd.read_csv(OUT / "factors_ic.csv")
    eq, icw = pick_weights(ic)
    print("入选因子（样本内定方向）：", {k: ("+" if v > 0 else "−") for k, v in eq.items()}, flush=True)
    R = ranks(d, list(eq))
    versions = {"等权合成": eq, "IC加权合成": icw, "等权（去掉市值 / 流动性类）": {k: v for k, v in eq.items() if k not in SIZE_LIQ}}
    S = {k: composite(R, w) for k, w in versions.items()}
    del R
    rows = [eval_ic(s, d, k) for k, s in S.items()]
    pd.DataFrame(rows).to_csv(OUT / "factors_composite_ic.csv", index=False, float_format="%.5f")
    for r in rows:
        print(f"{r['版本']}: IC5 内 {r['IC5_样本内']:+.4f} 外 {r['IC5_样本外']:+.4f}（t {r['t5_样本外']:.1f}）｜市值中性 外 {r['中性IC5_样本外']:+.4f}"
              f"｜样本外 10 组 5 日超额 {' '.join(f'{r[f"组{i}_样本外"] * 100:+.2f}' for i in range(1, 11))}  {time.time() - t0:.0f}s", flush=True)
    P = {k: np.load(E.CACHE / f"p_{k}.npy").astype(np.float64) for k in ("open", "mcap", "amt")}
    P["upo"] = np.load(E.CACHE / "p_upo.npy")
    res, allbt = [], []
    for name in ("等权合成", "等权（去掉市值 / 流动性类）"):
        for Rr, N, liq in ((5, 50, 0.0), (5, 50, 0.3), (20, 50, 0.3), (5, 100, 0.3), (1, 50, 0.3)):
            df = backtest(S[name], P, d, Rr, N, liq, name)
            s = summarize(df, Rr)
            res.append({"版本": name, "调仓间隔": Rr, "只数": N, "剔除成交额最低": liq, **s})
            df["R"], df["N"], df["liq"] = Rr, N, liq
            allbt.append(df)
            print(f"{name} R{Rr} N{N} 剔{liq:.0%}: 年化 内 {s['年化_样本内']:+.1%} 外 {s['年化_样本外']:+.1%}｜超额等权 内 {s['超额等权_样本内']:+.1%} 外 {s['超额等权_样本外']:+.1%}"
                  f"｜回撤 外 {s['回撤_样本外']:.1%}｜换手 {s['换手_全部']:.0%} 费用/年 {s['费用年化_全部']:.1%}｜市值分位 {s['市值分位_全部']:.2f}"
                  f"｜对照 外：等权 {s['ew年化_样本外']:+.1%} 市值加权 {s['cw年化_样本外']:+.1%} 小盘 {s['small年化_样本外']:+.1%}  {time.time() - t0:.0f}s", flush=True)
    pd.DataFrame(res).to_csv(OUT / "factors_bt.csv", index=False, float_format="%.4f")
    bt = pd.concat(allbt)
    bt.to_csv(OUT / "factors_bt_periods.csv", index=False, float_format="%.5f")
    main_df = bt[(bt.label == "等权合成") & (bt.R == 5) & (bt.N == 50) & (bt.liq == 0.3)]
    y = yearly(main_df)
    y.to_csv(OUT / "factors_bt_yearly.csv", float_format="%.4f")
    print(y.to_string(float_format=lambda v: f"{v:+.1%}"))


if __name__ == "__main__":
    main()


def avoid():
    """合成分最低的一批（避雷）：最低 10% / 20% 之后 5 天相对股票池的超额；"股票池等权、剔掉最低 20%"能多赚多少（扣换手费用）。"""
    d = E.load()
    ic = pd.read_csv(OUT / "factors_ic.csv")
    eq, _ = pick_weights(ic)
    S = composite(ranks(d, list(eq)), eq)
    dates, U = d["dates"], d["U"]
    y5 = d["Y"][5].astype(np.float64)
    amt = np.load(E.CACHE / "p_amt.npy").astype(np.float64)
    amt20 = pd.DataFrame(amt).rolling(20, min_periods=10).mean().to_numpy()
    rows, yr = [], []
    for uni, cut in (("全部", 0.0), ("剔成交额最低30%", 0.3)):
        prev = None
        for t in range(np.searchsorted(dates, E.START), len(dates) - 6, 5):
            ok = np.isfinite(y5[t]) & np.isfinite(S[t])
            if cut:
                a = np.where(U[t], amt20[t], np.nan)
                ok &= amt20[t] >= np.nanquantile(a, cut)
            idx = np.where(ok)[0]
            if len(idx) < 500:
                continue
            s, y = S[t, idx], y5[t, idx]
            q10, q20 = np.quantile(s, 0.1), np.quantile(s, 0.2)
            base = y.mean()
            inc = idx[s > q20]
            w = np.zeros(U.shape[1])
            w[inc] = 1 / len(inc)
            turn = 0.5 * np.abs(w - prev).sum() if prev is not None else 0.0
            prev = w
            sell = COST_SELL0 if dates[t] < "2023-08-28" else COST_SELL1
            rows.append({"区": uni, "date": dates[t], "低10": y[s <= q10].mean() - base, "低20": y[s <= q20].mean() - base,
                         "剔低20": y[s > q20].mean() - base, "剔低20_费后": y[s > q20].mean() - base - turn * (COST_BUY + sell + 2 * SLIP),
                         "低10跑输比例": (y[s <= q10] < base).mean(), "换手": turn})
    df = pd.DataFrame(rows)
    df["year"] = df.date.str[:4]
    df["区间"] = np.where(df.date <= E.IS_END, "样本内", "样本外")
    per = 242 / 5
    summ = df.groupby(["区", "区间"]).agg(低10=("低10", "mean"), 低20=("低20", "mean"), 剔低20=("剔低20", "mean"), 剔低20_费后=("剔低20_费后", "mean"),
                                          低10跑输比例=("低10跑输比例", "mean"), 换手=("换手", "mean"), 期数=("低10", "size"))
    for c in ("剔低20", "剔低20_费后"):
        summ[c + "_年化"] = (1 + summ[c]) ** per - 1
    print(summ.to_string(float_format=lambda v: f"{v:+.4f}"))
    yy = df[df["区"] == "剔成交额最低30%"].groupby("year").agg(低10=("低10", lambda s: (1 + s).prod() - 1), 剔低20_费后=("剔低20_费后", lambda s: (1 + s).prod() - 1))
    print(yy.to_string(float_format=lambda v: f"{v:+.1%}"))
    summ.to_csv(OUT / "factors_avoid.csv", float_format="%.5f")
    yy.to_csv(OUT / "factors_avoid_yearly.csv", float_format="%.5f")
