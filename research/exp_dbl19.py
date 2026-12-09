"""双涨停 v6：怎么提高胜率（用户 2026-12-09：胜率有点低）。
基准 = 用户定稿：选股同 v5（主板、价 ≤ 30、市值 ≤ 200 亿、近 1 年区间下 30%、连板日换手都 < 10%）；
买入 = 连板结束 20 天内回到起涨点 3% 以内且收盘站回 5 日线，当天收盘买；盘中跌破买入价 5% 止损；
破前高卖一半、剩下破 5 日线卖；20 天没到前高收盘卖。
一、止损 / 止盈改法：止损 8% / 10%；止损放在起涨点 × 0.95 / 0.92；涨 5% / 8% 先卖一半（剩下仍按原规则）。
二、买入过滤（止损仍 5%）：
  F1 当天收盘不低于起涨点          F2 带宽收窄到 1.5%           F3 收盘同时站上 10 日线
  F4 只在上证年线上方（牛市）做    F5 只在熊市做                F6 当天收阳线（收 > 开）
  F7 回调期间缩量（连板结束到买入前一天平均换手 ≤ 连板最大换手一半）
  F8 连板 ≥ 3 个                   F9 连板结束至少 3 天后才买    F10 大盘（全市场等权）近 20 日涨幅 > 0
  F11 当天大盘（全市场等权）不跌
三、把有效的过滤组合起来。样本内 2015-2020 / 样本外 2021-2026。
  在 research 目录下：python exp_dbl19.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exp_hot as H  # noqa: E402
import exp_dbl as D  # noqa: E402
import exp_dbl18 as B  # noqa: E402


class Bt2(B.Bt):
    def __init__(self, W, dates, mret):
        super().__init__(W, dates)
        self.mk = (1 + mret).cumprod().to_numpy()
        self.mr = mret.to_numpy()
        self.bull = D.regime(list(dates))

    def ma(self, j, d, n):
        return np.nanmean(self.C[d - n + 1:d + 1, j])

    def entry(self, ev, mode, band, same_day=True, f=()):
        j, p0, C, O, L, TO = ev.j, ev.p0, self.C, self.O, self.L, self.TO
        bw = 0.015 if "F2" in f else band
        near = False
        for d in range(ev.e, min(ev.e + 20, self.n - 2)):
            if not np.isfinite(C[d, j]):
                continue
            if C[d, j] < p0 * 0.97 and TO[d, j] >= ev.to_all:
                return None
            if L[d, j] <= p0 * (1 + bw):
                near = True
            if not near:
                continue
            back5 = C[d, j] >= self.ma5(j, d) and C[d - 1, j] < self.ma5(j, d - 1)
            if not back5:
                continue
            ok = True
            if "F1" in f: ok &= C[d, j] >= p0
            if "F3" in f: ok &= C[d, j] >= self.ma(j, d, 10)
            if "F4" in f: ok &= bool(self.bull[d])
            if "F5" in f: ok &= not bool(self.bull[d])
            if "F6" in f: ok &= C[d, j] > O[d, j]
            if "F7" in f: ok &= (np.nanmean(TO[ev.e:d, j]) if d > ev.e else TO[d, j]) <= 0.5 * ev.to_all
            if "F8" in f: ok &= ev.boards >= 3
            if "F9" in f: ok &= d - ev.e >= 3
            if "F10" in f: ok &= self.mk[d] / self.mk[d - 20] - 1 > 0
            if "F11" in f: ok &= self.mr[d] >= 0
            if ok:
                return d, C[d, j]
        return None

    def exit(self, ev, k, px, stop_ref="买入价", stop=0.05, cap=20, tp1=None):
        j, C, O, Hh, L = ev.j, self.C, self.O, self.H, self.L
        hi = np.nanmax(Hh[ev.d1:k, j])
        sl = (px if stop_ref == "买入价" else ev.p0) * (1 - stop)
        out, left, half, pend, t1 = [], 1.0, False, False, False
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
            if tp1 and not t1 and not half and Hh[d, j] >= px * (1 + tp1):
                out.append((max(O[d, j], px * (1 + tp1)), 0.5, d, "先卖一半")); left, t1 = 0.5, True
                sl = max(sl, px)                                   # 卖掉一半后剩下的保本
            if not half and Hh[d, j] >= hi:
                q = left if t1 else 0.5
                out.append((max(O[d, j], hi), q if t1 else 0.5, d, "破前高卖半"))
                left = 0.0 if t1 else 0.5; half = True
                if left <= 1e-9:
                    return out
            if half:
                if C[d, j] < self.ma5(j, d):
                    kk, p = self.sell_open(j, d)
                    out.append((p, left, kk, "破5日线")); return out
                continue
            if d - k + 1 >= cap:
                out.append((C[d, j], left, d, f"{cap}天未到前高")); return out
        out.append((C[self.n - 1, j], left, self.n - 1, "数据结束")); return out


def run(bt, E, f=(), **kw):
    rows, busy = [], {}
    for ev in E.itertuples():
        if busy.get(ev.symbol, -1) >= ev.e:
            continue
        en = bt.entry(ev, "B2", 0.03, True, f)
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


def main():
    W, dates, E = B.setup()
    mret = H.market_ew(W)
    E = E[E.L250 == True].reset_index(drop=True)   # noqa: E712
    bt = Bt2(W, dates, mret)
    res = []

    def add(name, R):
        st = B.stats(R, name)
        st["样本内每笔"] = R[R.date < "2021"].ret.mean(); st["样本外每笔"] = R[R.date >= "2021"].ret.mean()
        st["样本内胜率"] = (R[R.date < "2021"].ret > 0).mean(); st["样本外胜率"] = (R[R.date >= "2021"].ret > 0).mean()
        st["盈亏比"] = R[R.ret > 0].ret.mean() / -R[R.ret <= 0].ret.mean()
        p, _ = B.port(R, dates); st.update(p)
        res.append(st)

    if "--combo" in sys.argv:
        add("基准（用户定稿）", run(bt, E))
        add("止损8%", run(bt, E, stop=0.08))
        for nm, f, kw in (("止损8% + 带宽1.5%", ("F2",), dict(stop=0.08)),
                          ("止损8% + 带宽1.5% + 当天大盘不跌", ("F2", "F11"), dict(stop=0.08)),
                          ("止损8% + 带宽1.5% + 当天大盘不跌 + 回调缩量", ("F2", "F11", "F7"), dict(stop=0.08)),
                          ("止损8% + 涨8%先卖一半", (), dict(stop=0.08, tp1=0.08)),
                          ("止损8% + 带宽1.5% + 涨8%先卖一半", ("F2",), dict(stop=0.08, tp1=0.08)),
                          ("止损8% + 带宽1.5% + 当天大盘不跌 + 涨8%先卖一半", ("F2", "F11"), dict(stop=0.08, tp1=0.08)),
                          ("止损8% + 带宽1.5% + 涨5%先卖一半", ("F2",), dict(stop=0.08, tp1=0.05)),
                          ("止损5% + 带宽1.5% + 当天大盘不跌", ("F2", "F11"), dict(stop=0.05))):
            add(nm, run(bt, E, f=f, **kw))
        out_name = "dbl19_combo.csv"
    else:
        add("基准（用户定稿）", run(bt, E))
        for nm, kw in (("止损8%", dict(stop=0.08)), ("止损10%", dict(stop=0.10)), ("止损放在起涨点×0.95", dict(stop_ref="起点", stop=0.05)),
                       ("止损放在起涨点×0.92", dict(stop_ref="起点", stop=0.08)), ("涨5%先卖一半（剩下保本）", dict(tp1=0.05)),
                       ("涨8%先卖一半（剩下保本）", dict(tp1=0.08))):
            add(nm, run(bt, E, **kw))
        names = {"F1": "收盘不低于起涨点", "F2": "带宽1.5%", "F3": "同时站上10日线", "F4": "只做牛市", "F5": "只做熊市", "F6": "当天收阳",
                 "F7": "回调期间缩量", "F8": "连板≥3个", "F9": "连板结束≥3天后", "F10": "大盘20日涨幅>0", "F11": "当天大盘不跌"}
        for k_, v in names.items():
            add(f"过滤 {k_} {v}", run(bt, E, f=(k_,)))
        out_name = "dbl19_summary.csv"
    Sm = pd.DataFrame(res)
    Sm.to_csv(B.OUT / out_name, index=False, encoding="utf-8-sig")
    pd.set_option("display.width", 340); pd.set_option("display.max_columns", 30)
    print(Sm[["方案", "笔数", "胜率", "平均收益", "盈亏比", "止损比例", "破前高比例", "样本内胜率", "样本外胜率", "样本内每笔", "样本外每笔",
              "年份为正", "年化", "最大回撤", "最长连亏"]].round(4).to_string(index=False), flush=True)


if __name__ == "__main__":
    main()
