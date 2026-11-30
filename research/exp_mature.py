"""借鉴成熟做法改缠论分（第三轮）：开源缠论框架 chan.py 的买卖点规则 + 威科夫 / VPA 量价规则。

  python research/exp_mature.py

借鉴来源（只参考规则，没有运行第三方代码）：
- chan.py（github.com/Vespa314/chan.py）买卖点配置：背驰度量 macd_algo（peak 柱子峰值 / area 同色柱面积 /
  full_area 全部面积 / amount 一笔成交额 / slope 斜率 / amp 涨跌幅）、背驰比例 divergence_rate 默认 0.9、
  一类买卖点要求先有中枢 min_zs_cnt=1、二类买卖点回撤上限 max_bs2_rate（示例 0.618）、
  盘整背驰 1p（和前一个同向笔比：创新高 / 新低但力度更小）。
- 威科夫：上冲回落（upthrust，盘中创新高、收盘跌回前高下方、放量）/ 弹簧（spring，镜像）；
  努力与结果（放量但价格不动 = 放量滞涨 / 低位放量收下影 = 承接）。
- VPA / A股量价经验：天量见天价、地量见地价；缩量上涨（无需求）、缩量下跌（无供给）。

做法：在线上缠论 v2（分型 × 60 日区间位置 + 二三类加分）基础上，每次只加 / 换一样，比较信号质量。
检验同 exp_chip.py：自选 10 只三组（选参 / 验证A / 验证B，baostock 真实换手率）+ 全市场科创创业、主板各 300 只
（2019-20、2021-23），相同出信号频率（3 档）下比较，并和随机对照比；另看线上阈值 40/−40。
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from numba import njit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
import indicators.core as C  # noqa: E402
import exp_chip as X  # noqa: E402

METRICS = {"area": 0, "peak": 1, "full_area": 2, "amount": 3, "slope": 4, "amp": 5, "amount_avg": 6}


@njit(cache=True)
def _metric(mid, typ, s0, s1, hist, amt, p0, p1):
    if mid == 0 or mid == 2:
        a = 0.0
        for j in range(s0, s1 + 1):
            v = hist[j]
            if mid == 2 or (typ == 1 and v > 0) or (typ == -1 and v < 0):
                a += abs(v)
        return a
    if mid == 1:
        a = 0.0
        for j in range(s0, s1 + 1):
            v = hist[j]
            if ((typ == 1 and v > 0) or (typ == -1 and v < 0)) and abs(v) > a:
                a = abs(v)
        return a
    if mid == 3 or mid == 6:
        a = 0.0
        for j in range(s0, s1 + 1):
            a += amt[j]
        return a / (s1 - s0 + 1) if mid == 6 else a
    amp = abs(p1 - p0) / min(p0, p1)
    if mid == 5:
        return amp
    return amp / max(1, s1 - s0)        # slope


@njit(cache=True)
def chan_ev(h, l, c, amt, mid, ratio, need_zs, bs2max, gap):
    """笔 / 中枢 / 买卖点（与 indicators.core.chan2_events 同结构），可换背驰度量和条件。
    返回 kt, kb：当天确认的顶 / 底事件类型（1 一类 / 盘整背驰，2 二类，3 三类，0 普通笔端，-1 无）。"""
    n = len(h)
    e12 = np.empty(n); e26 = np.empty(n); e9 = np.empty(n)
    e12[0] = c[0]; e26[0] = c[0]
    for i in range(1, n):
        e12[i] = e12[i - 1] + 2 / 13 * (c[i] - e12[i - 1]); e26[i] = e26[i - 1] + 2 / 27 * (c[i] - e26[i - 1])
    dif = e12 - e26
    e9[0] = dif[0]
    for i in range(1, n):
        e9[i] = e9[i - 1] + 0.2 * (dif[i] - e9[i - 1])
    hist = dif - e9
    kt = np.full(n, -1, np.int64); kb = np.full(n, -1, np.int64)
    mh = np.empty(n); ml = np.empty(n); mend = np.empty(n, np.int64)
    mh[0] = h[0]; ml[0] = l[0]; mend[0] = 0; m = 1
    pt = np.empty(n, np.int64); pm = np.empty(n, np.int64); pp = np.empty(n); pi = np.empty(n, np.int64)
    k = 0
    flag_s2 = False; flag_b2 = False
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
        a, b = m - 3, m - 2
        cc = m - 1
        typ = 0
        if mh[b] > mh[a] and mh[b] > mh[cc]:
            typ = 1
        elif ml[b] < ml[a] and ml[b] < ml[cc]:
            typ = -1
        if typ == 0:
            continue
        price = mh[b] if typ == 1 else ml[b]
        idx = mend[b]
        new = False
        if k == 0:
            pt[0] = typ; pm[0] = b; pp[0] = price; pi[0] = idx; k = 1
            continue
        if pt[k - 1] == typ:
            if (typ == 1 and price > pp[k - 1]) or (typ == -1 and price < pp[k - 1]):
                pm[k - 1] = b; pp[k - 1] = price; pi[k - 1] = idx
                new = k >= 2
            else:
                continue
        else:
            if b - pm[k - 1] < gap:
                continue
            if (typ == 1 and price <= pp[k - 1]) or (typ == -1 and price >= pp[k - 1]):
                continue
            pt[k] = typ; pm[k] = b; pp[k] = price; pi[k] = idx; k += 1
            new = True
        if not new or k < 2:
            continue
        kind = 0
        if k >= 4:
            cur = _metric(mid, typ, pi[k - 2], pi[k - 1], hist, amt, pp[k - 2], pp[k - 1])
            prv = _metric(mid, typ, pi[k - 4], pi[k - 3], hist, amt, pp[k - 4], pp[k - 3])
            newext = (typ == 1 and pp[k - 1] > pp[k - 3]) or (typ == -1 and pp[k - 1] < pp[k - 3])
            has_zs = True
            if need_zs:
                has_zs = False
                if k >= 6:      # 进入这一笔之前的三笔有重叠 = 有中枢
                    zg = 1e18; zd = -1e18
                    for s in range(k - 6, k - 3):
                        zg = min(zg, max(pp[s], pp[s + 1])); zd = max(zd, min(pp[s], pp[s + 1]))
                    has_zs = zg > zd
            if newext and prv > 0 and cur < ratio * prv and has_zs:
                kind = 1
            elif not newext:
                ok2 = True
                if bs2max < 1.0:   # 二类回撤上限：这一笔回撤 / 上一笔（突破笔）幅度
                    br = abs(pp[k - 2] - pp[k - 3])
                    ok2 = br > 0 and abs(pp[k - 1] - pp[k - 2]) / br <= bs2max
                if typ == 1 and flag_s2 and ok2:
                    kind = 2
                elif typ == -1 and flag_b2 and ok2:
                    kind = 2
            if kind == 0 and k >= 5:
                zg = 1e18; zd = -1e18
                for s in range(k - 5, k - 2):
                    zg = min(zg, max(pp[s], pp[s + 1])); zd = max(zd, min(pp[s], pp[s + 1]))
                if zg > zd:
                    if typ == 1 and pp[k - 2] < zd and pp[k - 1] < zd:
                        kind = 3
                    elif typ == -1 and pp[k - 2] > zg and pp[k - 1] > zg:
                        kind = 3
        if typ == 1:
            flag_s2 = kind == 1; kt[i] = kind
        else:
            flag_b2 = kind == 1; kb[i] = kind
    return kt, kb


def vpa(F):
    """威科夫 / VPA 量价标志（只用当天及以前的数据）。返回 dict: 名称 -> (看顶 0~1, 看底 0~1)。"""
    g = F["g"]
    o, h, l, c, v = (g[k].to_numpy(float) for k in ("open", "high", "low", "close", "amount"))
    atr = np.where(F["atr"] > 0, F["atr"], np.nan)
    s = pd.Series
    vma = s(v).rolling(20).mean().to_numpy()
    vr = np.nan_to_num(v / vma, nan=1.0)
    rng_ = np.where(h - l > 0, h - l, np.nan)
    cpos = np.nan_to_num((c - l) / rng_, nan=0.5)          # 收盘在当天振幅里的位置
    hh20 = s(h).shift(1).rolling(20).max().to_numpy(); ll20 = s(l).shift(1).rolling(20).min().to_numpy()
    body = np.nan_to_num(np.abs(c - np.r_[c[0], c[:-1]]) / atr)
    pos = F["pos60"]
    out = {}
    # 上冲回落 / 弹簧：近 3 天内出现过（分型确认通常晚 1~2 天）
    ut = (h > hh20) & (c < hh20) & (cpos < 0.5) & (vr > 1.2)
    sp = (l < ll20) & (c > ll20) & (cpos > 0.5) & (vr > 1.2)
    out["上冲回落/弹簧"] = (X.decay(ut.astype(float)), X.decay(sp.astype(float)))
    # 放量滞涨（努力无结果）/ 低位放量承接（长下影）
    stall = (vr > 1.8) & (body < 0.5) & (pos > 0.6)
    absorb = (vr > 1.8) & (cpos > 0.6) & (pos < 0.4)
    out["放量滞涨/低位放量承接"] = (X.decay(stall.astype(float)), X.decay(absorb.astype(float)))
    # 天量 / 地量
    vmin60 = s(v).rolling(60).min().to_numpy(); vmax60 = s(v).rolling(60).max().to_numpy()
    sky = (v >= vmax60 * 0.999) & (pos > 0.6)
    ground = (v <= vmin60 * 1.15) & (pos < 0.4)
    out["天量/地量"] = (X.decay(sky.astype(float)), X.decay(ground.astype(float)))
    # 缩量上涨（无需求）/ 缩量下跌（无供给）：近 5 天均量 / 20 日均量
    v5 = s(v).rolling(5).mean().to_numpy() / vma
    run5 = np.nan_to_num((c - s(c).shift(5).to_numpy()) / atr)
    nd = np.nan_to_num((v5 < 0.8) & (run5 > 1.0)).astype(float)
    ns = np.nan_to_num((v5 < 0.8) & (run5 < -1.0)).astype(float)
    out["缩量上涨/缩量下跌"] = (nd, ns)
    # 反向：放量上涨见顶 / 放量下跌见底（高潮）
    clim_t = np.nan_to_num((v5 > 1.5) & (run5 > 1.5)).astype(float)
    clim_b = np.nan_to_num((v5 > 1.5) & (run5 < -1.5)).astype(float)
    out["放量冲高/放量杀跌（高潮）"] = (clim_t, clim_b)
    return out


def chan_score(F, k23t, k23b, bonus=None, w=0.3, div=None, wdiv=0.3):
    """缠论 v2 结构：分型 × 位置 + 分型 × 二三类加分；bonus = (看顶, 看底) 额外加分，div = (顶, 底) 一类买卖点加分。"""
    hi = np.clip((F["pos60"] - 0.5) * 2, 0, 1); lo = np.clip((0.5 - F["pos60"]) * 2, 0, 1)
    T, B = F["T_chan"], F["B_chan"]
    t = X.decay(T) * hi + X.decay(T * 0.3 * k23t)
    b = X.decay(B) * lo + X.decay(B * 0.3 * k23b)
    if bonus is not None:
        t = t + X.decay(T) * w * bonus[0] * hi.clip(0.2, 1)
        b = b + X.decay(B) * w * bonus[1] * lo.clip(0.2, 1)
    if div is not None:
        t = t + X.decay(T * wdiv * div[0]); b = b + X.decay(B * wdiv * div[1])
    return np.clip(100 * (t - b), -100, 100)


def recent(flag, days=3):
    """分型确认当天往前 days 天内出现过 flag（笔端事件出现在分型确认日，往后延 2 天以对上分型）。"""
    y = flag.astype(float).copy()
    for d in range(1, days):
        y[d:] = np.maximum(y[d:], flag[:-d])
    return y


def build(F):
    g = F["g"]
    h, l, c, v = (g[k].to_numpy(np.float64) for k in ("high", "low", "close", "amount"))
    V = {"缠论 v2（线上，对照）": F["chan_v2"]}

    def ev(**kw):
        p = dict(mid=0, ratio=0.8, need_zs=False, bs2max=1.0, gap=4); p.update(kw)
        return chan_ev(h, l, c, v, p["mid"], p["ratio"], p["need_zs"], p["bs2max"], p["gap"])

    kt, kb = ev()
    base23 = (((kt == 2) | (kt == 3)).astype(float), ((kb == 2) | (kb == 3)).astype(float))
    V["复现 v2（自写结构）"] = chan_score(F, *base23)
    # 二类回撤上限（chan.py 示例 0.618）
    kt2, kb2 = ev(bs2max=0.618)
    V["二类回撤 ≤ 0.618"] = chan_score(F, ((kt2 == 2) | (kt2 == 3)).astype(float), ((kb2 == 2) | (kb2 == 3)).astype(float))
    # 一类买卖点（背驰）加分：不同度量、比例、是否要求中枢
    for name, mid in METRICS.items():
        for ratio in (0.8, 0.9):
            for zs in (False, True):
                a, b = ev(mid=mid, ratio=ratio, need_zs=zs)
                d = (recent(a == 1), recent(b == 1))
                k23 = (((a == 2) | (a == 3)).astype(float), ((b == 2) | (b == 3)).astype(float))
                V[f"+背驰加分 {name} {ratio}{' 要中枢' if zs else ''}"] = chan_score(F, *k23, div=d)
    # 量能背驰 + MACD 背驰同时满足
    a1, b1 = ev(mid=0, ratio=0.9); a2, b2 = ev(mid=3, ratio=0.9)
    V["+背驰加分 面积且量能 0.9"] = chan_score(F, *base23, div=(recent((a1 == 1) & (a2 == 1)), recent((b1 == 1) & (b2 == 1))))
    # 威科夫 / VPA 量价加分
    for name, bt in vpa(F).items():
        V[f"+{name}"] = chan_score(F, *base23, bonus=bt)
        V[f"+{name}（加分 0.6）"] = chan_score(F, *base23, bonus=bt, w=0.6)
    return V


def main():
    watch = X.watch_data()
    mk = X.market_data()
    print("数据就绪", len(watch), {k: len(v) for k, v in mk.items()}, flush=True)
    for A in watch.values():
        A["V"] = build(A["F"])
    for v in mk.values():
        for A in v.values():
            A["V"] = build(A["F"])
    names = list(next(iter(watch.values()))["V"])
    f5 = {c: A for c, A in watch.items() if A["group"] == "first5"}
    n5 = {c: A for c, A in watch.items() if A["group"] == "new5"}
    rows = []
    for name in names:
        sw = {c: A["V"][name] for c, A in watch.items()}
        sm = {k: {c: A["V"][name] for c, A in v.items()} for k, v in mk.items()}
        for fq in [(0.05, 0.15), (0.03, 0.10), (0.07, 0.20), "40/-40"]:
            th = (40, -40) if fq == "40/-40" else X.thq(sw, f5, "2020-07-01", "2023-12-31", *fq)
            row = {"算法": name, "频率": fq if isinstance(fq, str) else f"{int(fq[0] * 100)}%/{int(fq[1] * 100)}%"}
            rng = np.random.default_rng(8)
            for col, stocks, a, b in (("选参", f5, "2020-07-01", "2023-12-31"), ("验证A", f5, "2024-01-02", "2026-11-26"),
                                      ("验证B", n5, "2000-01-01", "2026-11-26")):
                row[col], nn = X.evaluate(stocks, a, b, sw, th)
                row[col + "比随机"] = row[col] - X.evaluate_rand(stocks, a, b, sw, th, rng, reps=3)
                if col == "验证A":
                    row["对数/年"] = nn
            for k, stocks in mk.items():
                thm = (40, -40) if fq == "40/-40" else X.thq(sm[k], stocks, "2019-01-01", "2020-12-31", *fq)
                for per, a, b in (("19-20", "2019-01-01", "2020-12-31"), ("21-23", "2021-01-01", "2023-12-29")):
                    r, _ = X.evaluate(stocks, a, b, sm[k], thm)
                    row[f"{k}{per}比随机"] = r - X.evaluate_rand(stocks, a, b, sm[k], thm, rng, reps=1)
            rows.append({k: (round(v, 2) if isinstance(v, float) else v) for k, v in row.items()})
            print(rows[-1], flush=True)
    pd.DataFrame(rows).to_csv("/home/claude/w10/mature_results.csv", index=False)


if __name__ == "__main__":
    main()
