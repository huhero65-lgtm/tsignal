"""缠论 v2：分型 → 笔 → 中枢 → 背驰 / 三类买卖点。逐根K线推进，只用当时已确认的结构（无未来函数）。

笔的规则（新笔）：
  - 先做包含处理；顶分型、底分型交替；
  - 相邻异类分型之间至少隔 4 根合并K线（中间分型K线不共用）；顶高于底；
  - 同类分型出现更极端的值时，延伸上一笔（替换最后一个端点）。
  - 新端点在分型第 3 根K线收盘时确认，此刻就产生事件。

事件（顶部，底部镜像）：
  一卖：向上笔结束，创新高但这一笔 MACD 红柱面积 < 上一向上笔的 0.8（背驰）
  二卖：一卖之后的下一个向上笔，没创新高
  三卖：最近三笔形成中枢 [ZD, ZG]，价格向下离开中枢后，反抽的向上笔高点 < ZD
  普通笔顶：其他向上笔结束
"""
import numpy as np
from numba import njit

W_PLAIN, W_1, W_2, W_3 = 25.0, 60.0, 45.0, 50.0


@njit(cache=True)
def _ema(x, span):
    a = 2.0 / (span + 1.0)
    out = np.empty_like(x)
    out[0] = x[0]
    for i in range(1, len(x)):
        out[i] = a * x[i] + (1 - a) * out[i - 1]
    return out


@njit(cache=True)
def chan2_events(h, l, c, w_plain=W_PLAIN, w1=W_1, w2=W_2, w3=W_3, ratio=0.8):
    """返回 (top_w, bot_w, kind_top, kind_bot)：当天确认的顶 / 底事件权重和类型（1/2/3 类，0 普通，-1 无）。"""
    n = len(h)
    dif = _ema(c, 12) - _ema(c, 26)
    hist = dif - _ema(dif, 9)
    top_w = np.zeros(n); bot_w = np.zeros(n)
    kt = np.full(n, -1, np.int64); kb = np.full(n, -1, np.int64)
    mh = np.empty(n); ml = np.empty(n); mend = np.empty(n, np.int64)   # 合并K线高低点、最后一根原始K线
    mh[0] = h[0]; ml[0] = l[0]; mend[0] = 0; m = 1
    # 笔端点
    pt = np.empty(n, np.int64)      # 类型 1 顶 / -1 底
    pm = np.empty(n, np.int64)      # 合并K线序号
    pp = np.empty(n)                # 价格
    pi = np.empty(n, np.int64)      # 原始K线序号（极值所在）
    k = 0
    last_one_sell_top = -1.0; last_one_buy_bot = -1.0
    flag_sell2 = False; flag_buy2 = False
    for i in range(1, n):
        ph, pl = mh[m - 1], ml[m - 1]
        if (h[i] <= ph and l[i] >= pl) or (h[i] >= ph and l[i] <= pl):
            up = True if m < 2 else mh[m - 1] > mh[m - 2]
            if up:
                if h[i] >= ph:
                    mend[m - 1] = i
                mh[m - 1] = max(ph, h[i]); ml[m - 1] = max(pl, l[i])
            else:
                if l[i] <= pl:
                    mend[m - 1] = i
                mh[m - 1] = min(ph, h[i]); ml[m - 1] = min(pl, l[i])
            continue
        mh[m] = h[i]; ml[m] = l[i]; mend[m] = i; m += 1
        if m < 3:
            continue
        a, b, cc = m - 3, m - 2, m - 1
        typ = 0
        if mh[b] > mh[a] and mh[b] > mh[cc]:
            typ = 1
        elif ml[b] < ml[a] and ml[b] < ml[cc]:
            typ = -1
        if typ == 0:
            continue
        price = mh[b] if typ == 1 else ml[b]
        idx = mend[b]
        new_stroke = False
        if k == 0:
            pt[0] = typ; pm[0] = b; pp[0] = price; pi[0] = idx; k = 1
            continue
        if pt[k - 1] == typ:
            if (typ == 1 and price > pp[k - 1]) or (typ == -1 and price < pp[k - 1]):
                pm[k - 1] = b; pp[k - 1] = price; pi[k - 1] = idx
                new_stroke = k >= 2        # 上一笔延伸，视为该笔在此刻再次结束
            else:
                continue
        else:
            if b - pm[k - 1] < 4:
                continue
            if (typ == 1 and price <= pp[k - 1]) or (typ == -1 and price >= pp[k - 1]):
                continue
            pt[k] = typ; pm[k] = b; pp[k] = price; pi[k] = idx; k += 1
            new_stroke = True
        if not new_stroke or k < 2:
            continue
        # 刚结束的一笔：pi[k-2] → pi[k-1]
        s0, s1 = pi[k - 2], pi[k - 1]
        area = 0.0
        for j in range(s0, s1 + 1):
            v = hist[j]
            if (typ == 1 and v > 0) or (typ == -1 and v < 0):
                area += abs(v)
        w = w_plain; kind = 0
        if k >= 4:
            q0, q1 = pi[k - 4], pi[k - 3]      # 上一笔同向笔
            parea = 0.0
            for j in range(q0, q1 + 1):
                v = hist[j]
                if (typ == 1 and v > 0) or (typ == -1 and v < 0):
                    parea += abs(v)
            newext = (typ == 1 and pp[k - 1] > pp[k - 3]) or (typ == -1 and pp[k - 1] < pp[k - 3])
            if newext and parea > 0 and area < ratio * parea:
                w = w1; kind = 1
            elif not newext:
                if typ == 1 and flag_sell2:
                    w = w2; kind = 2
                elif typ == -1 and flag_buy2:
                    w = w2; kind = 2
            # 中枢：此前三笔 pi[k-5..k-2]
            if kind == 0 and k >= 5:
                zg = 1e18; zd = -1e18
                for s in range(k - 5, k - 2):
                    hi_ = max(pp[s], pp[s + 1]); lo_ = min(pp[s], pp[s + 1])
                    zg = min(zg, hi_); zd = max(zd, lo_)
                if zg > zd:
                    if typ == 1 and pp[k - 2] < zd and pp[k - 1] < zd:
                        w = w3; kind = 3
                    elif typ == -1 and pp[k - 2] > zg and pp[k - 1] > zg:
                        w = w3; kind = 3
        if typ == 1:
            flag_sell2 = kind == 1
            top_w[i] = w; kt[i] = kind
        else:
            flag_buy2 = kind == 1
            bot_w[i] = w; kb[i] = kind
    return top_w, bot_w, kt, kb


def score_chan2(g, weights=None, ratio=0.8):
    """g 为 indicators.base_features 的输出。分数 = 事件权重 + 位置加分（0~30），3 天衰减。"""
    h, l, c = (g[x].to_numpy(np.float64) for x in ("high", "low", "close"))
    tw, bw, _, _ = chan2_events(h, l, c, *(weights or (W_PLAIN, W_1, W_2, W_3)), ratio)
    hi = (((g.pos60 - 0.5) * 2).clip(0, 1) * 0.5 + (g.dev20 / 3).clip(0, 1) * 0.5).fillna(0).to_numpy()
    lo = (((0.5 - g.pos60) * 2).clip(0, 1) * 0.5 + (-g.dev20 / 3).clip(0, 1) * 0.5).fillna(0).to_numpy()
    t = np.where(tw > 0, tw + 30 * hi, 0.0)
    b = np.where(bw > 0, bw + 30 * lo, 0.0)

    def decay(x):
        y = x.copy()
        y[1:] = np.maximum(y[1:], 0.6 * x[:-1])
        y[2:] = np.maximum(y[2:], 0.3 * x[:-2])
        return y
    s = np.clip(decay(t) - decay(b), -100, 100)
    s[g.atr.isna().to_numpy()] = np.nan
    return s
