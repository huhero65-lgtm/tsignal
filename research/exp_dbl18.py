"""双涨停 v5：买入信号去掉换手条件（用户：2 倍放量的规则也去掉），只要回到起涨点 3% 以内 + 收盘站回 5 日线。v4：信号当天收盘买（用户：出现信号当天就买入）vs 次日开盘买。v3：买入当天换手改为“启动前 2 倍以上”（用户 2026-12-09）对比上一版的“缩量到连板最大换手一半以下”。v2 说明：最长持有 20 天（用户：20 天还没到前高就卖）；低位的几种判断（半年 / 1 年 / 3 年区间、年线下方、不限）× 买点（起涨点挂单 / 确认后买）。基于 exp_dbl14：

选股（同 exp_dbl12）：主板非 ST、上市满 125 天；两连板（含更多板）；起涨前不复权价 ≤ 30、市值 ≤ 200 亿、低位；所有连板日换手 < 10%。
买点（连板结束那天起 20 个交易日内观察，信号出现后次日开盘买；开盘涨停不买）：
  A   起涨点挂限价（对照；最低价低于挂单价 0.5% 才算成交）
  B1  回到起涨点附近（当天最低 ≤ 起涨点 × (1+带宽)）且当天收阳（收 > 开 且 收 > 昨收）
  B2  回到起涨点附近后，收盘重新站上 5 日线（前一天在 5 日线下）
  B3  B1 + 缩量（当天换手 ≤ 连板最大换手的一半）
  B4  B2 + 缩量
  带宽 3% / 6%
撤单（还没买时）：收盘跌破起涨点 3% 且放量（换手 ≥ 连板最大换手）→ 放弃这只。
卖出（用户定稿）：
  止损  盘中跌破买入价 5% 就卖（开盘更低按开盘；一字跌停顺延到下一个能卖的交易日开盘）
  止盈  碰到前高（第一板到买入前一天的最高价）先卖一半（价格 = max(开盘, 前高)）；剩下的收盘破 5 日线次日开盘卖（没有时间上限）
  时间  买入后 10 个交易日还没碰到前高，第 10 天收盘卖光
另看止损放在“起涨点 × 0.95”（逻辑止损：主力成本被击穿）。
组合：最多同时 5 只、每只 10%；连亏 8 笔后暂停开新仓 20 个交易日（另给不暂停的结果）。
样本内 2015-2020 / 样本外 2021-2026。成本 0.3% 来回。
  在 research 目录下：python exp_dbl14.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exp_hot as H  # noqa: E402
import exp_dbl as D  # noqa: E402
import exp_dbl3 as D3  # noqa: E402

LOC, FET, OUT = "/home/claude/data", "/home/claude/hot_p", Path("/home/claude/dbl3")


def setup():
    W = H.load_panel(LOC, FET)
    dates, syms = W["close"].index, W["close"].columns
    E = D.find_events(W, D.regime(list(dates)))
    rc, fc = D3.raw_panel(LOC, FET, dates, syms)
    a = pd.concat([pd.read_parquet(f, columns=["date", "code", "total_mv"]) for f in sorted(Path(LOC).glob("daily_20*.parquet"))])
    a["date"] = pd.to_datetime(a.date).dt.strftime("%Y-%m-%d")
    TM = a.pivot(index="date", columns="code", values="total_mv").reindex(index=dates, columns=syms).to_numpy()
    FC, RC, TO = fc.to_numpy(), rc.to_numpy(), W["to"].to_numpy()
    d0, jj = (E.d1 - 1).to_numpy(), E.j.to_numpy()
    E["cap"] = np.where(np.isfinite(TM[d0, jj]), TM[d0, jj], FC[d0, jj]) / 1e8
    E["price"] = RC[d0, jj]
    E["to_all"] = [np.nanmax(TO[r.d1:r.e, r.j]) for r in E.itertuples()]
    E["main"] = E.symbol.str[:2].isin(["60", "00"]) & ~E.symbol.str.endswith(".BJ")
    C = W["close"].to_numpy()
    def pos(r, nd):
        if r.d1 - 1 - nd + 1 < 0:
            return np.nan
        w = C[r.d1 - nd:r.d1, r.j]
        if np.isfinite(w).sum() < nd * 0.9:
            return np.nan
        lo, hi = np.nanmin(w), np.nanmax(w)
        return (r.p0 - lo) / (hi - lo) if hi > lo else np.nan
    E["pos250"] = [pos(r, 250) for r in E.itertuples()]
    E["pos750"] = [pos(r, 750) for r in E.itertuples()]
    E["ma250"] = [np.nanmean(C[r.d1 - 250:r.d1, r.j]) if r.d1 >= 250 else np.nan for r in E.itertuples()]
    E["L120"] = E.low
    E["L250"] = E.pos250 <= 0.3
    E["L750"] = E.pos750 <= 0.3
    E["LMA"] = E.p0 < E.ma250
    sel = E.main & (E.price <= 30) & (E.cap <= 200) & (E.to_all < 10)
    return W, dates, E[sel].sort_values("e").reset_index(drop=True)


class Bt:
    def __init__(self, W, dates):
        self.dates = dates
        self.C, self.O, self.H, self.L = (W[k].to_numpy() for k in ("close", "open", "high", "low"))
        self.TO, self.UO = W["to"].to_numpy(), W["up_open"].to_numpy()
        self.n = self.C.shape[0]

    def ma5(self, j, d):
        return np.nanmean(self.C[d - 4:d + 1, j])

    def owd(self, j, d):                       # 一字跌停
        return np.isfinite(self.H[d, j]) and self.H[d, j] <= self.C[d - 1, j] * 0.901

    def sell_open(self, j, d):
        k = d + 1
        while k < self.n and (not np.isfinite(self.O[k, j]) or self.owd(j, k)):
            k += 1
        return (k, self.O[k, j]) if k < self.n else (d, self.C[d, j])

    def entry(self, ev, mode, band, same_day=False):
        j, p0, C, O, L, TO = ev.j, ev.p0, self.C, self.O, self.L, self.TO
        near = False
        for d in range(ev.e, min(ev.e + 20, self.n - 2)):
            if not np.isfinite(C[d, j]):
                continue
            if mode == "A":
                if self.UO[d, j]:
                    continue
                if L[d, j] <= p0 * 0.995:
                    return d, min(O[d, j], p0)
                continue
            if C[d, j] < p0 * 0.97 and TO[d, j] >= ev.to_all:          # 放量跌破起涨点：放弃
                return None
            if L[d, j] <= p0 * (1 + band):
                near = True
            if not near:
                continue
            shrink = TO[d, j] <= 0.5 * ev.to_all
            yang = C[d, j] > O[d, j] and C[d, j] > C[d - 1, j]
            back5 = C[d, j] >= self.ma5(j, d) and C[d - 1, j] < self.ma5(j, d - 1)
            act = TO[d, j] >= 2 * ev.to_pre                                 # 用户：换手是启动前的 2 倍以上
            ok = {"B1": yang, "B2": back5, "B3": yang and shrink, "B4": back5 and shrink,
                  "B5": back5 and act, "B6": back5 and act and shrink, "B7": yang and act}[mode]
            if ok and same_day:                                             # 用户：信号当天尾盘买（按收盘价近似）
                return d, C[d, j]
            if ok:
                k = d + 1
                if self.UO[k, j] or not np.isfinite(O[k, j]):
                    return None
                return k, O[k, j]
        return None

    def exit(self, ev, k, px, stop_ref="买入价", stop=0.05, cap=20):
        j, C, O, Hh, L = ev.j, self.C, self.O, self.H, self.L
        hi = np.nanmax(Hh[ev.d1:k, j])
        sl = (px if stop_ref == "买入价" else ev.p0) * (1 - stop)
        out, left, half, pend = [], 1.0, False, False
        for d in range(k + 1, self.n - 1):
            if not np.isfinite(C[d, j]):
                continue
            pc = C[d - 1, j]
            if pend:
                if self.owd(j, d):
                    continue
                out.append((max(O[d, j], pc * 0.9), left, d, "止损")); return out
            if not half and L[d, j] <= sl:
                if self.owd(j, d):
                    pend = True; continue
                out.append((max(min(O[d, j], sl), pc * 0.9), left, d, "止损")); return out
            if not half and Hh[d, j] >= hi:
                out.append((max(O[d, j], hi), 0.5, d, "破前高卖半")); left, half = 0.5, True
            if half:
                if C[d, j] < self.ma5(j, d):
                    kk, p = self.sell_open(j, d)
                    out.append((p, left, kk, "破5日线")); return out
                continue
            if d - k + 1 >= cap:
                out.append((C[d, j], left, d, f"{cap}天未到前高")); return out
        out.append((C[self.n - 1, j], left, self.n - 1, "数据结束")); return out


def run(bt, E, mode, band=0.03, same_day=False, **kw):
    rows, busy = [], {}
    for ev in E.itertuples():
        if busy.get(ev.symbol, -1) >= ev.e:
            continue
        en = bt.entry(ev, mode, band, same_day)
        if en is None:
            busy[ev.symbol] = ev.e + 20; continue
        k, px = en
        if k + 25 >= bt.n:
            continue
        xs = bt.exit(ev, k, px, **kw)
        last = max(x[2] for x in xs); busy[ev.symbol] = last
        ret = sum(w * (p / px - 1) for p, w, _, _ in xs) - D.COST
        rows.append({"symbol": ev.symbol, "date": ev.date, "buy_i": k, "sell_i": last, "sell_date": bt.dates[last], "ret": ret,
                     "days": last - k + 1, "why": "/".join(x[3] for x in xs), "half": any(x[3] == "破前高卖半" for x in xs),
                     "bull": ev.bull, "px_vs_p0": px / ev.p0 - 1})
    return pd.DataFrame(rows)


def port(R, dates, pause=True):
    held, taken, streak, pause_until = [], [], 0, -1
    closed = []                                   # (sell_i, ret)
    for t in R.sort_values(["buy_i", "date"]).itertuples():
        # 已平仓的交易按卖出日顺序更新连亏
        for s_i, r in sorted([c for c in closed if c[0] < t.buy_i]):
            streak = streak + 1 if r <= 0 else 0
            if pause and streak >= 8:
                pause_until, streak = s_i + 20, 0
        closed = [c for c in closed if c[0] >= t.buy_i]
        held = [h for h in held if h >= t.buy_i]
        if len(held) >= 5 or t.buy_i <= pause_until:
            continue
        held.append(t.sell_i); taken.append(t); closed.append((t.sell_i, t.ret))
    P = pd.DataFrame([t._asdict() for t in taken])
    pnl = P.groupby("sell_date").ret.sum() * 0.10
    eq = (1 + pnl.reindex(dates).fillna(0)).cumprod()
    yrs = (pd.Timestamp(dates[-1]) - pd.Timestamp(dates[0])).days / 365.25
    s = mx = 0
    for r in P.sort_values("sell_i").ret:
        s = s + 1 if r <= 0 else 0; mx = max(mx, s)
    ye = eq.groupby(pd.Index(dates).str[:4]).last()
    yr = ye.pct_change(); yr.iloc[0] = ye.iloc[0] - 1
    return {"组合笔数": len(P), "年化": eq.iloc[-1] ** (1 / yrs) - 1, "最大回撤": (eq / eq.cummax() - 1).min(), "最长连亏": mx,
            "组合年份为正": f"{(yr > 0).sum()}/{len(yr)}"}, yr


def stats(R, name):
    st = D.stats(R.assign(ex=R.ret), name)
    st["破前高比例"] = R.half.mean(); st["止损比例"] = R.why.str.startswith("止损").mean(); st["最差单笔"] = R.ret.min()
    st["买入价比起涨点"] = R.px_vs_p0.mean()
    return st


def main():
    W, dates, E = setup()
    bt = Bt(W, dates)
    print("选中事件", len(E), flush=True)
    res, yrs = [], {}
    lows = [("近1年区间下30%", "L250"), ("近半年区间下40%", "L120")]
    for lname, col in lows:
        EE = E[E[col] == True]   # noqa: E712
        for nm, m in (("站回5日线（不看换手）", "B2"),
                      ("站回5日线+换手≤连板最大一半", "B4")):
            for sd, sdn in ((True, "信号当天收盘买"), (False, "次日开盘买")):
                R = run(bt, EE, m, 0.03, same_day=sd, cap=20)
                if not len(R):
                    continue
                st = stats(R, f"{lname}｜{nm}｜{sdn}")
                st["样本内每笔"] = R[R.date < "2021"].ret.mean(); st["样本外每笔"] = R[R.date >= "2021"].ret.mean()
                st["样本外胜率"] = (R[R.date >= "2021"].ret > 0).mean()
                p, yr = port(R, dates)
                st.update(p); yrs[st["方案"]] = yr
                res.append(st)
                if sd and m == "B2" and col == "L250":
                    R.to_csv(OUT / f"dbl18_trades_{m}.csv", index=False, encoding="utf-8-sig")
    Sm = pd.DataFrame(res)
    Sm.to_csv(OUT / "dbl18_summary.csv", index=False, encoding="utf-8-sig")
    pd.set_option("display.width", 340); pd.set_option("display.max_columns", 30)
    print(Sm[["方案", "笔数", "平均收益", "胜率", "破前高比例", "止损比例", "平均天数", "买入价比起涨点", "最差单笔", "年份为正",
              "样本内每笔", "样本外每笔", "样本外胜率", "年化", "最大回撤", "最长连亏", "组合年份为正"]].round(4).to_string(index=False), flush=True)
    pd.DataFrame(yrs).round(3).to_csv(OUT / "dbl18_yearly.csv", encoding="utf-8-sig")


if __name__ == "__main__":
    main()
