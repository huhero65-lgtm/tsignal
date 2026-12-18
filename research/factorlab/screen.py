"""筛选漏斗。门槛在跑之前写死（2026-12-18），只看样本内（2016–2021）；样本外只在最后验证时看一次。

第 1 关 显著：|t5 样本内| ≥ 3（5 日 RankIC，不重叠取样；测的因子多，门槛比常用的 2 高）
第 2 关 稳定：样本内 6 年里至少 5 年 IC 方向和全期一致
第 3 关 独立：市值 + 行业中性后，IC 同向且 |t| ≥ 2（不是“换了名字的小盘股 / 某个行业”）
第 4 关 能落地（满足一条即可）：
        选股：好的一头（前 10%）5 日超额 − 换手 × 往返费用 0.35% > 0
        避雷：差的一头（后 10%）5 日超额 ≤ −0.3%
第 5 关 不重复：按样本内 |ICIR| 从高到低挑，和已入选因子的截面排名相关 |ρ| > 0.7 的不要
"""
import numpy as np
import pandas as pd

GATES = {"t": 3.0, "years": 5, "neutral_t": 2.0, "cost_rt": 0.0035, "avoid": -0.003, "corr": 0.7}


def gates_1_4(rep):
    r = rep.copy()
    sgn = np.sign(r["IC5_样本内"])
    r["关1显著"] = r["t5_样本内"].abs() >= GATES["t"]
    r["关2稳定"] = r["逐年同向"] >= GATES["years"]
    r["关3独立"] = (np.sign(r["中性IC5_样本内"]) == sgn) & (r["中性t5_样本内"].abs() >= GATES["neutral_t"])
    r["选股净"] = r["好组5_样本内"] - r["好组5日换手"].fillna(1) * GATES["cost_rt"]
    r["可选股"] = r["选股净"] > 0
    r["可避雷"] = r["差组5_样本内"] <= GATES["avoid"]
    r["关4落地"] = r["可选股"].fillna(False) | r["可避雷"].fillna(False)
    ok = r["覆盖"] >= 0.5
    r["过1-4关"] = ok & r["关1显著"] & r["关2稳定"] & r["关3独立"] & r["关4落地"]
    return r


def gate_5(r, ranks, rows):
    """ranks(name) → 存下来的排名（只取 rows 那些天）；返回入选名单和被谁挡掉。"""
    cand = r[r["过1-4关"]].copy()
    cand["absIR"] = cand["ICIR5_样本内"].abs()
    cand = cand.sort_values("absIR", ascending=False)
    kept, blocked, cache = [], {}, {}

    def get(k):
        if k not in cache:
            x = ranks(k)[rows].astype(np.float64)
            x = x - np.nanmean(x, axis=1, keepdims=True)
            cache[k] = x
        return cache[k]

    for k in cand["因子"]:
        a = get(k)
        worst, who = 0.0, None
        for j in kept:
            b = cache[j]
            m = np.isfinite(a) & np.isfinite(b)
            num = np.nansum(np.where(m, a * b, 0), axis=1)
            den = np.sqrt(np.nansum(np.where(m, a * a, 0), axis=1) * np.nansum(np.where(m, b * b, 0), axis=1))
            rho = np.nanmean(np.where(den > 0, num / np.where(den > 0, den, 1), np.nan))
            if abs(rho) > abs(worst):
                worst, who = rho, j
            if abs(rho) > GATES["corr"]:
                break
        if abs(worst) > GATES["corr"]:
            blocked[k] = (who, worst)
            del cache[k]
        else:
            kept.append(k)
    out = r.copy()
    out["关5入选"] = out["因子"].isin(kept)
    out["被谁挡掉"] = out["因子"].map(lambda k: f"{blocked[k][0]}（ρ={blocked[k][1]:+.2f}）" if k in blocked else "")
    return out, kept
