"""四个合并顶底指标（生产用）。输入单只股票日K（复权价 open/high/low/close + amount），输出 -100~100。
分数 > 0 偏顶（高抛），< 0 偏底（低吸）。只用当日及以前数据。"""
import json
import os
import numpy as np
import pandas as pd

try:
    from numba import njit
except ImportError:  # 没装 numba 也能跑，只是慢一点
    def njit(*a, **k):
        return (lambda f: f) if not (a and callable(a[0])) else a[0]

HERE = os.path.dirname(os.path.abspath(__file__))
_MODEL = None


def _model():
    global _MODEL
    if _MODEL is None:
        _MODEL = json.load(open(os.path.join(HERE, "model_v1.json"), encoding="utf-8"))
    return _MODEL


_MODEL2 = None


def _model2():
    """量价 v2 / 形态 v2 的模型（model_v2.json + model_v2_gbm.txt，research/exp_others3.py 训练）。"""
    global _MODEL2
    if _MODEL2 is None:
        import lightgbm as lgb
        meta = json.load(open(os.path.join(HERE, "model_v2.json"), encoding="utf-8"))
        meta["bst"] = lgb.Booster(model_file=os.path.join(HERE, "model_v2_gbm.txt"))
        _MODEL2 = meta
    return _MODEL2


@njit(cache=True)
def chan_fractals(h, l):
    n = len(h)
    top = np.zeros(n, np.bool_); bot = np.zeros(n, np.bool_)
    mh = np.empty(n); ml = np.empty(n)
    mh[0] = h[0]; ml[0] = l[0]; m = 1
    for i in range(1, n):
        ph, pl = mh[m - 1], ml[m - 1]
        if (h[i] <= ph and l[i] >= pl) or (h[i] >= ph and l[i] <= pl):
            up = True if m < 2 else mh[m - 1] > mh[m - 2]
            if up:
                mh[m - 1] = max(ph, h[i]); ml[m - 1] = max(pl, l[i])
            else:
                mh[m - 1] = min(ph, h[i]); ml[m - 1] = min(pl, l[i])
        else:
            mh[m] = h[i]; ml[m] = l[i]; m += 1
            if m >= 3:
                a, b, c = m - 3, m - 2, m - 1
                if mh[b] > mh[a] and mh[b] > mh[c]:
                    top[i] = True
                elif ml[b] < ml[a] and ml[b] < ml[c]:
                    bot[i] = True
    return top, bot


# 缠论 v2 事件权重（生产只用背驰，见 docs/strategy.md 2.5）
W_PLAIN, W_1, W_2, W_3 = 0.0, 60.0, 0.0, 0.0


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



def base_features(df):
    """df 列: date, open, high, low, close, amount（复权价）。返回带全部中间特征的 DataFrame。"""
    g = df.sort_values("date").reset_index(drop=True).copy()
    o, h, l, c, v = (g[k].astype(float) for k in ("open", "high", "low", "close", "amount"))
    pc = c.shift(1)
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    atr = tr.rolling(20, min_periods=20).mean()
    g["atr"] = atr
    g["ma20"] = c.rolling(20).mean(); g["ma60"] = c.rolling(60).mean()
    g["dev20"] = (c - g.ma20) / atr
    hh60, ll60 = h.rolling(60).max(), l.rolling(60).min()
    g["pos60"] = (c - ll60) / (hh60 - ll60)
    d = c.diff()
    gain = d.clip(lower=0).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    loss = (-d.clip(upper=0)).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    g["rsi"] = 100 - 100 / (1 + gain / loss.replace(0, np.nan))
    g["ma60_slope"] = (g.ma60 / g.ma60.shift(10) - 1) / (atr / c)
    v5p = v.rolling(5).mean().shift(1); v20 = v.rolling(20).mean()
    body = (c - o).abs(); rng = h - l
    up_sh = h - np.maximum(o, c); dn_sh = np.minimum(o, c) - l
    ret_atr = (c - pc) / atr
    clv = (c - l) / rng.replace(0, np.nan)
    hh20, ll20 = h.rolling(20).max(), l.rolling(20).min()
    dif = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    tf = (h.shift(1) > h.shift(2)) & (h.shift(1) > h) & (l.shift(1) > l.shift(2)) & (l.shift(1) > l)
    bf = (l.shift(1) < l.shift(2)) & (l.shift(1) < l) & (h.shift(1) < h.shift(2)) & (h.shift(1) < h)
    ct, cb = chan_fractals(h.to_numpy(np.float64), l.to_numpy(np.float64))
    S = {
        "T_frac": tf, "T_frac_strong": tf & (c < l.shift(2)), "T_chan": ct,
        "T_upshadow": (up_sh >= 2 * body) & (up_sh >= 0.5 * rng) & (rng >= atr) & ((h - pc) / atr >= 1),
        "T_volfall": (c < o) & (ret_atr <= -1) & (v >= 2 * v5p) & (clv <= 0.33),
        "T_engulf": (c.shift(1) > o.shift(1)) & (c < o) & (o >= c.shift(1)) & (c <= o.shift(1)) & (body >= 0.5 * atr),
        "T_voldiv": (h >= hh20) & (v.rolling(5).mean() < 0.8 * v20),
        "T_rsi": g.rsi >= 75,
        "T_macddiv": (h >= hh20) & (dif < dif.rolling(20).max().shift(1)) & (dif > 0),
        "T_maxvol": (v >= v.rolling(60).max()) & (c < o),
        "B_frac": bf, "B_frac_strong": bf & (c > h.shift(2)), "B_chan": cb,
        "B_dnshadow": (dn_sh >= 2 * body) & (dn_sh >= 0.5 * rng) & (rng >= atr) & ((pc - l) / atr >= 1),
        "B_volrise": (c > o) & (ret_atr >= 1) & (v >= 2 * v5p) & (clv >= 0.67),
        "B_engulf": (c.shift(1) < o.shift(1)) & (c > o) & (o <= c.shift(1)) & (c >= o.shift(1)) & (body >= 0.5 * atr),
        "B_voldiv": (l <= ll20) & (v.rolling(5).mean() < 0.8 * v20),
        "B_rsi": g.rsi <= 25,
        "B_macddiv": (l <= ll20) & (dif > dif.rolling(20).min().shift(1)) & (dif < 0),
        "B_minvol": v <= v.rolling(60).min(),
    }
    S["B_volrise_q"] = S["B_volrise"] & (v5p < 0.8 * v20.shift(1))
    # 借鉴 Sequoia-X：上升趋势中的大跌（≈跌停）次日反包；涨停后缩量回踩
    ret = c / pc - 1
    uptrend = (c > g.ma60) & (g.ma20 > g.ma60)
    S["B_limitdown_rev"] = uptrend.shift(1) & (ret.shift(1) <= -0.09) & (c > o.shift(1))
    lim_up_recent = (ret >= 0.095).rolling(5).max().shift(1).fillna(0) > 0
    S["B_limitup_pullback"] = lim_up_recent & (v < 0.6 * v5p) & (l <= g.ma20 * 1.02) & (c > g.ma20)
    _, _, kt, kb = chan2_events(h.to_numpy(np.float64), l.to_numpy(np.float64), c.to_numpy(np.float64))
    S["T_chan_div"] = kt == 1
    S["B_chan_div"] = kb == 1
    S["T_chan_k23"] = (kt == 2) | (kt == 3)      # 缠论二 / 三类卖点（笔终点）
    S["B_chan_k23"] = (kb == 2) | (kb == 3)      # 缠论二 / 三类买点
    for k, s in S.items():
        g[k] = pd.Series(s).fillna(False).astype(bool).to_numpy()
    # 筹码分布（有换手率时才算；换手率 = 成交量 / 流通股本，小数）
    g["chip_win"] = np.nan; g["chip_cost_dev"] = np.nan; g["chip_conc"] = np.nan; g["chip_above"] = np.nan; g["chip_below"] = np.nan
    if "turnover" in g.columns and g["turnover"].notna().any():
        from .chip import chip_features
        avgp = ((o + h + l + c) / 4).to_numpy(np.float64)
        w, cd, kc, ab, be = chip_features(h.to_numpy(np.float64), l.to_numpy(np.float64), c.to_numpy(np.float64), avgp,
                                          g["turnover"].fillna(0).to_numpy(np.float64), atr.fillna(0).to_numpy(np.float64))
        g["chip_win"], g["chip_cost_dev"], g["chip_conc"], g["chip_above"], g["chip_below"] = w, cd, kc, ab, be
    g["ret5"] = ((c / c.shift(5) - 1) / (atr / c)).clip(-6, 6)
    g["volr"] = np.log((v / v20).clip(0.1, 10))
    return g


# ---------- 量价图规则（2026-12-17，用户给的 7 张量价图量化）----------
def vp_signals(g):
    """g 为 base_features 的结果（含 amount、pos60、atr 等）。返回 {名字: bool 数组}，名字以 VP_ 开头。
    位置用 60 日区间（pos60），量用成交额比 20 日均额；“前量”= 前 60 天（不含当天）最大成交额。"""
    o, h, l, c, v = (g[k].astype(float) for k in ("open", "high", "low", "close", "amount"))
    pc = c.shift(1)
    atr = g.atr
    v20 = v.rolling(20).mean().shift(1)                 # 不含当天的 20 日均额
    vr = v / v20
    v5r = v.rolling(5).mean() / v20.shift(4)            # 近 5 日均额 / 之前 20 日均额
    vmax60 = v.rolling(60).max().shift(1)
    pos = g.pos60
    up20 = c / c.shift(20) - 1
    ret_atr = (c - pc) / atr
    r5 = (c - c.shift(5)) / atr
    hh20c = h.rolling(20).max().shift(1)
    rng60 = (h.rolling(60).max().shift(1) - l.rolling(60).min().shift(1)) / c
    S = {
        # 图1/3 放量上涨会回落、量大成头：高位（涨了 15% 以上、在 60 日区间上部）出 60 日天量
        "VP_climax_top": (v >= vmax60) & (pos >= 0.8) & (up20 >= 0.15),
        # 图4 放量不涨，头部必现：高位放量 2 倍，当天几乎不涨（±0.3 ATR）
        "VP_stall_top": (vr >= 2) & (ret_atr.abs() <= 0.3) & (pos >= 0.7),
        # 图1 放量下跌会反弹：低位（20 日跌 15% 以上、区间下部）放量 2 倍大跌
        "VP_climax_bot": (vr >= 2) & (ret_atr <= -1) & (pos <= 0.25) & (up20 <= -0.15),
        # 图4 放量不跌，底部已现：低位近 5 日均额 1.5 倍以上，5 日几乎不跌
        "VP_stall_bot": (v5r >= 1.5) & (c / c.shift(5) - 1 >= -0.01) & (pos <= 0.3),
        # 图2 缩量上涨还会涨 / 缩量下跌还会跌：5 日涨跌超过 1 个 ATR、近 5 日均额不到之前的 0.8
        "VP_shrink_up": (r5 >= 1) & (v5r <= 0.8),
        "VP_shrink_dn": (r5 <= -1) & (v5r <= 0.8),
        # 图7 后量超前量，股价会跟上：盘整（60 日振幅 ≤ 40%）后放出超过前 60 天最大量的阳线，收盘创 20 日新高
        "VP_breakout": (v > vmax60) & (c > o) & (c >= hh20c) & (rng60 <= 0.4),
        # 图3 量小成底：低位 60 日地量
        "VP_minvol_low": (v <= v.rolling(60).min()) & (pos <= 0.3),
    }
    top = S["VP_climax_top"] | S["VP_stall_top"]
    # 图6 放量顶下跌，后市调整长：近 10 天出过高位天量 / 放量滞涨，今天跌破那天的最低价
    last_low = l.where(top).ffill(limit=10)
    S["VP_top_break"] = (c < last_low) & top.shift(1).rolling(10, min_periods=1).max().fillna(0).astype(bool)
    return {k: pd.Series(x).fillna(False).astype(bool).to_numpy() for k, x in S.items()}


VP_NAMES = {"VP_climax_top": "高位天量", "VP_stall_top": "高位放量滞涨", "VP_climax_bot": "低位放量大跌",
            "VP_stall_bot": "低位放量不跌", "VP_shrink_up": "缩量上涨", "VP_shrink_dn": "缩量下跌",
            "VP_breakout": "后量超前量突破", "VP_minvol_low": "低位地量", "VP_top_break": "放量顶后跌破"}


# ---------- 量价形态（线上标注用，2026-12-17；检验见 docs/strategy.md 4.32–4.34）----------
# 统计：样本外 2022–2026（大盘股 / 类似股票 / 2024–26 大样本合并），信号后次日开盘买、相对同日同组平均的超额
VP_INFO = {
    "VP_rally_end": {"name": "放量拉升末端", "src": "图1/6 放量上涨会回落", "side": "top", "verdict": "成立",
                     "x10": -1.4, "x20": -2.1, "rule": "10 日涨 ≥ 20%，近 5 日均额 ≥ 之前 20 日均额的 2 倍"},
    "VP_wave_up": {"name": "量价同步放大上涨波", "src": "图1 放量上涨会回落", "side": "top", "verdict": "成立",
                   "x10": -1.5, "x20": -1.9, "rule": "20 日涨 ≥ 25%，近 5 日均额 ≥ 波段开头 5 日的 2 倍"},
    "VP_climax_top": {"name": "高位天量", "src": "图3 量大成头", "side": "top", "verdict": "成立",
                      "x10": -1.0, "x20": -1.6, "rule": "20 日涨 ≥ 15%、在 60 日区间上部，成交额创 60 日新高"},
    "VP_limit_consensus": {"name": "缩量涨停（一致）", "src": "养家心法 卖在一致", "side": "top", "verdict": "成立",
                           "x10": -4.3, "x20": -5.8, "rule": "涨停且成交额 ≤ 前 5 日均额 0.6；统计只算次日不是一字开盘的"},
    "VP_stall_top": {"name": "放量不涨", "src": "图4 放量不涨见顶", "side": "top", "verdict": "弱",
                     "x10": -0.6, "x20": -0.4, "rule": "近 3 日均额 ≥ 2 倍、3 日涨跌在 ±2% 内、60 日区间上部"},
    "VP_breakout2": {"name": "后量超前量突破", "src": "图7 后量超前量股价跟上", "side": "bottom", "verdict": "反了",
                     "x10": -0.8, "x20": -1.2, "rule": "15–60 天前有放量阳线（前量），之后守住它的最低价；今天量超前量、阳线创新高"},
    "VP_box_nodrop": {"name": "低位放量不跌", "src": "图4 放量不跌底部已现", "side": "bottom", "verdict": "反了",
                      "x10": -0.4, "x20": -0.8, "rule": "60 日区间下部，近 5 日均额 ≥ 1.5 倍，5 日没跌"},
    "VP_dump_bot": {"name": "低位放量大跌", "src": "图1 放量下跌会反弹", "side": "bottom", "verdict": "偏成立（少见）",
                    "x10": 0.9, "x20": 1.3, "rule": "20 日跌 ≥ 15%、60 日区间下部，放量 2 倍的大阴线"},
    "VP_dry_zone": {"name": "地量区", "src": "图3 量小成底", "side": "bottom", "verdict": "不稳定",
                    "x10": 0.3, "x20": 0.4, "rule": "从 120 日高点跌 30% 以上，10 日均额 ≤ 120 日均额一半，10 日振幅 ≤ 8%"},
}


def vp_patterns(g, limit_pct=None):
    """g 为 base_features 的结果。返回 {VP_*: bool 数组}。limit_pct（如 0.1 / 0.2）给了才判断缩量涨停。"""
    o, h, l, c, v = (g[k].astype(float) for k in ("open", "high", "low", "close", "amount"))
    pc = c.shift(1)
    atr = g.atr
    pos = g.pos60
    v20 = v.rolling(20).mean().shift(1)
    vr = v / v20
    v5 = v.rolling(5).mean()
    v20p5 = v.rolling(20).mean().shift(5)
    r10 = c / c.shift(10) - 1
    r20 = c / c.shift(20) - 1
    S = {
        "VP_rally_end": (r10 >= 0.20) & (v5 >= 2 * v20p5),
        "VP_wave_up": (r20 >= 0.25) & (v5 >= 2 * v.shift(15).rolling(5).mean()),
        "VP_climax_top": (v >= v.rolling(60).max().shift(1)) & (pos >= 0.8) & (r20 >= 0.15),
        "VP_stall_top": (v.rolling(3).mean() >= 2 * v.rolling(20).mean().shift(3)) & ((c / c.shift(3) - 1).abs() <= 0.02) & (pos >= 0.8),
        "VP_box_nodrop": (v5 / v20.shift(4) >= 1.5) & (c / c.shift(5) - 1 >= -0.01) & (pos <= 0.3),
        "VP_dump_bot": (vr >= 2) & ((c - pc) / atr <= -1) & (pos <= 0.25) & (r20 <= -0.15),
    }
    hi120 = h.rolling(120).max()
    rng10 = h.rolling(10).max() / l.rolling(10).min() - 1
    S["VP_dry_zone"] = (c <= 0.7 * hi120) & (v.rolling(10).mean() <= 0.5 * v.rolling(120).mean()) & (rng10 <= 0.08)
    if limit_pct:
        S["VP_limit_consensus"] = (c / pc - 1 >= limit_pct - 0.003) & (c >= h * 0.999) & (v <= 0.6 * v.rolling(5).mean().shift(1))
    # 后量超前量：15–60 天前的前量阳线，之后收盘守住它的最低价，今天量超过它、阳线、收盘创前量以来新高
    vv, cc, ll, oo, pp = v.to_numpy(float), c.to_numpy(float), l.to_numpy(float), o.to_numpy(float), pc.to_numpy(float)
    v20a = v20.to_numpy(float)
    with np.errstate(invalid="ignore", divide="ignore"):
        burst = np.flatnonzero((cc / pp - 1 >= 0.05) & (vv >= 2.5 * v20a))
    out = np.zeros(len(cc), bool)
    for i in range(60, len(cc)):
        if not cc[i] > oo[i]:
            continue
        cand = burst[(burst <= i - 15) & (burst >= i - 60)]
        if len(cand):
            f = cand[-1]
            out[i] = vv[i] > vv[f] and cc[f + 1:i].min() >= ll[f] and cc[i] >= cc[f:i].max()
    S["VP_breakout2"] = out
    return {k: pd.Series(x).fillna(False).astype(bool).to_numpy() for k, x in S.items()}


# ---------- 指标1：综合分（数据拟合，2016-2020 训练）----------
LIN_BIN = ["T_frac", "T_chan", "T_upshadow", "T_volfall", "T_engulf", "T_voldiv", "T_rsi", "T_macddiv", "T_maxvol",
           "B_frac", "B_chan", "B_dnshadow", "B_volrise", "B_engulf", "B_voldiv", "B_rsi", "B_macddiv", "B_minvol"]


def score_composite(g):
    M = _model()
    X = pd.DataFrame({"dev20": g.dev20.clip(-4, 4), "pos60": g.pos60 - 0.5, "rsi": (g.rsi - 50) / 50,
                      "slope": g.ma60_slope.clip(-3, 3), "ret5": g.ret5, "volr": g.volr})
    for b in LIN_BIN:
        X[b] = g[b].astype(float)
    X = X[M["cols"]]
    p = (((X - pd.Series(M["mu"])) / pd.Series(M["sd"])).to_numpy() @ np.array(M["w"]))
    s = -np.interp(p, M["quantiles"], np.linspace(-100, 100, len(M["quantiles"])))
    s[X.isna().any(axis=1).to_numpy()] = np.nan
    return s


# ---------- 量价 v2 / 形态 v2 用的特征（2026-12-22，和 research/exp_others2.py 的 ml_features 一致，不用换手率）----------
WARMUP_V2 = 120          # 前 120 根K线不打分（训练时也去掉了，250 日区间位置至少要 120 根）


def _decay3(x):
    y = x.copy()
    y[1:] = np.maximum(y[1:], 0.6 * x[:-1]); y[2:] = np.maximum(y[2:], 0.3 * x[:-2])
    return y


def _since_ext(x, n, fn):
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        w = np.lib.stride_tricks.sliding_window_view(x, n)
        out[n - 1:] = n - 1 - fn(w, axis=1)
    return out


def ml_features(g):
    o, h, l, c, v = (g[k].to_numpy(np.float64) for k in ("open", "high", "low", "close", "amount"))
    s = pd.Series
    atr = g.atr.to_numpy(np.float64)
    ap = atr / c
    cs = s(c)
    F = {}
    F["dev20"] = g.dev20.clip(-6, 6).to_numpy(); F["pos60"] = g.pos60.to_numpy(); F["rsi"] = g.rsi.to_numpy()
    F["slope60"] = g.ma60_slope.clip(-5, 5).to_numpy(); F["ret5"] = g.ret5.to_numpy(); F["volr"] = g.volr.to_numpy()
    F["atrp"] = ap
    for k in (1, 3, 10, 20):
        F[f"r{k}"] = np.clip((c / cs.shift(k).to_numpy() - 1) / ap, -15, 15)
    for n_ in (5, 10):
        F[f"dev{n_}"] = np.clip((c - cs.rolling(n_).mean().to_numpy()) / atr, -6, 6)
    ma = cs.rolling(20).mean(); sd = cs.rolling(20).std()
    pb = ((cs - (ma - 2 * sd)) / (4 * sd)).to_numpy()
    F["pb"] = np.clip(pb, -1, 2); F["pb1"] = np.r_[np.nan, F["pb"][:-1]]
    llv, hhv = s(l).rolling(9).min(), s(h).rolling(9).max()
    rsv = ((cs - llv) / (hhv - llv).replace(0, np.nan) * 100)
    kk = rsv.ewm(alpha=1 / 3, adjust=False).mean(); dd = kk.ewm(alpha=1 / 3, adjust=False).mean(); j = (3 * kk - 2 * dd)
    F["kdj_j"] = j.to_numpy(); F["kdj_dj"] = j.diff().to_numpy()
    dif = cs.ewm(span=12, adjust=False).mean() - cs.ewm(span=26, adjust=False).mean(); dea = dif.ewm(span=9, adjust=False).mean()
    F["dif"] = np.clip(dif.to_numpy() / atr, -6, 6); F["hist"] = np.clip((dif - dea).to_numpy() / atr, -4, 4)
    vs = s(v)
    v5, v20, v60 = vs.rolling(5).mean(), vs.rolling(20).mean(), vs.rolling(60).mean()
    F["v5_20"] = np.log((v5 / v20).clip(0.1, 10)).to_numpy(); F["v20_60"] = np.log((v20 / v60).clip(0.1, 10)).to_numpy()
    F["v1_5"] = np.log((vs / v5.shift(1)).clip(0.1, 10)).to_numpy()
    rng = np.where(h - l > 0, h - l, np.nan)
    F["upsh"] = (h - np.maximum(o, c)) / rng; F["dnsh"] = (np.minimum(o, c) - l) / rng
    F["body"] = np.clip((c - o) / atr, -4, 4); F["clv"] = (c - l) / rng
    pc = cs.shift(1).to_numpy()
    F["gap"] = np.clip((o - pc) / atr, -4, 4)
    hh250, ll250 = s(h).rolling(250, min_periods=120).max(), s(l).rolling(250, min_periods=120).min()
    F["pos250"] = ((cs - ll250) / (hh250 - ll250)).to_numpy()
    hh20, ll20 = s(h).rolling(20).max(), s(l).rolling(20).min()
    F["dd20"] = np.clip((c - hh20.to_numpy()) / atr, -10, 0); F["ru20"] = np.clip((c - ll20.to_numpy()) / atr, 0, 10)
    F["since_hi20"] = _since_ext(h, 20, np.argmax); F["since_lo20"] = _since_ext(l, 20, np.argmin)
    for k in list(PAT_T) + list(PAT_B) + ["T_frac", "B_frac", "T_rsi", "B_rsi", "B_volrise"]:
        F[k] = g[k].astype(float).to_numpy()
    for k in ("T_chan", "B_chan", "T_chan_k23", "B_chan_k23", "T_chan_div", "B_chan_div"):
        F[k] = _decay3(g[k].astype(float).to_numpy())
    return pd.DataFrame(F)


def _ml_cache(g):
    """同一张特征表只算一次（量价 v2、形态 v2 共用）。"""
    key = (len(g), float(g["close"].iat[-1]) if len(g) else 0.0, float(g["close"].sum()) if len(g) else 0.0)
    cached = g.attrs.get("_ml")
    if cached is not None and cached[0] == key:
        return cached[1]
    Fm = ml_features(g)
    g.attrs["_ml"] = (key, Fm)
    return Fm


def score_composite_v2(g):
    """量价 v2（2026-12-22，docs/strategy.md 4.40）：59 个量价 / 形态 / 位置特征的 LightGBM，
    直接学“现在开正T 比开反T 多赚多少”（按线上做T规则：2 倍 ATR 止盈、1.5 倍止损、最长 15 天）。分数是预测值在训练集里的分位（正 = 偏顶）。"""
    M = _model2()
    if len(g) == 0:
        return np.array([])
    Fm = _ml_cache(g)
    p = M["bst"].predict(Fm[M["feats"]].to_numpy(np.float64))
    out = np.interp(p, M["q"], np.linspace(-100, 100, len(M["q"])))
    out[:WARMUP_V2] = np.nan
    out[g.atr.isna().to_numpy()] = np.nan
    return out


def score_pattern_v2(g):
    """形态 v2（2026-12-22，docs/strategy.md 4.40）：21 个形态开关 ×（高位 / 低位）的权重用同一个做T标签回归出来（可以是负的），
    没有任何形态时为 0。"""
    M = _model2()
    if len(g) == 0:
        return np.array([])
    pos = g.pos60.fillna(0.5).to_numpy()
    hi = np.clip((pos - 0.5) * 2, 0, 1); lo = np.clip((0.5 - pos) * 2, 0, 1)
    A = np.column_stack([g[c[:-3]].astype(float).to_numpy() * (hi if c.endswith("_hi") else lo) for c in M["pat_cols"]])
    pp = A @ np.array(M["pat_w"])
    out = np.where(pp == 0, 0.0, np.interp(pp, M["pat_q"], np.linspace(-100, 100, len(M["pat_q"]))))
    out[g.atr.isna().to_numpy()] = np.nan
    return out


# ---------- 指标2：均值回归分（规则透明）----------
def score_meanrev(g):
    """均值回归 v2（2026-11-30，docs/strategy.md 4.12）：布林带（20 日，2 倍标准差）。
    前一天收盘在上轨之外、今天回到带内记 +100（看顶），下轨镜像记 −100；之后两天按 60% / 30% 衰减。
    均值回归派"等极端后拐头再动手"的做法；v1（乖离 + RSI + 区间位置加权）回测基本无效。"""
    c = g.close.astype(float)
    ma = c.rolling(20).mean(); sd = c.rolling(20).std()
    pb = ((c - (ma - 2 * sd)) / (4 * sd)).to_numpy()          # %B：0 = 下轨，1 = 上轨
    pb1 = np.r_[np.nan, pb[:-1]]
    with np.errstate(invalid="ignore"):
        t = ((pb1 > 1) & (pb <= 1)).astype(float)
        b = ((pb1 < 0) & (pb >= 0)).astype(float)

    def decay(x):
        y = x.copy()
        y[1:] = np.maximum(y[1:], 0.6 * x[:-1])
        y[2:] = np.maximum(y[2:], 0.3 * x[:-2])
        return y
    out = 100 * (decay(t) - decay(b))
    out[np.isnan(pb)] = np.nan
    return out


# ---------- 指标3：缠论分 ----------
def score_chan(g):
    """缠论分 v2（2026-11-30，docs/strategy.md 4.6 / 4.7）：
    包含处理后的分型 × 60 日区间位置（高位的顶分型、低位的底分型分数高）；
    分型同时是笔终点的二类 / 三类买卖点时再加 30 分；分型出现后 3 天内衰减（100% / 60% / 30%）。
    v1 还用了“偏离 20 日线”，回测表明去掉更好。"""
    hi = ((g.pos60 - 0.5) * 2).clip(0, 1)
    lo = ((0.5 - g.pos60) * 2).clip(0, 1)
    top = g.T_chan.astype(float); bot = g.B_chan.astype(float)
    decay = lambda s: np.maximum.reduce([s, 0.6 * s.shift(1).fillna(0), 0.3 * s.shift(2).fillna(0)])
    t = decay(top) * hi + decay(top * 0.3 * g.T_chan_k23.astype(float))
    b = decay(bot) * lo + decay(bot * 0.3 * g.B_chan_k23.astype(float))
    return (100 * (t - b)).fillna(0).clip(-100, 100).to_numpy()


# ---------- 指标6：缠论 × 筹码（观察用）----------
def score_chanchip(g):
    """缠论分 v2 的位置强度换成“一半 60 日区间位置 + 一半偏离平均成本”（收盘高出筹码平均成本 3 倍 ATR 记满分）；
    二三类买卖点 +30；3 天衰减。没有换手率（算不出筹码）时为 0。
    v1 用获利盘比例代替偏离成本，回测稍差（docs/strategy.md 4.9、4.12）。"""
    if g["chip_cost_dev"].isna().all():
        return np.zeros(len(g))
    d = g.chip_cost_dev.fillna(0)
    hi = 0.5 * ((g.pos60 - 0.5) * 2).clip(0, 1) + 0.5 * (d / 3).clip(0, 1)
    lo = 0.5 * ((0.5 - g.pos60) * 2).clip(0, 1) + 0.5 * (-d / 3).clip(0, 1)
    top = g.T_chan.astype(float); bot = g.B_chan.astype(float)
    decay = lambda s: np.maximum.reduce([s, 0.6 * s.shift(1).fillna(0), 0.3 * s.shift(2).fillna(0)])
    t = decay(top) * hi + decay(top * 0.3 * g.T_chan_k23.astype(float))
    b = decay(bot) * lo + decay(bot * 0.3 * g.B_chan_k23.astype(float))
    return (100 * (t - b)).fillna(0).clip(-100, 100).to_numpy()


# ---------- 指标5：缠论背驰分（缠论 v2）----------
def score_chan2(g):
    """笔结束且出现背驰（创新高但 MACD 面积 < 上一同向笔的 0.8）时记 60 分，加位置分 0~30，3 天衰减。"""
    hi = (((g.pos60 - 0.5) * 2).clip(0, 1) * 0.5 + (g.dev20 / 3).clip(0, 1) * 0.5).fillna(0).to_numpy()
    lo = (((0.5 - g.pos60) * 2).clip(0, 1) * 0.5 + (-g.dev20 / 3).clip(0, 1) * 0.5).fillna(0).to_numpy()
    t = np.where(g.T_chan_div.to_numpy(), 60 + 30 * hi, 0.0)
    b = np.where(g.B_chan_div.to_numpy(), 60 + 30 * lo, 0.0)

    def decay(x):
        y = x.copy()
        y[1:] = np.maximum(y[1:], 0.6 * x[:-1])
        y[2:] = np.maximum(y[2:], 0.3 * x[:-2])
        return y
    out = np.clip(decay(t) - decay(b), -100, 100)
    out[g.atr.isna().to_numpy()] = np.nan
    return out


# ---------- 指标4：经典形态分 ----------
PAT_T = {"T_frac_strong": 20, "T_upshadow": 20, "T_volfall": 30, "T_engulf": 20, "T_voldiv": 25, "T_maxvol": 25,
         "T_macddiv": 15}
PAT_B = {"B_frac_strong": 20, "B_dnshadow": 20, "B_volrise_q": 30, "B_engulf": 20, "B_voldiv": 15,
         "B_minvol": 15, "B_macddiv": 15, "B_limitdown_rev": 30, "B_limitup_pullback": 25}


def score_pattern(g):
    hi = ((g.pos60 >= 0.7) | (g.dev20 >= 1)).astype(float)
    lo = ((g.pos60 <= 0.3) | (g.dev20 <= -1)).astype(float)
    t = sum(g[k].astype(float) * w for k, w in PAT_T.items())
    b = sum(g[k].astype(float) * w for k, w in PAT_B.items())
    # 借鉴的两条底部规则不要求低位（它们本身就是上升趋势中的回踩）
    b_free = g.B_limitdown_rev.astype(float) * 30 + g.B_limitup_pullback.astype(float) * 25
    return ((t * hi) - ((b - b_free) * lo + b_free)).clip(-100, 100).to_numpy()


INDICATORS = {
    "composite": ("量价综合", score_composite_v2),
    "meanrev": ("均值回归", score_meanrev),
    "chan": ("缠论", score_chan),
    "pattern": ("K线形态", score_pattern_v2),
    "chan2": ("缠论背驰", score_chan2),
    "chanchip": ("缠论×筹码", score_chanchip),
}

# 每个指标的操作阈值（由回测确定，见 backtest_all.py）
# 缠论 40 / −40：缠论分 v2 阈值全组合里最稳的区域中心（docs/strategy.md 4.6）；2026-11-27 起为主指标
# 回归 100 / −100：布林带事件当天出信号（选参组 3×3 组合里最好）；缠论×筹码 45 / −55：阈值全组合最稳区域中心（4.12）
# 量价 v2 88 / −60、形态 v2 90 / −66（2026-12-22）：约等于“分数最高 5%、最低 15%”（真样本外股票池 2022-06 ~ 2023-12 和自选股的分布，4.40）
THRESHOLDS = {"composite": (88, -60), "meanrev": (100, -100), "chan": (40, -40), "pattern": (90, -66), "chan2": (50, -50),
              "chanchip": (45, -55)}

# 信号显示用的简称：信号名 = 简称 + 卖出 / 买入，如"量价卖出""缠论买入"
SHORT_NAMES = {"composite": "量价", "meanrev": "回归", "chan": "缠论", "pattern": "形态", "chan2": "背驰", "chanchip": "筹码"}

# 回补（买入）规则参数，与回测口径一致：止盈 / 止损 = 基准价 ∓ 2 ATR，最长 40 个交易日
TRACK_PARAMS = {"tp_atr": 2.0, "sl_atr": 1.5, "max_days": 15}   # 止盈 2×ATR、止损 1.5×ATR（全组合回测）；一轮最长 15 个交易日（用户要求）

SIGNAL_NAMES = {
    "T_frac": "顶分型", "T_frac_strong": "强顶分型", "T_chan": "缠论顶分型", "T_upshadow": "长上影线",
    "T_volfall": "放量大阴线", "T_engulf": "看跌吞没", "T_voldiv": "新高缩量(量价背离)", "T_rsi": "RSI超买",
    "T_macddiv": "MACD顶背离", "T_maxvol": "天量阴线",
    "B_frac": "底分型", "B_frac_strong": "强底分型", "B_chan": "缠论底分型", "B_dnshadow": "长下影线",
    "B_volrise": "放量大阳线", "B_volrise_q": "地量后放量阳线", "B_engulf": "看涨吞没", "B_voldiv": "新低缩量",
    "B_rsi": "RSI超卖", "B_macddiv": "MACD底背离", "B_minvol": "地量", "B_limitdown_rev": "上升趋势跌停反包",
    "B_limitup_pullback": "涨停后缩量回踩", "T_chan_div": "缠论顶背驰", "B_chan_div": "缠论底背驰",
    "T_chan_k23": "缠论二/三类卖点", "B_chan_k23": "缠论二/三类买点",
}


def compute_all(df):
    g = base_features(df)
    for k, (_, fn) in INDICATORS.items():
        g["score_" + k] = fn(g)
    return g


def label(score, k):
    """分数结论（只描述分数位置，不等于买卖信号；信号见 app/signals.py）。"""
    S, B = THRESHOLDS[k]
    if pd.isna(score):
        return "数据不足"
    if score >= S:
        return "顶部区域"
    if score >= S * 0.6:
        return "偏顶"
    if score <= B:
        return "底部区域"
    if score <= B * 0.6:
        return "偏底"
    return "中性"
