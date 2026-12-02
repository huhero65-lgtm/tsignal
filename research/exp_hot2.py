"""热点打法补测（2026-12-02，用户要求测"情绪周期过滤"和"更短的卖点"）。复用 exp_hot.py 的数据、事件和成交规则。

  python research/exp_hot2.py 本地数据目录 拉取数据目录 输出目录

情绪指标（每天，全市场，上市不满 5 个交易日的不算）：
  涨停溢价：昨天收盘涨停的股票，今天的平均涨跌（单只截在 ±25%），取 3 日平均
  涨停家数占比：收盘涨停只数 / 有行情只数，取 5 日平均
  炸板率：盘中碰到涨停但收盘没封住 /（封住 + 没封住），取 5 日平均
  最高连板：当天连续涨停天数最多的那只的板数
每个指标取它在过去 250 个交易日里的分位（只用当天及以前的数据），"好"= 溢价、涨停占比、最高连板在中位数以上，炸板率在中位数以下。
门槛（只在情绪好时开仓）：单项四种，以及"四项里至少三项好"；另列"情绪差"作对照。
  回调到 10 日线（A10）：每天挂单前看当天情绪，好才挂
  次日直接买（B）：看认定主线那天的情绪
新增卖点（都带 −10% 止损）：
  D1 / D2  持有 1 天 / 2 天（买入当天算第 0 天）
  NZ  当天收盘没封涨停，次日就卖（打板接力常用）
  EM  情绪转差（涨停溢价跌到过去一年中位数以下）或概念指数跌破 10 日线，次日卖
对照：方案 A 的卖点 TP（涨 20% 卖一半 + 概念破 10 日线）、B10（概念破 10 日线）。
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exp_hot as H  # noqa: E402

GATES = ["无", "溢价好", "涨停多", "炸板少", "连板高", "三项好", "情绪差"]
ENTRIES = ["A10", "B"]
EXITS = ["TP", "B10", "D1", "D2", "NZ", "EM"]


def sentiment(W):
    c = W["close"]
    age = c.notna().cumsum()
    live = c.notna() & (age > 5)
    up, hit = W["up_close"] & live, W["up_hit"] & live
    r = c.pct_change(fill_method=None).clip(-0.25, 0.25)
    n = live.sum(axis=1)
    zt = up.sum(axis=1)
    zb = (hit & ~up).sum(axis=1)
    prem = r.where(up.shift(1, fill_value=False) & live).mean(axis=1)
    streak = np.zeros(c.shape[1])
    lb = []
    U = up.to_numpy()
    for i in range(len(c)):
        streak = (streak + 1) * U[i]
        lb.append(streak.max())
    S = pd.DataFrame({"n": n, "zt": zt, "zb": zb, "prem": prem * 100, "lb": lb}, index=c.index)
    S["zt_ratio"] = S.zt / S.n.where(S.n > 0)
    S["zbl"] = S.zb / (S.zt + S.zb).where(S.zt + S.zb > 0)
    S["prem3"] = S.prem.rolling(3, min_periods=1).mean()
    S["zt5"] = S.zt_ratio.rolling(5, min_periods=1).mean()
    S["zb5"] = S.zbl.rolling(5, min_periods=1).mean()
    pct = lambda x: x.rolling(250, min_periods=120).apply(lambda w: (w <= w[-1]).mean(), raw=True)  # noqa: E731
    for k in ("prem3", "zt5", "zb5", "lb"):
        S[k + "_p"] = pct(S[k])
    good = pd.DataFrame({"溢价好": S.prem3_p >= 0.5, "涨停多": S.zt5_p >= 0.5, "炸板少": S.zb5_p <= 0.5, "连板高": S.lb_p >= 0.5})
    good = good.where(S.prem3_p.notna(), False)
    k = good.sum(axis=1)
    good["三项好"] = k >= 3
    good["情绪差"] = (k <= 1) & S.prem3_p.notna()
    good["无"] = True
    return S, good


class Sim2(H.Sim):
    def __init__(self, W, B, mret, good):
        super().__init__(W, B, mret)
        self.UC = W["up_close"].to_numpy()
        self.G = {g: good[g].reindex(self.dates).fillna(False).to_numpy() for g in good.columns}
        self.gate = "无"

    def entry(self, kind, j, t):
        g = self.G[self.gate]
        n = self.n
        if kind == "B":
            return super().entry("B", j, t) if g[t] else []
        if kind == "A10":
            for d in range(t, min(t + H.WIN, n - 1)):
                if not g[d]:
                    continue
                ma = self.ma(j, d, 10)
                if not np.isfinite(ma):
                    continue
                lim, i = ma * 1.01, d + 1
                if np.isfinite(self.L[i, j]) and self.L[i, j] <= lim and self.H[i, j] > self.L[i, j]:
                    return [(i, min(self.O[i, j], lim), 1.0)]
            return []
        raise ValueError(kind)

    def exit(self, kind, j, b, px, t, bcode):
        if kind in ("TP", "B10"):
            return super().exit(kind, j, b, px, t, bcode)
        n = self.n
        cap = {"D1": 1, "D2": 2}.get(kind, H.HOLD_CAP)
        bc = self.B[bcode].to_numpy() if bcode in self.B else None
        emo = self.G["溢价好"]
        e = b
        while e < n - 1:
            c = self.C[e, j]
            if np.isfinite(c):
                age = e - b
                sell = c <= px * (1 + H.STOP) or age + 1 >= cap
                if not sell and kind == "NZ":
                    sell = not self.UC[e, j]
                if not sell and kind == "EM":
                    x = bc[e - 9:e + 1] if bc is not None else None
                    sell = (not emo[e]) or (x is not None and np.isfinite(x).all() and bc[e] < x.mean() and age >= 1)
                if sell:
                    k = e + 1
                    while k < n and (not np.isfinite(self.TP[k, j]) or self.DO[k, j]):
                        k += 1
                    return [(k, self.TP[k, j], 1.0)] if k < n else []
            e += 1
        return []


def run(W, B, mret, ev, members, good, out):
    S = Sim2(W, B, mret, good)
    rows = []
    for _, e in ev.iterrows():
        t = int(e.i)
        cand = [(s, S.col[s]) for s in members.get(e.code, []) if s in S.col and S.eligible(S.col[s], t)]
        key = lambda x: -np.nan_to_num(S.r20(x[1], t), nan=-9)      # noqa: E731
        strong = sorted(cand, key=key)[:3]
        fill = sorted([x for x in cand if np.nan_to_num(S.corr(x[1], t, e.code), nan=0) >= 0.5], key=key)
        watch = sorted([x for x in cand if x[0] in H.WATCH], key=key)[:3]
        mixed = (watch + [x for x in fill if x not in watch])[:3]
        for layer, picks in (("自选优先+补齐", mixed), ("最强3只", strong)):
            for gate in GATES:
                S.gate = gate
                S._ec = {}
                for en in ENTRIES:
                    for xt in EXITS:
                        trades = [{**tr, "symbol": s} for s, j in picks for tr in S.trade(en, xt, j, t, e.code)]
                        rows.append({"layer": layer, "gate": gate, "entry": en, "exit": xt, "date": e.date, "cls": e.cls,
                                     "slots": 3, "filled": sum(tr["w"] for tr in trades),
                                     "ev_ex": sum(tr["w"] * tr["ex"] for tr in trades) / 3, "trades": trades})
    R = pd.DataFrame(rows)
    T = pd.DataFrame([{**tr, "layer": r.layer, "gate": r.gate, "entry": r.entry, "exit": r.exit, "date": r.date, "cls": r.cls}
                      for r in R.itertuples() for tr in r.trades])
    T.to_csv(Path(out) / "trades2.csv", index=False, encoding="utf-8-sig")
    res = []
    for (layer, gate, en, xt), g in R.groupby(["layer", "gate", "entry", "exit"]):
        tg = T[(T.layer == layer) & (T.gate == gate) & (T.entry == en) & (T.exit == xt)]
        m = {c: g[g.cls == c].ev_ex.mean() for c in ("对", "一般", "错")}
        be = -m["错"] / (m["对"] - m["错"]) if m["对"] > m["错"] and m["错"] < 0 else np.nan
        yr = g.assign(y=g.date.str[:4]).groupby("y").ev_ex.mean()
        active = g[g.filled > 0]
        res.append({"样本": layer, "情绪门槛": gate, "买点": en, "卖点": xt, "开仓事件": len(active), "总事件": len(g),
                    "成交率": g.filled.sum() / g.slots.sum(),
                    "每笔超额": np.average(tg.ex, weights=tg.w) if len(tg) else np.nan,
                    "每笔胜率": np.average(tg.ex > 0, weights=tg.w) if len(tg) else np.nan,
                    "每笔最差5%": tg.ex.quantile(0.05) if len(tg) else np.nan,
                    "持有天数": np.average(tg.days, weights=tg.w) if len(tg) else np.nan,
                    "事件超额": g.ev_ex.mean(), "开仓事件超额": active.ev_ex.mean() if len(active) else np.nan,
                    "判断对": m["对"], "一般": m["一般"], "判断错": m["错"], "盈亏平衡准确率": be,
                    "年份为正": f"{(yr > 0).sum()}/{len(yr)}",
                    "分年": " ".join(f"{y[2:]}:{v * 100:+.1f}" for y, v in yr.items())})
    Sm = pd.DataFrame(res)
    Sm.to_csv(Path(out) / "summary2.csv", index=False, encoding="utf-8-sig")
    return Sm


def main(local, fetched, out):
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    W = H.load_panel(local, fetched)
    mret = H.market_ew(W)
    names, members, B = H.load_boards(fetched, W)
    S, good = sentiment(W)
    S.join(good).to_csv(out / "sentiment.csv", encoding="utf-8-sig")
    print("情绪：涨停家数日均", round(S.zt.mean()), "炸板率均值", round(S.zbl.mean(), 3), "涨停溢价均值%", round(S.prem.mean(), 2),
          "最高连板中位数", S.lb.median(), flush=True)
    print("情绪好的天数占比", good.drop(columns=["无"]).mean().round(2).to_dict(), flush=True)
    ev = H.find_events(B, mret, names, members, set(W["close"].columns))
    ev = ev[ev.i <= len(W["close"].index) - 61]
    print("事件", len(ev), flush=True)
    Sm = run(W, B, mret, ev, members, good, out)
    pd.set_option("display.width", 260); pd.set_option("display.max_columns", 30)
    x = Sm[Sm.样本 == "自选优先+补齐"]
    for k in ("事件超额", "开仓事件超额", "盈亏平衡准确率"):
        for en in ENTRIES:
            print(k, en)
            print(x[x.买点 == en].pivot(index="情绪门槛", columns="卖点", values=k).reindex(GATES).mul(100).round(2).to_string())


if __name__ == "__main__":
    main(*sys.argv[1:4])
