"""分时卖出法则（用户给的 6 张图）用 5 分钟K线检验（2026-12-17）。
数据：自选 10 只 2020-01 ~ 2026-11 的 5 分钟K线（/home/claude/min5/min5.parquet，前复权）。
每条法则在信号那根 5 分钟K线收盘卖出，比较“卖掉”和“拿到收盘 / 拿到次日收盘”：
  留到收盘的收益 = 收盘 / 信号价 − 1（负数说明卖对了）；同一时刻全部交易日的平均作对照（去掉日内固定的漂移）。
法则一用全市场日线（research/exp_gap.py 的“个股独立高开”）检验，这里不重复。
"""
import numpy as np
import pandas as pd

d = pd.read_parquet("/home/claude/min5/min5.parquet").sort_values(["code", "date", "time"]).reset_index(drop=True)
d = d[(d.close > 0) & (d.open > 0) & (d.high > 0) & (d.low > 0)]
days = []
for (code, date), g in d.groupby(["code", "date"], sort=False):
    if len(g) < 40:
        continue
    days.append((code, date, g))
dly = d.groupby(["code", "date"]).agg(o=("open", "first"), c=("close", "last"), h=("high", "max"), l=("low", "min"), v=("volume", "sum")).reset_index()
dly["pc"] = dly.groupby("code").c.shift(1)
dly["c1"] = dly.groupby("code").c.shift(-1)
dly["c5ago"] = dly.groupby("code").c.shift(5)
DK = {(r.code, r.date): r for r in dly.itertuples()}

# 对照：每个时刻卖出 → 收盘 / 次日收盘 的平均
base = {}
for code, date, g in days:
    k = DK[(code, date)]
    if not (k.c1 == k.c1):
        continue
    for t, px in zip(g.time, g.close):
        base.setdefault(t, []).append((k.c / px - 1, k.c1 / px - 1))
BASE = {t: (np.mean([a for a, _ in v]), np.mean([b for _, b in v])) for t, v in base.items()}

ev = {k: [] for k in ("二 开盘拉旗杆", "三 高位剧烈震荡", "四 阶梯式阴跌", "五 快速拉升量没跟上", "六 低开高走量萎缩")}


def add(name, code, date, i, g):
    k = DK[(code, date)]
    if not (k.c1 == k.c1):
        return
    t = g.time.iloc[i]
    px = g.close.iloc[i]
    b = BASE.get(t, (0, 0))
    ev[name].append({"code": code, "date": date, "t": t, "hold_close": k.c / px - 1, "hold_next": k.c1 / px - 1,
                     "x_close": k.c / px - 1 - b[0], "x_next": k.c1 / px - 1 - b[1]})


for code, date, g in days:
    k = DK[(code, date)]
    pc = k.pc
    if not (pc == pc):
        continue
    g = g.reset_index(drop=True)
    c, h, l, v, amt = g.close.to_numpy(), g.high.to_numpy(), g.low.to_numpy(), g.volume.to_numpy(float), g.amount.to_numpy(float)
    vwap = np.cumsum(amt) / np.maximum(np.cumsum(v), 1)
    vwap = np.where(np.isfinite(vwap) & (vwap > 0), vwap, c)
    # 前复权价和成交额不同口径：均价线用成交额/量会偏，改成按价格的成交量加权
    tp = (h + l + c) / 3
    vwap = np.cumsum(tp * v) / np.maximum(np.cumsum(v), 1)
    o0 = g.open.iloc[0]
    # 二 开盘拉旗杆：开盘后 20 分钟内冲高 ≥ 3%（相对开盘）且这几根量是全天平均 3 倍以上，到 10:00 回落一半以上 → 10:00 卖
    first = g.time <= "0950"
    if first.sum() >= 3:
        hi = h[first.to_numpy()].max()
        spike = hi / o0 - 1
        i10 = int(np.flatnonzero(g.time.to_numpy() <= "1000")[-1])
        vfirst = v[first.to_numpy()].mean()
        if spike >= 0.03 and vfirst >= 3 * v.mean() and c[i10] <= o0 + 0.5 * (hi - o0):
            add("二 开盘拉旗杆", code, date, i10, g)
    # 三 高位剧烈震荡：前 5 日涨 ≥ 15%（连续上涨末端），上午 5 分钟涨跌超过 1% 的有 6 根以上，上午振幅 ≥ 6% → 11:30 卖
    am = (g.time <= "1130").to_numpy()
    if k.c5ago == k.c5ago and pc / k.c5ago - 1 >= 0.15 and am.sum() >= 20:
        r5 = np.abs(np.diff(np.r_[o0, c[am]]) / np.r_[o0, c[am]][:-1])
        if (r5 >= 0.01).sum() >= 6 and h[am].max() / l[am].min() - 1 >= 0.06:
            add("三 高位剧烈震荡", code, date, int(np.flatnonzero(am)[-1]), g)
    # 四 阶梯式阴跌：上午四个半小时段的高点一个比一个低、低点一个比一个低，价格一直在均价线下 → 11:30 卖
    if am.sum() >= 24:
        idx = np.flatnonzero(am)[:24]
        blocks = [idx[j:j + 6] for j in range(0, 24, 6)]
        hs = [h[b].max() for b in blocks]; ls = [l[b].min() for b in blocks]
        if all(hs[j + 1] < hs[j] for j in range(3)) and all(ls[j + 1] < ls[j] for j in range(3)) and (c[idx[6:]] < vwap[idx[6:]]).mean() >= 0.9:
            add("四 阶梯式阴跌", code, date, int(idx[-1]), g)
    # 五 快速拉升、量没持续放大、均价线没跟上，调头卖：30 分钟内涨 ≥ 3%，拉升后半段量 < 前半段，价格高出均价线 ≥ 2%，出现第一根阴线
    done5 = False
    for i in range(6, len(c) - 2):
        if done5:
            break
        lo = l[i - 6:i].min()
        if c[i] / lo - 1 >= 0.03 and v[i - 2:i + 1].mean() < v[i - 5:i - 2].mean() and c[i] / vwap[i] - 1 >= 0.02 and c[i + 1] < c[i]:
            add("五 快速拉升量没跟上", code, date, i + 1, g)
            done5 = True
    # 六 低开高走、量能萎缩：开盘低于昨收 2% 以上，从低点涨 ≥ 4%，之后 3 根量不到上涨段平均一半且价格调头 → 卖
    if o0 / pc - 1 <= -0.02:
        imin = int(np.argmin(l[:12]))
        for i in range(imin + 3, len(c) - 3):
            if c[i] / l[imin] - 1 >= 0.04:
                vup = v[imin:i + 1].mean()
                j = i + 3
                if v[i + 1:j + 1].mean() < 0.5 * vup and c[j] < c[i]:
                    add("六 低开高走量萎缩", code, date, j, g)
                break

rows = []
for name, lst in ev.items():
    df = pd.DataFrame(lst)
    if df.empty:
        rows.append({"法则": name, "次数": 0}); continue
    r = {"法则": name, "次数": len(df), "股票": df.code.nunique()}
    for k in ("hold_close", "x_close", "hold_next", "x_next"):
        r[k] = round(df[k].mean() * 100, 2)
    r["卖对比例_收盘"] = round((df.hold_close < 0).mean() * 100, 1)
    r["卖对比例_次日"] = round((df.hold_next < 0).mean() * 100, 1)
    r["t_x_close"] = round(df.x_close.mean() / (df.x_close.std() / np.sqrt(len(df))), 1) if len(df) > 2 else None
    rows.append(r)
out = pd.DataFrame(rows)
print(out.to_string())
out.to_csv("results/fenshi_rules.csv", index=False)
