"""方案自查补测（2026-12-02）：10 日线买入时"破 5 日线减半"会不会买完第二天就触发，以及板块在 10 日线下方时还要不要挂单。

  python research/exp_hot4.py 本地数据目录 拉取数据目录 输出目录

选股同 exp_hot3 的"换手≥5%"组。买点：
  A10   回到 10 日线 × 1.01 挂单（定稿方案）
  A10b  同上，但概念指数收盘在 10 日线下方的那天不挂单
卖点（都带 −10% 止损、最长 40 天，概念指数破 10 日线或个股破 20 日线清仓）：
  UB    破 5 日线减半（买入后第二天起，定稿方案）
  UBA   买入后先要收盘站回 5 日线，之后再破 5 日线才减半
  UB10  破 10 日线减半
  TP    方案 A：涨 20% 卖一半（对照）
另外统计：A10 买入时收盘价在 5 日线下方的比例，和 UB 下买入后第二天就减半的比例。
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exp_hot as H  # noqa: E402
import exp_hot3 as H3  # noqa: E402

ENTRIES = ["A10", "A10b"]
EXITS = ["UB", "UBA", "UB10", "TP"]


class Sim4(H3.Sim3):
    def board_ok(self, bcode, d):
        if bcode not in self.B:
            return True
        b = self.B[bcode].to_numpy()[d - 9:d + 1]
        return not (np.isfinite(b).all() and b[-1] < b.mean())

    def entry(self, kind, j, t):
        if kind == "A10":
            return H.Sim.entry(self, "A10", j, t)
        for d in range(t, min(t + H.WIN, self.n - 1)):
            if not self.board_ok(self._bcode, d):
                continue
            ma = self.ma(j, d, 10)
            if not np.isfinite(ma):
                continue
            lim, i = ma * 1.01, d + 1
            if np.isfinite(self.L[i, j]) and self.L[i, j] <= lim and self.H[i, j] > self.L[i, j]:
                return [(i, min(self.O[i, j], lim), 1.0)]
        return []

    def exit(self, kind, j, b, px, t, bcode):
        if kind in ("UB", "TP"):
            return H3.Sim3.exit(self, kind, j, b, px, t, bcode)
        n, out, left = self.n, [], 1.0
        bc = self.B[bcode].to_numpy() if bcode in self.B else None
        cut, armed = False, False
        e = b
        while e < n - 1:
            c = self.C[e, j]
            if np.isfinite(c):
                age = e - b
                m5, m10, m20 = self.ma(j, e, 5), self.ma(j, e, 10), self.ma(j, e, 20)
                q = 0.0
                if c <= px * (1 + H.STOP) or age + 1 >= H.HOLD_CAP:
                    q = left
                elif age >= 1:
                    if np.isfinite(m20) and c < m20:
                        q = left
                    elif bc is not None and np.isfinite(bc[e - 9:e + 1]).all() and bc[e] < bc[e - 9:e + 1].mean():
                        q = left
                    elif not cut:
                        line = m10 if kind == "UB10" else m5
                        if kind == "UBA" and not armed:
                            armed = np.isfinite(m5) and c >= m5
                        elif np.isfinite(line) and c < line:
                            q, cut = 0.5, True
                if q > 0:
                    k = e + 1
                    while k < n and (not np.isfinite(self.TP[k, j]) or self.DO[k, j]):
                        k += 1
                    if k >= n:
                        return out
                    out.append((k, self.TP[k, j], q))
                    left -= q
                    if left <= 1e-9:
                        return out
                    e = k
                    continue
            e += 1
        return out


def main(local, fetched, out):
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    W = H.load_panel(local, fetched)
    mret = H.market_ew(W)
    names, members, B = H.load_boards(fetched, W)
    ev = H.find_events(B, mret, names, members, set(W["close"].columns))
    ev = ev[ev.i <= len(W["close"].index) - 61]
    S = Sim4(W, B, mret)
    rows, below5, cut1 = [], [], []
    for _, e in ev.iterrows():
        t = int(e.i)
        S._bcode, S._ec = e.code, {}
        cand = [(s, S.col[s]) for s in members.get(e.code, []) if s in S.col and S.eligible(S.col[s], t)
                and np.nan_to_num(S.turn5(S.col[s], t), nan=0) >= 5]
        key = lambda x: -np.nan_to_num(S.r20(x[1], t), nan=-9)      # noqa: E731
        fill = sorted([x for x in cand if np.nan_to_num(S.corr(x[1], t, e.code), nan=0) >= 0.5], key=key)
        watch = sorted([x for x in cand if x[0] in H.WATCH], key=key)[:3]
        picks = (watch + [x for x in fill if x not in watch])[:3]
        for s, j in picks:
            for bday, px, _ in S.entry("A10", j, t):
                m5 = S.ma(j, bday, 5)
                below5.append(S.C[bday, j] < m5)
                sells = H3.Sim3.exit(S, "UB", j, bday, px, t, e.code)
                cut1.append(bool(sells) and sells[0][2] == 0.5 and sells[0][0] == bday + 2)
        for en in ENTRIES:
            for xt in EXITS:
                trades = [{**tr, "symbol": s} for s, j in picks for tr in S.trade(en, xt, j, t, e.code)]
                rows.append({"layer": "换手≥5%", "entry": en, "exit": xt, "date": e.date, "code": e.code, "name": e["name"],
                             "cls": e.cls, "slots": 3, "filled": sum(tr["w"] for tr in trades),
                             "ev_ex": sum(tr["w"] * tr["ex"] for tr in trades) / 3, "trades": trades})
    print("A10 买入当天收盘在 5 日线下方的比例", round(np.mean(below5), 3), "；定稿规则下买入后第二天就减半的比例", round(np.mean(cut1), 3), flush=True)
    R = pd.DataFrame(rows)
    T = pd.DataFrame([{**tr, "layer": r.layer, "entry": r.entry, "exit": r.exit, "date": r.date, "cls": r.cls}
                      for r in R.itertuples() for tr in r.trades])
    Sm = H.summarize(R, T, out)
    Sm.to_csv(out / "summary4.csv", index=False, encoding="utf-8-sig")
    pd.set_option("display.width", 260); pd.set_option("display.max_columns", 30)
    print(Sm[["买点", "卖点", "成交率", "每笔超额", "每笔胜率", "持有天数", "事件超额", "判断对", "一般", "判断错", "盈亏平衡准确率", "年份为正"]].round(3).to_string())


if __name__ == "__main__":
    main(*sys.argv[1:4])
