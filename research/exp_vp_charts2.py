"""量价图第二轮（2026-12-17）：按图的原意把规则改成“一段量价走势”，不是单日。

图1/6：放量拉升末端（10 日涨 ≥ 20%、近 5 日均额 ≥ 之前 20 日 2 倍）、量价同步放大的上涨波（20 日涨 ≥ 25%、末 5 日均额 ≥ 开头 5 日 2 倍）
图1  ：放量杀跌末端（10 日跌 ≥ 20%、近 5 日均额 ≥ 之前 20 日 1.5 倍）
图2  ：缩量上涨波 / 缩量下跌波（10 日涨跌 ≥ 10%、近 5 日均额 ≤ 前 5 日 0.8）
图3  ：地量区（从 120 日高点跌 30% 以上、10 日均额 ≤ 120 日均额一半、10 日振幅 ≤ 8%）
图4  ：放量不涨（3 日均额 ≥ 2 倍、3 日涨跌 ±2% 内、60 日区间上部）；箱体放量不跌（跌 30% 后 20 日不创新低、振幅 ≤ 15%、均额 ≥ 之前 60 日 1.3 倍）
图5  ：地量横盘（40 日振幅 ≤ 15%、20 日均额 ≤ 120 日均额 0.6、在 120 日区间下半）
图7  ：二次放量突破（15~60 天前有一根前量阳线：涨 ≥ 5%、量 ≥ 2.5 倍；之后收盘都守在它最低价上方；今天量超过前量、阳线、收盘创前量以来新高）
加 40 天周期；样本内 2016-21 定结论，样本外 2022-26 看是否还在。
"""
import sys

import numpy as np
import pandas as pd

import exp_vp_charts as V
from exp_vp_charts import C, OUT

HS = (5, 10, 20, 40)


def rules2(g):
    o, h, l, c, v = (g[k].astype(float) for k in ("open", "high", "low", "close", "amount"))
    pc = c.shift(1)
    v20p = v.rolling(20).mean().shift(5)          # 近 5 日之前的 20 日均额
    v5 = v.rolling(5).mean()
    v5prev = v5.shift(5)
    r10 = c / c.shift(10) - 1
    r20 = c / c.shift(20) - 1
    pos = g.pos60
    hi120, lo120 = h.rolling(120).max(), l.rolling(120).min()
    v120 = v.rolling(120).mean()
    S = {}
    S["R1_放量拉升末端"] = (r10 >= 0.20) & (v5 >= 2 * v20p)
    S["R1_量价同步放大上涨波"] = (r20 >= 0.25) & (v5 >= 2 * v.shift(15).rolling(5).mean())
    S["R2_放量杀跌末端"] = (r10 <= -0.20) & (v5 >= 1.5 * v20p)
    S["R3_缩量上涨波"] = (r10 >= 0.10) & (v5 <= 0.8 * v5prev)
    S["R3_缩量下跌波"] = (r10 <= -0.10) & (v5 <= 0.8 * v5prev)
    v10 = v.rolling(10).mean()
    rng10 = h.rolling(10).max() / l.rolling(10).min() - 1
    S["R4_地量区"] = (c <= 0.7 * hi120) & (v10 <= 0.5 * v120) & (rng10 <= 0.08)
    v3 = v.rolling(3).mean()
    S["R5_放量不涨"] = (v3 >= 2 * v.rolling(20).mean().shift(3)) & ((c / c.shift(3) - 1).abs() <= 0.02) & (pos >= 0.8)
    lo20, hi20 = l.rolling(20).min(), h.rolling(20).max()
    v20 = v.rolling(20).mean()
    v60p = v.rolling(60).mean().shift(20)
    lo60p = l.rolling(60).min().shift(20)
    S["R5_箱体放量不跌"] = ((c <= 0.7 * hi120) & (lo20 >= 0.98 * lo60p) & (hi20 / lo20 - 1 <= 0.15) & (v20 >= 1.3 * v60p))
    rng40 = h.rolling(40).max() / l.rolling(40).min() - 1
    S["R7_地量横盘"] = (rng40 <= 0.15) & (v20 <= 0.6 * v120) & ((c - lo120) / (hi120 - lo120) <= 0.5)
    # 二次放量突破
    vv, cc, ll, oo = v.to_numpy(), c.to_numpy(), l.to_numpy(), o.to_numpy()
    v20a = v.rolling(20).mean().shift(1).to_numpy()
    pca = pc.to_numpy()
    burst = (cc / pca - 1 >= 0.05) & (vv >= 2.5 * v20a)
    n = len(cc)
    out = np.zeros(n, bool)
    bidx = np.flatnonzero(burst)
    for i in range(60, n):
        if not (cc[i] > oo[i]):
            continue
        cand = bidx[(bidx <= i - 15) & (bidx >= i - 60)]
        if not len(cand):
            continue
        f = cand[-1]
        if vv[i] > vv[f] and cc[f + 1:i].min() >= ll[f] and cc[i] >= cc[f:i].max():
            out[i] = True
    S["R8_二次放量突破"] = pd.Series(out, index=g.index)
    # 第一轮的对照
    S1 = C.vp_signals(g)
    S["(一轮)高位天量"] = pd.Series(S1["VP_climax_top"], index=g.index)
    S["(一轮)后量超前量突破"] = pd.Series(S1["VP_breakout"], index=g.index)
    return {k: x.fillna(False).astype(bool).to_numpy() for k, x in S.items()}


def events2():
    rows = []
    for name, gen in V.SETS.items():
        parts = []
        for code, b in gen():
            if len(b) < 200:
                continue
            g = C.base_features(b)
            S = rules2(g)
            o, c = g.open.to_numpy(float), g.close.to_numpy(float)
            df = pd.DataFrame({"date": g.date.to_numpy(), "code": code})
            for h in HS:
                df[f"f{h}"] = np.r_[c[h:], np.full(h, np.nan)] / np.r_[o[1:], np.nan] - 1
            for k, x in S.items():
                df[k] = x
            parts.append(df.iloc[120:])
        a = pd.concat(parts, ignore_index=True)
        for h in HS:
            a[f"f{h}"] = a[f"f{h}"].clip(-0.7, 2.0)
            a[f"x{h}"] = a[f"f{h}"] - a.groupby("date")[f"f{h}"].transform("mean")
        a["per"] = np.where(a.date < "2016-01-01", "", np.where(a.date <= "2021-12-31", "样本内", "样本外"))
        a = a[a.per != ""]
        days = a.groupby("per").size() / 244
        for k in S:
            for per, s in a[a[k]].groupby("per"):
                # 同一只票连续多天成立只算第一天（避免一段走势重复计数）
                s = s.sort_values(["code", "date"])
                first = s.groupby("code").date.shift(1).isna() | (s.index.to_series().diff() != 1)
                s = s[first.to_numpy()]
                r = {"组": name, "规则": k, "区间": per, "次数": len(s), "每股每年": round(len(s) / days[per], 2)}
                for h in HS:
                    x = s[f"x{h}"].dropna()
                    r[f"超额{h}"] = round(x.mean() * 100, 2)
                    r[f"t{h}"] = round(x.mean() / (x.std() / np.sqrt(max(len(x), 2))), 1) if len(x) > 2 else None
                r["绝对20"] = round(s["f20"].mean() * 100, 2)
                rows.append(r)
                print(r, flush=True)
    pd.DataFrame(rows).to_csv(OUT / "vp_charts2_events.csv", index=False)


if __name__ == "__main__":
    events2()
