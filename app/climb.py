"""底部放量、慢慢爬升、还没暴涨的票（2026-12-24 用户：照宇信科技 300674 涨停突破前那段找）。

条件（每天收盘，或盘中用现价当收盘；前复权）：
- 先跌过：近 60 日最低点在 8–32 个交易日前，且比它之前 60 天的最高低 ≥ 20%。
- 慢慢涨：从最低点涨 15%–45%；其间收盘回撤 ≤ 12%；从最低点后第 3 天起 ≥ 75% 的天数收在 10 日线上（含 1% 以内）。
- 放量：最低点以来日均量 ≥ 最低点前 20 天的 1.4 倍；上涨日均量 ≥ 下跌日均量的 1.1 倍。
- 均线：收盘 > 60 日线、10 日线 > 20 日线、20 日线比 5 天前高。
- 横着等突破、还没暴涨：近 5 天收盘最高 ÷ 最低 ≤ 1.09；近 5 天没有单日涨 ≥ 9%；离最低点以来最高 ≤ 9%。
- 排除 ST、北交所、日均成交额 < 5000 万、上市不满 150 天。
排序分 = 四项当天排名百分位平均：涨跌日量比、放量倍数、走势平滑（收盘对直线的 R²）、近 5 天收得紧。
"""
import warnings

import numpy as np

CONDS = ["先跌过", "慢慢涨", "回撤小", "沿10日线", "放量", "涨日量大", "均线", "横盘", "没暴涨", "离前高近", "流动性"]


def ma(x, n):
    c = np.nancumsum(np.nan_to_num(x), 0); r = np.full(x.shape, np.nan); r[n - 1:] = c[n - 1:]; r[n:] -= c[:-n]
    return r / n


def at(C, H, L, V, A, t, M):
    """第 t 天全部股票的条件（[N, 11]）和指标。M = (ma10, ma20, ma60)。"""
    n = C.shape[1]; cols = np.arange(n); w = slice(t - 59, t + 1)
    ok = np.isfinite(C[t - 119:t + 1]).sum(0) >= 118
    lw = np.where(np.isfinite(L[w]), L[w], np.inf); k = lw.argmin(0); lo = lw[k, cols]; ago = 59 - k; li = t - ago
    d = np.arange(t - 32, t + 1)[:, None]; after = d >= li[None, :]                      # 最低点以来
    c, v = C[t - 32:t + 1], V[t - 32:t + 1]; ret = C[t - 32:t + 1] / C[t - 33:t] - 1
    hh = np.arange(t - 119, t + 1)[:, None]; before = (hh < li) & (hh >= li - 60)
    hi0 = np.nanmax(np.where(before, H[t - 119:t + 1], np.nan), 0)
    gain = C[t] / lo - 1; ca = np.where(after, c, np.nan)
    dd = np.nanmin(ca / np.fmax.accumulate(ca, 0) - 1, 0)
    a3 = d >= li[None, :] + 3; on = np.nansum(a3 & (c >= M[0][t - 32:t + 1] * .99), 0) / np.maximum(a3.sum(0), 1)
    b20 = (hh < li) & (hh >= li - 20); v0 = np.nanmean(np.where(b20, V[t - 119:t + 1], np.nan), 0)
    a1 = d > li[None, :]; vr = np.nanmean(np.where(a1, v, np.nan), 0) / v0
    up = np.nanmean(np.where(a1 & (ret > 0), v, np.nan), 0) / np.nanmean(np.where(a1 & (ret < 0), v, np.nan), 0)
    c5 = C[t - 4:t + 1]; tight = np.nanmax(c5, 0) / np.nanmin(c5, 0); top = np.nanmax(np.where(after, H[t - 32:t + 1], np.nan), 0)
    x = np.where(after, d, np.nan).astype(float); y = np.log(ca); xm, ym = x - np.nanmean(x, 0), y - np.nanmean(y, 0)
    r2 = np.nansum(xm * ym, 0) ** 2 / (np.nansum(xm ** 2, 0) * np.nansum(ym ** 2, 0))
    F = np.column_stack([(ago >= 8) & (ago <= 32) & (lo / hi0 <= .8), (gain >= .15) & (gain <= .45), dd >= -.12, on >= .75, vr >= 1.4, up >= 1.1,
                         (C[t] > M[2][t]) & (M[0][t] > M[1][t]) & (M[1][t] > M[1][t - 5]), tight <= 1.09, np.nanmax(ret[-5:], 0) < .09, C[t] / top - 1 >= -.09,
                         ok & (np.nanmean(A[t - 5:t], 0) >= 5e7)])
    return F, {"gain": gain, "ago": ago, "vr": vr, "up": up, "tight": tight - 1, "r2": r2, "top": top, "lo": lo, "drop": lo / hi0 - 1, "dd": dd, "ma10": M[0][t], "ma60": M[2][t]}


def score(I, j):
    p = lambda x, s=1: np.argsort(np.argsort(s * x)) / max(1, len(x) - 1)      # noqa: E731
    return 25 * (p(np.minimum(I["up"][j], 3)) + p(np.minimum(I["vr"][j], 4)) + p(I["r2"][j]) + p(I["tight"][j], -1))


def study(O, C, H, L, V, A, bad, start=121):
    """历史上每次出现，次日开盘买（一字买不到），之后 5 / 10 / 20 天比同一天全部股票；20 天内最高涨过 20%、最低跌过 10% 的比例。
    形态 = 第一次符合（20 天内只算一次）；高分 = 其中当天分数前一半；突破 = 符合后 5 天内，收盘过最低点以来最高、量 ≥ 前 5 天均量 1.5 倍、没封涨停。"""
    M = (ma(C, 10), ma(C, 20), ma(C, 60)); T, N = C.shape; last = {k: np.full(N, -99) for k in "abc"}; ev = {k: [] for k in "abc"}
    seen = np.full(N, -99); top = np.full(N, np.nan)
    for t in range(start, T - 21):
        F, I = at(C, H, L, V, A, t, M); hit = F.all(1) & ~bad
        ok = F[:, 10] & ~bad & np.isfinite(O[t + 1]); buy = np.where(H[t + 1] > L[t + 1], O[t + 1], np.nan)
        r = [C[t + n] / buy - 1 for n in (5, 10, 20)] + [np.nanmax(H[t + 1:t + 21], 0) / buy - 1 >= .2, np.nanmin(L[t + 1:t + 21], 0) / buy - 1 <= -.1]
        b = [np.nanmean(x[ok]) for x in r]
        sig = {"a": hit & (t - last["a"] > 20)}; j = np.flatnonzero(hit); g = np.zeros(N, bool)
        if len(j):
            sc = score(I, j); g[j[sc >= np.median(sc)]] = True
        sig["b"] = g & (t - last["b"] > 20)
        sig["c"] = (t - seen <= 5) & (C[t] > top) & (V[t] >= 1.5 * np.nanmean(V[t - 5:t], 0)) & (C[t] < H[t] * .9999) & (t - last["c"] > 20)
        for k, m in sig.items():
            for x in np.flatnonzero(m & np.isfinite(buy)):
                last[k][x] = t; ev[k].append([t, *[z[x] for z in r], *b])
        seen[hit] = t; top = np.where(hit, I["top"], np.fmax(top, H[t]))
    return {k: np.array(v, float) for k, v in ev.items()}


def panel():
    """(FxPanel, 用今天现价补上的数组, 名字)。今天的成交量按已过的交易时间折算成全天。"""
    from . import factors, market, quotes
    P = factors.FxPanel(); T = str(market.today()); k = {s: j for j, s in enumerate(P.syms)}
    arr = [P.open, P.close, P.high, P.low, P.to * 1.0, P.amt]
    if P.dates[-1] < T and market.is_trading_day(market.today()):
        q = quotes.get(sorted(s for s in P.syms if s[-2:] in ("SH", "SZ"))); row = np.full((6, P.N), np.nan); now = market.now(); m = now.hour * 60 + now.minute
        frac = min(1.0, max(.05, (min(m, 690) - 570 + max(0, min(m, 900) - 780)) / 240))
        for s, x in q.items():
            if x.get("halted") or not x.get("price") or not (x.get("time") or "").startswith(T) or not x.get("open"):
                continue
            j = k[s]; pc = x.get("prev_close"); c0 = arr[1][-1, j]
            if pc and c0 > 0 and abs(pc / c0 - 1) > .002:            # 今天除权：历史价按昨收对齐
                for z in arr[:4]:
                    z[:, j] *= pc / c0
            row[:, j] = (x["open"], x["price"], x["high"], x["low"], (x.get("turnover") or np.nan) / frac, (x.get("amount") or np.nan) / frac)
        arr = [np.vstack([a, r]) for a, r in zip(arr, row)]
        P.dates = np.append(P.dates, T)
    return P, arr


def like(O, C, H, L, V, A, t, M, tpl):
    """和模板比形状：把最低点对齐，比较最低点前 15 天到现在的走势和量能（长度不同就拉伸到一样）。返回距离（越小越像，不合格为 inf）和硬条件。"""
    N = C.shape[1]; F, I = at(C, H, L, V, A, t, M); d = np.full(N, np.inf)
    hard = F[:, [0, 1, 6, 8, 10]].all(1) & (I["tight"] <= .12) & (C[t] / I["top"] - 1 >= -.06) & (I["ago"] >= 10) & (I["ago"] <= 25)
    for j in np.flatnonzero(hard):
        k = t - int(I["ago"][j]); x = slice(k, t + 1); c = C[x, j]; o = O[x, j]; ret = c[1:] / C[k:t, j] - 1
        if not np.isfinite(C[k - 21:t + 1, j]).all() or not np.isfinite(V[k - 21:t + 1, j]).all():
            continue
        if ret[:3].max() < .05 or ret.min() < -.07 or (c[1:] >= o[1:]).mean() < .45:       # 见底后 3 天内有大阳、没有大阴、阳线多
            continue
        if (c[4:] < M[0][k + 4:t + 1, j] * .985).sum() > 1:                                # 基本没跌破 10 日线
            continue
        if V[t - 4:t + 1, j].mean() < 1.0 * V[k + 1:k + 6, j].mean():                       # 量能是越来越大，不是一次性
            continue
        u = shape(C, V, k, t, j); d[j] = np.sqrt(((u[0] - tpl[0]) ** 2).mean()) / .06 + .5 * np.sqrt(((u[1] - tpl[1]) ** 2).mean())
    return d, I


def shape(C, V, k, t, j, n=20):
    q = np.linspace(0, t - k, n); pre = C[k - 15:k, j] / C[k, j] - 1; post = np.interp(q, np.arange(t - k + 1), C[k:t + 1, j] / C[k, j] - 1)
    v = V[k - 16:t + 1, j]; v = np.convolve(v, np.ones(3) / 3, "same") / V[k - 21:k, j].mean()
    return np.r_[pre, post], np.log(np.r_[v[1:16], np.interp(q, np.arange(t - k + 1), v[16:])])


def main(check="300674.SZ", day="2026-12-18"):
    warnings.filterwarnings("ignore")
    import json
    from . import restricted
    P, (O, C, H, L, V, A) = panel(); names = [P.names.get(s, "") for s in P.syms]; ds = list(P.dates)
    bad = np.array(["ST" in n.upper() or "退" in n or s.endswith(".BJ") for s, n in zip(P.syms, names)]); M = (ma(C, 10), ma(C, 20), ma(C, 60)); T = len(C) - 1
    j0 = list(P.syms).index(check); t0 = ds.index(day); _, I0 = at(C, H, L, V, A, t0, M); tpl = shape(C, V, t0 - int(I0["ago"][j0]), t0, j0)
    print("日期", ds[0], ds[-1], "模板自己的距离", like(O, C, H, L, V, A, t0, M, tpl)[0][j0])
    d, I = like(O, C, H, L, V, A, T, M, tpl); d[bad] = np.inf; o = [j for j in np.argsort(d)[:16] if np.isfinite(d[j])]; print("符合", int(np.isfinite(d).sum()))
    lk = restricted.lookup([P.syms[j] for j in o])

    def out(j, t, x):
        s = slice(max(0, t - 69), t + 1); f = lambda z, n=3: [None if not np.isfinite(y) else round(float(y), n) for y in z[s, j]]      # noqa: E731
        print("J" + json.dumps({"s": P.syms[j], "n": names[j], "d": [str(z) for z in ds[s]], "o": f(O), "h": f(H), "l": f(L), "c": f(C), "v": f(V, 2), "x": x}, ensure_ascii=False))
    out(j0, t0, {})
    for j in o:
        out(j, T, {"dist": round(float(d[j]), 2), "gain": round(float(I["gain"][j]), 3), "ago": int(I["ago"][j]), "top": round(float(I["top"][j]), 2), "ma10": round(float(M[0][T, j]), 2),
                   "chg": round(float(C[T, j] / C[T - 1, j] - 1), 4), "vr": round(float(I["vr"][j]), 1), "amt": round(float(np.nanmean(A[T - 5:T, j]) / 1e8), 1), "limit": bool(lk.get(P.syms[j]))})
    ev = {3: [], 10: []}; last = np.full(P.N, -99)
    for t in range(121, T - 20):
        e, _ = like(O, C, H, L, V, A, t, M, tpl); e[bad] = np.inf; buy = np.where(H[t + 1] > L[t + 1], O[t + 1], np.nan)
        F, _ = at(C, H, L, V, A, t, M); ok = F[:, 10] & ~bad & np.isfinite(buy)
        r = [C[t + 10] / buy - 1, C[t + 20] / buy - 1, (np.nanmax(H[t + 1:t + 21], 0) / buy - 1 >= .2).astype(float), (np.nanmin(L[t + 1:t + 21], 0) / buy - 1 <= -.1).astype(float)]
        b = [np.nanmean(x[ok]) for x in r]; c = [j for j in np.argsort(e) if np.isfinite(e[j]) and np.isfinite(buy[j])]
        for n in ev:
            for j in c[:n]:
                if n == 3 or t - last[j] > 20:
                    ev[n].append([t, *[x[j] for x in r], *b])
                if n == 10 and t - last[j] > 20:
                    last[j] = t
    for n, e in ev.items():
        e = np.array(e, float)
        if len(e) < 20:
            print("历史 前", n, "太少", len(e)); continue
        print("历史 每天最像的前", n, len(e), "次", len(set(e[:, 0])), "天 10天", (np.nanmean(e[:, 1]) * 100).round(2), "同日", (e[:, 5].mean() * 100).round(2), "20天", (np.nanmean(e[:, 2]) * 100).round(2), "同日", (e[:, 6].mean() * 100).round(2),
              "涨过20%", (e[:, 3].mean() * 100).round(0), "同日", (e[:, 7].mean() * 100).round(0), "跌过10%", (e[:, 4].mean() * 100).round(0), "同日", (e[:, 8].mean() * 100).round(0))


if __name__ == "__main__":
    main()
