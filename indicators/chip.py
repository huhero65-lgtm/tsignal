"""筹码分布（行情软件“筹码分布 / CYQ”的标准算法）及筹码特征。线上与研究共用（research/chip.py 只是转引）。

每天：旧筹码按当天换手率衰减（chips ×= 1 − 换手率），当天成交的筹码按换手率加入，
在当天最低价 ~ 最高价之间按三角形分布（峰值在当天均价）。价格格子取对数等距 240 格。
逐日输出：
- winner：获利盘比例（成本 ≤ 收盘价的筹码占比）
- cost_dev：（收盘价 − 平均成本）/ ATR
- conc：筹码集中度 =（95% 分位成本 − 5% 分位成本）/（两者之和），越小越集中
- above：收盘价上方 2 倍 ATR 内的筹码占比（套牢盘压力）
- below：收盘价下方 2 倍 ATR 内的筹码占比（获利盘 / 支撑）
"""
import numpy as np
from numba import njit

NB = 240


@njit(cache=True)
def chip_dist(h, l, c, avgp, turn, atr):
    n = len(c)
    lo = np.inf; hi = 0.0
    for i in range(n):
        if l[i] > 0 and l[i] < lo:
            lo = l[i]
        if h[i] > hi:
            hi = h[i]
    lo *= 0.9; hi *= 1.1
    grid = np.exp(np.linspace(np.log(lo), np.log(hi), NB))
    chips = np.zeros(NB)
    winner = np.full(n, np.nan); cost_dev = np.full(n, np.nan); conc = np.full(n, np.nan)
    above = np.full(n, np.nan); below = np.full(n, np.nan)
    started = False
    for i in range(n):
        t = turn[i]
        if not (t > 0) or not (h[i] >= l[i]) or l[i] <= 0:
            continue
        t = min(t, 0.9)
        # 当天分布：三角形，[l, h]，峰值 avgp
        add = np.zeros(NB)
        pk = min(max(avgp[i], l[i]), h[i])
        tot = 0.0
        for j in range(NB):
            p = grid[j]
            if p < l[i] or p > h[i]:
                continue
            if h[i] == l[i]:
                w = 1.0
            elif p <= pk:
                w = (p - l[i]) / (pk - l[i]) if pk > l[i] else 1.0
            else:
                w = (h[i] - p) / (h[i] - pk) if h[i] > pk else 1.0
            w = max(w, 1e-6)
            add[j] = w; tot += w
        if tot == 0:
            # 价格区间小于一格：放到最近的格子
            j = np.argmin(np.abs(grid - c[i])); add[j] = 1.0; tot = 1.0
        if not started:
            chips = add / tot
            started = True
        else:
            chips = chips * (1 - t) + t * add / tot
        s = chips.sum()
        if s <= 0:
            continue
        cw = 0.0; avg = 0.0; ab = 0.0; be = 0.0
        a = atr[i]
        for j in range(NB):
            p = grid[j]; w = chips[j] / s
            avg += p * w
            if p <= c[i]:
                cw += w
            if a > 0:
                if c[i] < p <= c[i] + 2 * a:
                    ab += w
                elif c[i] - 2 * a <= p <= c[i]:
                    be += w
        # 5% / 95% 分位
        acc = 0.0; p05 = grid[0]; p95 = grid[NB - 1]; got05 = False
        for j in range(NB):
            acc += chips[j] / s
            if not got05 and acc >= 0.05:
                p05 = grid[j]; got05 = True
            if acc >= 0.95:
                p95 = grid[j]
                break
        winner[i] = cw
        if a > 0:
            cost_dev[i] = (c[i] - avg) / a
            above[i] = ab; below[i] = be
        conc[i] = (p95 - p05) / (p95 + p05)
    return winner, cost_dev, conc, above, below, grid, chips


def chip_features(h, l, c, avgp, turn, atr):
    """逐日筹码特征（不含最后一天的分布）。"""
    w, d, k, a, b, _, _ = chip_dist(h, l, c, avgp, turn, atr)
    return w, d, k, a, b
