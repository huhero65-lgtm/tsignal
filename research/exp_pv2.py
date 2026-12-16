"""量价因子合成选股：组合回测（2026-12-16，接 exp_pv.py）。

打分：选中的因子在股票池内取百分位秩（方向按 exp_pv 的 IC 符号，越“好”分越高），等权平均。
组合：每 5 个交易日调仓，买分数最高的 N 只等权；t 收盘打分，t+1 开盘成交。
  - 开盘涨停买不进（跳过，换下一只）；开盘跌停卖不出（继续拿到下次调仓）
  - 缓冲：已持有的只要还在前 2N 名就不卖（降换手）
  - 成本：单边 0.15%（佣金、印花税、滑点合计），按实际换手扣
对照：股票池等权（同样每 5 天调仓、开盘买卖，不扣成本）。
方案：A 九个负向因子（量价相关、MAX、换手波动、异常换手、波动、20 日反转、振幅、换手、5 日反转）；
      B = A + 非流动性；C 精简四个（量价相关、MAX、换手波动、20 日反转）；N = 30 / 50 / 100。
另：市值中性（每个市值五分组里各取 N/5 只）看收益是不是只来自小盘。
  在 research 目录下：python exp_pv2.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exp_pv as PV  # noqa: E402

COST = 0.0015
NEG9 = ["CPV20", "MAX20", "TSTD20", "ABNT", "VOL20", "REV20", "AMP20", "TURN20", "REV5"]
SETS = {"A 九因子": (NEG9, []), "B 九因子+非流动性": (NEG9, ["ILLIQ"]), "C 精简四因子": (["CPV20", "MAX20", "TSTD20", "REV20"], [])}


def score(F, neg, pos, t, ok):
    parts = []
    for k in neg:
        parts.append(1 - pd.Series(np.where(ok, F[k][t], np.nan)).rank(pct=True).to_numpy())
    for k in pos:
        parts.append(pd.Series(np.where(ok, F[k][t], np.nan)).rank(pct=True).to_numpy())
    s = np.nanmean(np.vstack(parts), axis=0)
    s[~ok] = np.nan
    return s


def run(W, F, U, dates, neg, pos, N, buffer=True, size_neutral=False):
    O = W["open"].to_numpy(); UO, DO = W["up_open"].to_numpy(), W["dn_open"].to_numpy()
    n = len(dates)
    rb = list(range(130, n - PV.STEP - 1, PV.STEP))
    held = np.array([], dtype=int)
    rec = []
    sizer = F["SIZE"]
    for t in rb:
        b, s = t + 1, t + 1 + PV.STEP
        ok = U[t] & np.isfinite(O[b])
        sc = score(F, neg, pos, t, ok)
        order = np.argsort(-np.nan_to_num(sc, nan=-1))
        valid = order[np.isfinite(sc[order])]
        if size_neutral:
            sz = pd.Series(np.where(ok, sizer[t], np.nan)).rank(pct=True).to_numpy()
            pick = []
            for qi in range(5):
                grp = [j for j in valid if np.isfinite(sz[j]) and min(int(sz[j] * 5), 4) == qi and not UO[b, j]]
                pick += grp[:N // 5]
            target = np.array(pick, dtype=int)
            keep = np.array([], dtype=int)
        else:
            rank_pos = {j: r for r, j in enumerate(valid)}
            keep = np.array([j for j in held if (rank_pos.get(j, 10**9) < 2 * N if buffer else rank_pos.get(j, 10**9) < N)], dtype=int)
            stuck = np.array([j for j in held if j not in set(keep) and DO[b, j]], dtype=int)
            keep = np.union1d(keep, stuck)
            need = N - len(keep)
            add = [j for j in valid if j not in set(keep) and not UO[b, j]][:max(need, 0)]
            target = np.union1d(keep, np.array(add, dtype=int)).astype(int)
        old = set(held.tolist()); new = set(target.tolist())
        turn = (len(new - old) + len(old - new)) / max(len(new), 1)
        fr = O[s, target] / O[b, target] - 1
        fr = np.where(np.isfinite(fr), fr, 0.0)
        bench_ok = U[t] & np.isfinite(O[s]) & np.isfinite(O[b]) & ~UO[b]
        bench = np.nanmean(O[s, bench_ok] / O[b, bench_ok] - 1)
        rec.append({"date": dates[t], "ret": fr.mean() - turn * COST, "gross": fr.mean(), "bench": bench, "turn": turn,
                    "size_pct": np.nanmean(pd.Series(np.where(ok, sizer[t], np.nan)).rank(pct=True).to_numpy()[target])})
        held = target
    return pd.DataFrame(rec)


def summarize(R, name):
    per = 244 / PV.STEP
    eq = (1 + R.ret).cumprod(); be = (1 + R.bench).cumprod()
    ex = R.ret - R.bench
    exq = (1 + ex).cumprod()
    yrs = len(R) / per
    by = R.groupby(R.date.str[:4]).apply(lambda g: pd.Series({"策略": (1 + g.ret).prod() - 1, "等权": (1 + g.bench).prod() - 1}))
    return {"方案": name, "年化": eq.iloc[-1] ** (1 / yrs) - 1, "等权年化": be.iloc[-1] ** (1 / yrs) - 1,
            "年化超额": ex.mean() * per, "超额IR": ex.mean() / ex.std() * np.sqrt(per), "最大回撤": (eq / eq.cummax() - 1).min(),
            "超额最大回撤": (exq / exq.cummax() - 1).min(), "单边换手/期": R.turn.mean() / 2, "跑赢等权年份": f"{(by['策略'] > by['等权']).sum()}/{len(by)}",
            "超额 2015-20": ex[R.date < "2021"].mean() * per, "超额 2021-26": ex[R.date >= "2021"].mean() * per,
            "持仓市值分位": R.size_pct.mean()}, by


def main():
    W, fc = PV.load()
    F = PV.factors(W, fc)
    U = PV.universe(W)
    dates = np.array(W["close"].index)
    res, years = [], {}
    for nm, (neg, pos) in SETS.items():
        for N in (30, 50, 100):
            R = run(W, F, U, dates, neg, pos, N)
            st, by = summarize(R, f"{nm}｜前{N}只")
            res.append(st); years[st["方案"]] = by
            if nm.startswith("A") and N == 50:
                R.to_csv(PV.OUT / "pv2_A50.csv", index=False)
    for nm in ("A 九因子",):
        neg, pos = SETS[nm]
        R = run(W, F, U, dates, neg, pos, 50, buffer=False)
        res.append(summarize(R, f"{nm}｜前50只｜不留缓冲")[0])
        R = run(W, F, U, dates, neg, pos, 50, size_neutral=True)
        st, by = summarize(R, f"{nm}｜前50只｜市值中性")
        res.append(st); years[st["方案"]] = by
    S = pd.DataFrame(res)
    S.to_csv(PV.OUT / "pv2_summary.csv", index=False, encoding="utf-8-sig")
    pd.set_option("display.width", 340); pd.set_option("display.max_columns", 20)
    print(S.round(4).to_string(index=False))
    Y = pd.concat({k: v["策略"] for k, v in years.items()}, axis=1)
    Y["等权"] = next(iter(years.values()))["等权"]
    Y.to_csv(PV.OUT / "pv2_yearly.csv", encoding="utf-8-sig")
    print(Y.round(3).to_string())


if __name__ == "__main__":
    main()
