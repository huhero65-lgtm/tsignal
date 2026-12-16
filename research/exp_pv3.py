"""量价合成因子：为什么“只买分数最高的”跑输等权，换成“剔除最差的 + 小市值”（2026-12-16，接 exp_pv2）。
1) 合成分（A 九因子）十分组：每组相对股票池等权的年化超额、平均市值分位。
2) 组合（每 5 天调仓、开盘成交、涨停买不进 / 跌停卖不出、单边 0.15% 成本、已持有在前 2N 名内不卖）：
   D  剔除合成分最差的 20% 后的全部股票等权（衡量“避开差股票”本身值多少，实际持不了这么多）
   E  合成分前 50% 里流通市值最小的 N 只
   E2 合成分前 70% 里流通市值最小的 N 只
   G  不打分，流通市值最小的 N 只（对照：小盘本身）
   N = 50 / 100。
  在 research 目录下：python exp_pv3.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exp_pv as PV  # noqa: E402
import exp_pv2 as P2  # noqa: E402


def run(W, F, U, dates, mode, N, cut=0.5):
    O = W["open"].to_numpy(); UO, DO = W["up_open"].to_numpy(), W["dn_open"].to_numpy()
    n = len(dates)
    held = np.array([], dtype=int)
    rec = []
    for t in range(130, n - PV.STEP - 1, PV.STEP):
        b, s = t + 1, t + 1 + PV.STEP
        ok = U[t] & np.isfinite(O[b])
        sc = P2.score(F, P2.NEG9, [], t, ok)
        scr = pd.Series(sc).rank(pct=True).to_numpy()
        size = np.where(ok, F["SIZE"][t], np.nan)
        if mode == "D":
            target = np.where(ok & (scr > 0.2) & ~UO[b])[0]
            keep_rule = None
        else:
            elig = ok & np.isfinite(size) & (scr > (1 - cut) if mode in ("E", "E2") else ok)
            order = np.where(elig)[0][np.argsort(size[elig])]
            rank_pos = {j: r for r, j in enumerate(order)}
            keep = [j for j in held if rank_pos.get(j, 10**9) < 2 * N or DO[b, j]]
            add = [j for j in order if j not in set(keep) and not UO[b, j]][:max(N - len(keep), 0)]
            target = np.array(sorted(set(keep) | set(add)), dtype=int)
        old, new = set(held.tolist()), set(target.tolist())
        turn = (len(new - old) + len(old - new)) / max(len(new), 1)
        fr = O[s, target] / O[b, target] - 1
        fr = np.where(np.isfinite(fr), fr, 0.0)
        bok = U[t] & np.isfinite(O[s]) & np.isfinite(O[b]) & ~UO[b]
        rec.append({"date": dates[t], "ret": fr.mean() - turn * P2.COST, "bench": np.nanmean(O[s, bok] / O[b, bok] - 1), "turn": turn,
                    "size_pct": np.nanmean(pd.Series(size).rank(pct=True).to_numpy()[target])})
        held = target
    return pd.DataFrame(rec)


def main():
    W, fc = PV.load()
    F = PV.factors(W, fc)
    U = PV.universe(W)
    dates = np.array(W["close"].index)
    O = W["open"].to_numpy(); UO = W["up_open"].to_numpy()
    # 十分组
    rows = []
    for t in range(130, len(dates) - PV.STEP - 1, PV.STEP):
        b, s = t + 1, t + 1 + PV.STEP
        fr = O[s] / O[b] - 1
        ok = U[t] & np.isfinite(fr) & ~UO[b]
        sc = P2.score(F, P2.NEG9, [], t, ok)
        r = pd.Series(sc).rank(pct=True).to_numpy()
        szr = pd.Series(np.where(ok, F["SIZE"][t], np.nan)).rank(pct=True).to_numpy()
        mu = np.nanmean(fr[ok])
        for d in range(10):
            m = ok & (r > d / 10) & (r <= (d + 1) / 10)
            rows.append({"date": dates[t], "dec": d + 1, "ex": np.nanmean(fr[m]) - mu, "sz": np.nanmean(szr[m])})
    Dd = pd.DataFrame(rows)
    per = 244 / PV.STEP
    dec = Dd.groupby("dec").agg(年化超额=("ex", lambda x: x.mean() * per), 市值分位=("sz", "mean"))
    dec["2015-20"] = Dd[Dd.date < "2021"].groupby("dec").ex.mean() * per
    dec["2021-26"] = Dd[Dd.date >= "2021"].groupby("dec").ex.mean() * per
    print("合成分十分组（1 = 最差，10 = 最好）：\n", dec.round(4).to_string())
    dec.to_csv(PV.OUT / "pv3_deciles.csv", encoding="utf-8-sig")
    res, years = [], {}
    for nm, mode, N, cut in (("D 剔除最差 20% 全部等权", "D", 0, 0), ("E 前50%里市值最小50只", "E", 50, 0.5), ("E 前50%里市值最小100只", "E", 100, 0.5),
                             ("E2 前70%里市值最小50只", "E2", 50, 0.7), ("E2 前70%里市值最小100只", "E2", 100, 0.7),
                             ("G 市值最小50只（不打分）", "G", 50, 0), ("G 市值最小100只（不打分）", "G", 100, 0)):
        R = run(W, F, U, dates, mode, N, cut)
        st, by = P2.summarize(R, nm)
        res.append(st); years[nm] = by["策略"]
        R.to_csv(PV.OUT / f"pv3_{mode}{N}{int(cut*100)}.csv", index=False)
    S = pd.DataFrame(res)
    S.to_csv(PV.OUT / "pv3_summary.csv", index=False, encoding="utf-8-sig")
    pd.set_option("display.width", 340); pd.set_option("display.max_columns", 20)
    print(S.round(4).to_string(index=False))
    Y = pd.DataFrame(years); Y["等权"] = by["等权"]
    Y.to_csv(PV.OUT / "pv3_yearly.csv", encoding="utf-8-sig")
    print(Y.round(3).to_string())


if __name__ == "__main__":
    main()
