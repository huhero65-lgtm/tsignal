"""量价避雷 + 小市值：参数优化（2026-12-16，接 exp_pv3）。用 2016-2020 挑参数，2021-2026 只用来检验。

基准方案（exp_pv3 E2）：九因子合成分前 70%（剔除最差 30%）里流通市值最小 100 只，每 5 天调仓，已持有在前 2N 名内不卖。
一、网格：保留比例 60/70/80%、持股 50/100/200、调仓 5/10/20 天、缓冲 1.5/2/3 倍。
二、在选中的参数上再加：价格 ≥ 3 元、成交额门槛 5000 万、剔除流通市值最小的 2% / 5%、按合成分加权、
    波动率控制仓位（近 12 期年化波动超过 20% / 25% 时按比例减仓，现金 0 收益）、1 月 / 4 月空仓（年报季小盘踩雷）。
口径同 exp_pv2：收盘打分、次日开盘成交，开盘涨停买不进 / 跌停卖不出，单边 0.15% 成本。
  在 research 目录下：python exp_pv4.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exp_pv as PV  # noqa: E402
import exp_pv2 as P2  # noqa: E402

COST = 0.0015


def composite(F, U):
    """逐个因子累加，省内存（用完的因子就删掉）。"""
    tot = np.zeros(U.shape, dtype=np.float32); cnt = np.zeros(U.shape, dtype=np.float32)
    for k in P2.NEG9:
        a = np.where(U, F.pop(k), np.nan)
        r = (1 - pd.DataFrame(a).rank(axis=1, pct=True).to_numpy()).astype(np.float32)
        del a
        m = np.isfinite(r)
        tot += np.where(m, r, 0); cnt += m
        del r, m
    s = np.where(cnt > 0, tot / np.maximum(cnt, 1), np.nan)
    s[~U] = np.nan
    return pd.DataFrame(s).rank(axis=1, pct=True).to_numpy().astype(np.float32)


def run(ctx, keep=0.7, N=100, step=5, buf=2.0, min_px=0.0, min_amt=3e7, drop_small=0.0, weight="eq", months_off=(), stop=None):
    O, UO, DO, SC, SZ, RAW, AMT, U, dates = (ctx[k] for k in ("O", "UO", "DO", "SC", "SZ", "RAW", "AMT", "U", "dates"))
    n = len(dates)
    held = np.array([], dtype=int)
    rec = []
    for t in range(130, n - step - 1, step):
        b, s = t + 1, t + 1 + step
        mon = int(dates[b][5:7])
        ok = U[t] & np.isfinite(O[b]) & (AMT[t] >= min_amt) & (RAW[t] >= min_px) & np.isfinite(SZ[t])
        bok = U[t] & np.isfinite(O[s]) & np.isfinite(O[b]) & ~UO[b]
        bench = np.nanmean(O[s, bok] / O[b, bok] - 1)
        if mon in months_off:
            sold = len(held)
            rec.append({"date": dates[t], "ret": -COST * (1 if sold else 0), "bench": bench, "turn": 1.0 if sold else 0.0, "on": 0})
            held = np.array([], dtype=int)
            continue
        if drop_small > 0:
            szr = pd.Series(np.where(ok, SZ[t], np.nan)).rank(pct=True).to_numpy()
            ok &= szr > drop_small
        elig = ok & (SC[t] > 1 - keep)
        idx = np.where(elig)[0]
        order = idx[np.argsort(SZ[t, idx])]
        pos = {j: r for r, j in enumerate(order)}
        kept = [j for j in held if pos.get(j, 10**9) < buf * N or DO[b, j]]
        add = [j for j in order if j not in set(kept) and not UO[b, j]][:max(N - len(kept), 0)]
        target = np.array(sorted(set(kept) | set(add)), dtype=int)
        old, new = set(held.tolist()), set(target.tolist())
        turn = (len(new - old) + len(old - new)) / max(len(new), 1)
        fr = O[s, target] / O[b, target] - 1
        if stop:                                            # 持有期内盘中跌破本期买入价 stop 就卖，剩下几天拿现金
            L = ctx["L"]
            for k, j in enumerate(target):
                sl = O[b, j] * (1 - stop)
                for d in range(b, s):
                    if np.isfinite(L[d, j]) and L[d, j] <= sl:
                        if d > b and ctx["DOd"][d, j] and L[d, j] >= O[d, j] * 0.999:
                            continue                       # 一字跌停卖不出
                        px = min(O[d, j], sl) if d > b else sl
                        fr[k] = px / O[b, j] - 1 - COST
                        break
        fr = np.where(np.isfinite(fr), fr, 0.0)
        if weight == "score":
            w = np.nan_to_num(SC[t, target], nan=0.5); w = w / w.sum()
            r = float((w * fr).sum())
        else:
            r = float(fr.mean())
        rec.append({"date": dates[t], "ret": r - turn * COST, "bench": bench, "turn": turn, "on": 1})
        held = target
    return pd.DataFrame(rec), step


def voltarget(R, step, target):
    per = 244 / step
    vol = R.ret.rolling(12, min_periods=8).std().shift(1) * np.sqrt(per)
    scale = (target / vol).clip(upper=1.0).fillna(1.0)
    out = R.copy()
    out["ret"] = R.ret * scale
    out["on"] = scale
    return out


def stats(R, step, name):
    per = 244 / step
    def seg(g):
        if not len(g):
            return np.nan, np.nan, np.nan
        eq = (1 + g.ret).cumprod(); yrs = len(g) / per
        ex = g.ret - g.bench
        return eq.iloc[-1] ** (1 / yrs) - 1, ex.mean() * per, (eq / eq.cummax() - 1).min()
    a = seg(R); i = seg(R[R.date < "2021"]); o = seg(R[R.date >= "2021"])
    ex = R.ret - R.bench
    by = R.groupby(R.date.str[:4]).apply(lambda g: (1 + g.ret).prod() - (1 + g.bench).prod())
    return {"方案": name, "年化": a[0], "年化超额": a[1], "超额IR": ex.mean() / ex.std() * np.sqrt(per), "最大回撤": a[2],
            "样本内年化": i[0], "样本内超额": i[1], "样本外年化": o[0], "样本外超额": o[1], "样本外回撤": o[2],
            "跑赢年份": f"{(by > 0).sum()}/{len(by)}", "换手/期": R.turn.mean() / 2, "平均仓位": R.on.mean()}


def main():
    import gc
    from exp_dbl3 import raw_panel
    W = PV.H.load_panel(PV.LOC, PV.FET)
    rc, fc = raw_panel(PV.LOC, PV.FET, W["close"].index, W["close"].columns)
    raw = np.nan_to_num(rc.to_numpy(), nan=0.0).astype(np.float32); del rc
    F = PV.factors(W, fc); del fc
    for k in ("REV20", "MOM", "ILLIQ"):
        if k not in P2.NEG9:
            F.pop(k, None)
    U = PV.universe(W)
    dates = np.array(W["close"].index)
    size = F.pop("SIZE").astype(np.float32)
    sc = composite(F, U); del F; gc.collect()
    ctx = {"O": W["open"].to_numpy(), "UO": W["up_open"].to_numpy(), "DO": W["dn_open"].to_numpy(), "SC": sc,
           "SZ": size, "RAW": raw, "AMT": W["amt"].rolling(20, min_periods=15).mean().to_numpy().astype(np.float32),
           "U": U, "dates": dates, "L": W["low"].to_numpy(), "DOd": W["dn_open"].to_numpy()}
    del W; gc.collect()
    print("合成分算好", flush=True)
    if "--part2" in sys.argv:
        return part2(ctx)
    if "--part3" in sys.argv:
        return part3(ctx)
    grid = []
    for keep in (0.6, 0.7, 0.8):
        for N in (50, 100, 200):
            for step in (5, 10, 20):
                for buf in (1.5, 2.0, 3.0):
                    R, st = run(ctx, keep, N, step, buf)
                    grid.append(stats(R, st, f"保留{int(keep*100)}% 持{N} 每{step}天 缓冲{buf}"))
    G = pd.DataFrame(grid)
    G.to_csv(PV.OUT / "pv4_grid.csv", index=False, encoding="utf-8-sig")
    pd.set_option("display.width", 360); pd.set_option("display.max_columns", 20); pd.set_option("display.max_rows", 100)
    cols = ["方案", "年化", "年化超额", "超额IR", "最大回撤", "样本内年化", "样本内超额", "样本外年化", "样本外超额", "样本外回撤", "跑赢年份", "换手/期"]
    print("按样本内超额排序前 15：")
    print(G.sort_values("样本内超额", ascending=False)[cols].head(15).round(4).to_string(index=False), flush=True)
    for dim in ("保留", "持", "每", "缓冲"):
        G[dim] = G["方案"].str.extract(rf"{dim}([0-9.]+)")[0]
        print(G.groupby(dim)[["样本内超额", "样本外超额", "最大回撤"]].mean().round(4).to_string(), flush=True)


def part2(ctx):
    base = dict(keep=0.8, N=100, step=5, buf=2.0)
    res = []
    R0, st = run(ctx, **base)
    res.append(stats(R0, st, "基准：保留80% 持100 每5天 缓冲2"))
    for nm, kw in (("价格 ≥ 3 元", dict(min_px=3.0)), ("成交额 ≥ 5000 万", dict(min_amt=5e7)), ("剔除市值最小 2%", dict(drop_small=0.02)),
                   ("剔除市值最小 5%", dict(drop_small=0.05)), ("按合成分加权", dict(weight="score")),
                   ("1 月空仓", dict(months_off=(1,))), ("4 月空仓", dict(months_off=(4,))), ("1 月和 4 月空仓", dict(months_off=(1, 4))),
                   ("持 200 只", dict(N=200)), ("持 50 只", dict(N=50))):
        R, st = run(ctx, **{**base, **kw})
        res.append(stats(R, st, nm))
    for tv in (0.20, 0.25, 0.30):
        res.append(stats(voltarget(R0, 5, tv), 5, f"波动率控制仓位（目标年化波动 {int(tv*100)}%）"))
    R, st = run(ctx, **{**base, "min_px": 3.0, "drop_small": 0.02})
    res.append(stats(R, st, "价格 ≥ 3 元 + 剔除市值最小 2%"))
    S = pd.DataFrame(res)
    S.to_csv(PV.OUT / "pv4_part2.csv", index=False, encoding="utf-8-sig")
    pd.set_option("display.width", 360); pd.set_option("display.max_columns", 20)
    print(S.round(4).to_string(index=False))
    by = R0.groupby(R0.date.str[:4]).apply(lambda g: pd.Series({"策略": (1 + g.ret).prod() - 1, "等权": (1 + g.bench).prod() - 1}))
    print(by.round(3).to_string())
    R0.to_csv(PV.OUT / "pv4_base.csv", index=False)


def part3(ctx):
    base = dict(keep=0.8, N=100, step=5, buf=2.0, months_off=(1,))
    res = []
    for nm, kw in (("定稿：保留80% 持100 每5天 1月空仓", {}), ("+ 4 月也空仓", dict(months_off=(1, 4))),
                   ("+ 个股止损：本周跌破买入价 8%", dict(stop=0.08)), ("+ 个股止损 12%", dict(stop=0.12)), ("+ 个股止损 15%", dict(stop=0.15)),
                   ("持 50 只（1 月空仓）", dict(N=50)), ("持 200 只（1 月空仓）", dict(N=200))):
        R, st = run(ctx, **{**base, **kw})
        res.append(stats(R, st, nm))
        if not kw:
            R.to_csv(PV.OUT / "pv4_final.csv", index=False)
            by = R.groupby(R.date.str[:4]).apply(lambda g: pd.Series({"策略": (1 + g.ret).prod() - 1, "等权": (1 + g.bench).prod() - 1}))
    S = pd.DataFrame(res)
    S.to_csv(PV.OUT / "pv4_part3.csv", index=False, encoding="utf-8-sig")
    pd.set_option("display.width", 360); pd.set_option("display.max_columns", 20)
    print(S.round(4).to_string(index=False))
    print(by.round(3).to_string())


if __name__ == "__main__":
    main()
