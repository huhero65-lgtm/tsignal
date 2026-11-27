"""借鉴 KHunter / a-stock-data-quant 的形态：事件研究（事件后 10 日绝对收益 f10、相对收益 x10），样本内 / 外分开。"""
import sys, numpy as np, pandas as pd
sys.path.insert(0, "..")
from indicators import base_features
SW = "/home/claude/swing/"
p = pd.read_parquet(SW + "panel.parquet"); f = pd.read_parquet(SW + "features.parquet")
rows = []
for cd, g0 in p.groupby("code", sort=False):
    x = g0[["date", "aopen", "ahigh", "alow", "aclose", "amount"]].rename(columns=lambda c: c[1:] if c.startswith("a") and c != "amount" else c)
    g = base_features(x)
    o, h, l, c = g.open, g.high, g.low, g.close
    atr = g.atr; body = (c - o); ab = body.abs()
    lowpos = (g.pos60 <= 0.3) | (g.dev20 <= -1); highpos = (g.pos60 >= 0.7) | (g.dev20 >= 1)
    E = {}
    # 启明星 / 黄昏星
    E["B_morning_star"] = (body.shift(2) < -0.5 * atr) & (ab.shift(1) <= 0.3 * atr) & (np.maximum(o, c).shift(1) < c.shift(2)) & (body > 0.5 * atr) & (c > (o.shift(2) + c.shift(2)) / 2)
    E["T_evening_star"] = (body.shift(2) > 0.5 * atr) & (ab.shift(1) <= 0.3 * atr) & (np.minimum(o, c).shift(1) > c.shift(2)) & (body < -0.5 * atr) & (c < (o.shift(2) + c.shift(2)) / 2)
    # 多方炮 / 空方炮
    E["B_two_crows_rev"] = (body.shift(2) > 0) & (body.shift(1) < 0) & (body > 0) & (c > c.shift(2)) & (l.shift(1) > l.shift(2))
    E["T_three_bear"] = (body.shift(2) < 0) & (body.shift(1) > 0) & (body < 0) & (c < c.shift(2)) & (h.shift(1) < h.shift(2))
    # 布林带回到带内
    ma = c.rolling(20).mean(); sd = c.rolling(20).std()
    lb, ub = ma - 2 * sd, ma + 2 * sd
    E["B_boll_back"] = (c.shift(1) < lb.shift(1)) & (c > lb)
    E["T_boll_back"] = (c.shift(1) > ub.shift(1)) & (c < ub)
    # V 反：10 日跌 ≥ 15% 后 3 日涨 ≥ 8%
    E["B_v_rev"] = (c.shift(3) / c.rolling(13).max() - 1 <= -0.15) & (c / c.shift(3) - 1 >= 0.08)
    E["T_inv_v"] = (c.shift(3) / c.rolling(13).min() - 1 >= 0.15) & (c / c.shift(3) - 1 <= -0.08)
    # 超跌反弹：RSI(6) < 20 后当天阳线
    d = c.diff(); up = d.clip(lower=0).ewm(alpha=1 / 6, adjust=False).mean(); dn = (-d.clip(upper=0)).ewm(alpha=1 / 6, adjust=False).mean()
    rsi6 = 100 - 100 / (1 + up / dn.replace(0, np.nan))
    E["B_oversold_bounce"] = (rsi6.shift(1) < 20) & (body > 0) & (c > c.shift(1))
    E["T_overbought_drop"] = (rsi6.shift(1) > 80) & (body < 0) & (c < c.shift(1))
    # W 底 / M 顶：最近两个缠论底分型低点相差 < 3%，相隔 10~60 天，今天收盘突破两底之间最高点（颈线）
    bi = np.flatnonzero(g.B_chan.to_numpy()); ti = np.flatnonzero(g.T_chan.to_numpy())
    wb = np.zeros(len(g), bool); mt = np.zeros(len(g), bool)
    L, H, C = l.to_numpy(), h.to_numpy(), c.to_numpy()
    for idx, other, arr, sgn in ((bi, wb, L, 1), (ti, mt, H, -1)):
        for a_, b_ in zip(idx[:-1], idx[1:]):
            i1, i2 = a_ - 1, b_ - 1                         # 分型极值在确认日前一天
            if not (10 <= i2 - i1 <= 60):
                continue
            p1, p2 = (arr[i1 - 1:i1 + 2].min(), arr[i2 - 1:i2 + 2].min()) if sgn == 1 else (arr[i1 - 1:i1 + 2].max(), arr[i2 - 1:i2 + 2].max())
            if abs(p2 / p1 - 1) > 0.03:
                continue
            neck = H[i1:i2 + 1].max() if sgn == 1 else L[i1:i2 + 1].min()
            for t in range(b_, min(b_ + 15, len(g))):     # 15 天内突破颈线
                if (sgn == 1 and C[t] > neck) or (sgn == -1 and C[t] < neck):
                    other[t] = True
                    break
    E["B_w_bottom"] = wb; E["T_m_top"] = mt
    out = pd.DataFrame({"code": cd, "date": g.date})
    for k, v in E.items():
        out[k] = pd.Series(v).fillna(False).astype(bool).to_numpy()
    out["lowpos"] = lowpos.to_numpy(); out["highpos"] = highpos.to_numpy()
    rows.append(out)
X = pd.concat(rows, ignore_index=True)
X = f[["code", "date", "f10", "x10"]].merge(X, on=["code", "date"], how="left")
X.to_parquet(SW + "patterns2.parquet")
base_f, base_x = X.f10.mean(), X.x10.mean()
print(f"基线 f10={base_f*100:+.2f}% x10={base_x*100:+.2f}%")
IS = X.date < "2021-01-01"
for k in [c for c in X.columns if c[:2] in ("B_", "T_")]:
    m = X[k].fillna(False).astype(bool)
    for cond_name, cond in (("全部", m), ("高低位", m & (X.lowpos if k[0] == "B" else X.highpos).fillna(False))):
        r = []
        for nm, sel in (("IS", IS), ("OOS", ~IS)):
            mm = cond & sel
            r.append(f"{nm} n={mm.sum():6d} f10={X.f10[mm].mean()*100:+.2f}% x10={X.x10[mm].mean()*100:+.2f}%")
        print(f"{k:18s} {cond_name:4s} | " + " | ".join(r))
