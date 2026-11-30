"""研究用缠论结构计算（在 indicators/core.py 的 chan2_events 基础上扩展输出）。

chan_struct(h, l, c, min_gap) 逐根返回：
- top_kind / bot_kind：当天确认的笔终点顶 / 底及类型（-1 无；0 普通；1 一类（背驰）；2 二类；3 三类）
- area_ratio：刚结束这一笔的 MACD 面积 / 上一同向笔面积（无则 nan）
- speed_ratio：刚结束这一笔的力度（幅度 / K 线数）/ 上一同向笔力度（无则 nan）
- zg / zd：截至当天最近一个中枢（最近三笔重叠区间）的上沿 / 下沿（无则 nan）
- stroke_dir：当天所在的笔方向（最近一个笔端点是底 → 1 向上；是顶 → -1 向下；无 → 0）
min_gap：两个相反分型之间至少隔几根合并 K 线（原算法 4；新笔可放宽到 3）。
"""
import numpy as np
from numba import njit


@njit(cache=True)
def _ema(x, span):
    a = 2.0 / (span + 1.0)
    out = np.empty_like(x)
    out[0] = x[0]
    for i in range(1, len(x)):
        out[i] = a * x[i] + (1 - a) * out[i - 1]
    return out


@njit(cache=True)
def chan_struct(h, l, c, min_gap=4, ratio=0.8):
    n = len(h)
    dif = _ema(c, 12) - _ema(c, 26)
    hist = dif - _ema(dif, 9)
    top_kind = np.full(n, -1, np.int64); bot_kind = np.full(n, -1, np.int64)
    area_ratio = np.full(n, np.nan); speed_ratio = np.full(n, np.nan)
    zg_arr = np.full(n, np.nan); zd_arr = np.full(n, np.nan); sdir = np.zeros(n, np.int64)
    mh = np.empty(n); ml = np.empty(n); mend = np.empty(n, np.int64)
    mh[0] = h[0]; ml[0] = l[0]; mend[0] = 0; m = 1
    pt = np.empty(n, np.int64); pm = np.empty(n, np.int64); pp = np.empty(n); pi = np.empty(n, np.int64)
    k = 0
    flag_sell2 = False; flag_buy2 = False
    cur_zg = np.nan; cur_zd = np.nan; cur_dir = 0
    for i in range(1, n):
        ph, pl = mh[m - 1], ml[m - 1]
        merged = (h[i] <= ph and l[i] >= pl) or (h[i] >= ph and l[i] <= pl)
        if merged:
            up = True if m < 2 else mh[m - 1] > mh[m - 2]
            if up:
                if h[i] >= ph:
                    mend[m - 1] = i
                mh[m - 1] = max(ph, h[i]); ml[m - 1] = max(pl, l[i])
            else:
                if l[i] <= pl:
                    mend[m - 1] = i
                mh[m - 1] = min(ph, h[i]); ml[m - 1] = min(pl, l[i])
        else:
            mh[m] = h[i]; ml[m] = l[i]; mend[m] = i; m += 1
        if not merged and m >= 3:
            a, b, cc = m - 3, m - 2, m - 1
            typ = 0
            if mh[b] > mh[a] and mh[b] > mh[cc]:
                typ = 1
            elif ml[b] < ml[a] and ml[b] < ml[cc]:
                typ = -1
            if typ != 0:
                price = mh[b] if typ == 1 else ml[b]
                idx = mend[b]
                new_stroke = False
                if k == 0:
                    pt[0] = typ; pm[0] = b; pp[0] = price; pi[0] = idx; k = 1
                elif pt[k - 1] == typ:
                    if (typ == 1 and price > pp[k - 1]) or (typ == -1 and price < pp[k - 1]):
                        pm[k - 1] = b; pp[k - 1] = price; pi[k - 1] = idx
                        new_stroke = k >= 2
                else:
                    if b - pm[k - 1] >= min_gap and not ((typ == 1 and price <= pp[k - 1]) or (typ == -1 and price >= pp[k - 1])):
                        pt[k] = typ; pm[k] = b; pp[k] = price; pi[k] = idx; k += 1
                        new_stroke = True
                if new_stroke and k >= 2:
                    s0, s1 = pi[k - 2], pi[k - 1]
                    area = 0.0
                    for j in range(s0, s1 + 1):
                        v = hist[j]
                        if (typ == 1 and v > 0) or (typ == -1 and v < 0):
                            area += abs(v)
                    spd = abs(pp[k - 1] - pp[k - 2]) / max(s1 - s0, 1)
                    kind = 0
                    if k >= 4:
                        q0, q1 = pi[k - 4], pi[k - 3]
                        parea = 0.0
                        for j in range(q0, q1 + 1):
                            v = hist[j]
                            if (typ == 1 and v > 0) or (typ == -1 and v < 0):
                                parea += abs(v)
                        pspd = abs(pp[k - 3] - pp[k - 4]) / max(q1 - q0, 1)
                        if parea > 0:
                            area_ratio[i] = area / parea
                        if pspd > 0:
                            speed_ratio[i] = spd / pspd
                        newext = (typ == 1 and pp[k - 1] > pp[k - 3]) or (typ == -1 and pp[k - 1] < pp[k - 3])
                        if newext and parea > 0 and area < ratio * parea:
                            kind = 1
                        elif not newext:
                            if (typ == 1 and flag_sell2) or (typ == -1 and flag_buy2):
                                kind = 2
                        if kind == 0 and k >= 5:
                            zg = 1e18; zd = -1e18
                            for s in range(k - 5, k - 2):
                                hi_ = max(pp[s], pp[s + 1]); lo_ = min(pp[s], pp[s + 1])
                                zg = min(zg, hi_); zd = max(zd, lo_)
                            if zg > zd:
                                if typ == 1 and pp[k - 2] < zd and pp[k - 1] < zd:
                                    kind = 3
                                elif typ == -1 and pp[k - 2] > zg and pp[k - 1] > zg:
                                    kind = 3
                    if typ == 1:
                        flag_sell2 = kind == 1
                        top_kind[i] = kind
                    else:
                        flag_buy2 = kind == 1
                        bot_kind[i] = kind
                    # 更新最近中枢：最近三笔（四个端点）的重叠区间
                    if k >= 4:
                        zg = 1e18; zd = -1e18
                        for s in range(k - 4, k - 1):
                            hi_ = max(pp[s], pp[s + 1]); lo_ = min(pp[s], pp[s + 1])
                            zg = min(zg, hi_); zd = max(zd, lo_)
                        if zg > zd:
                            cur_zg = zg; cur_zd = zd
                    cur_dir = -1 if typ == 1 else 1
        zg_arr[i] = cur_zg; zd_arr[i] = cur_zd; sdir[i] = cur_dir
    return top_kind, bot_kind, area_ratio, speed_ratio, zg_arr, zd_arr, sdir
