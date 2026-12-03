"""用户新卖点规则（2026-12-03）：破 5 日线减半、破 10 日线离场。和现行规则（破 10 减半、破 20 清）对比。

  python research/exp_hot5.py 本地数据目录 拉取数据目录 输出目录

选股同 exp_hot4（换手 ≥ 5%，自选优先 + 补齐）。买点都带"概念指数在 10 日线下方不挂"：
  A10b  回到 10 日线 × 1.01（现行）
  ASb   分强弱：最近 5 天收盘都在 5 日线上 = 强势，挂 5 日线 × 1.01；否则挂 10 日线 × 1.01
卖点（都带 −10% 止损、最长 40 天、概念指数破 10 日线清仓；破线从买入后第二天起判断）：
  UB10  破 10 日线减半，破 20 日线清仓（现行）
  N510  破 5 日线减半，破 10 日线清仓（用户新规则）
  N510A 同上，但买入后要先收盘站回 5 日线，之后破 5 日线才减半
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exp_hot as H  # noqa: E402
import exp_hot4 as H4  # noqa: E402

ENTRIES = ["A10b", "ASb"]
EXITS = ["UB10", "N510", "N510A"]


class Sim5(H4.Sim4):
    def entry(self, kind, j, t):
        if kind == "A10b":
            return H4.Sim4.entry(self, "A10b", j, t)
        for d in range(t, min(t + H.WIN, self.n - 1)):
            if not self.board_ok(self._bcode, d):
                continue
            m = 5 if self.strong(j, d, strict=True) else 10
            ma = self.ma(j, d, m)
            if not np.isfinite(ma):
                continue
            lim, i = ma * 1.01, d + 1
            if np.isfinite(self.L[i, j]) and self.L[i, j] <= lim and self.H[i, j] > self.L[i, j]:
                return [(i, min(self.O[i, j], lim), 1.0)]
        return []

    def exit(self, kind, j, b, px, t, bcode):
        if kind == "UB10":
            return H4.Sim4.exit(self, "UB10", j, b, px, t, bcode)
        n, out, left = self.n, [], 1.0
        bc = self.B[bcode].to_numpy() if bcode in self.B else None
        cut, armed = False, False
        e = b
        while e < n - 1:
            c = self.C[e, j]
            if np.isfinite(c):
                age = e - b
                m5, m10 = self.ma(j, e, 5), self.ma(j, e, 10)
                q = 0.0
                if c <= px * (1 + H.STOP) or age + 1 >= H.HOLD_CAP:
                    q = left
                elif age >= 1:
                    if np.isfinite(m10) and c < m10:
                        q = left
                    elif bc is not None and np.isfinite(bc[e - 9:e + 1]).all() and bc[e] < bc[e - 9:e + 1].mean():
                        q = left
                    elif not cut and np.isfinite(m5):
                        if kind == "N510A" and not armed:
                            armed = c >= m5
                        elif c < m5:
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
    S = Sim5(W, B, mret)
    rows = []
    for _, e in ev.iterrows():
        t = int(e.i)
        S._bcode, S._ec = e.code, {}
        cand = [(s, S.col[s]) for s in members.get(e.code, []) if s in S.col and S.eligible(S.col[s], t)
                and np.nan_to_num(S.turn5(S.col[s], t), nan=0) >= 5]
        key = lambda x: -np.nan_to_num(S.r20(x[1], t), nan=-9)      # noqa: E731
        fill = sorted([x for x in cand if np.nan_to_num(S.corr(x[1], t, e.code), nan=0) >= 0.5], key=key)
        watch = sorted([x for x in cand if x[0] in H.WATCH], key=key)[:3]
        picks = (watch + [x for x in fill if x not in watch])[:3]
        for en in ENTRIES:
            for xt in EXITS:
                trades = [{**tr, "symbol": s} for s, j in picks for tr in S.trade(en, xt, j, t, e.code)]
                rows.append({"layer": "换手≥5%", "entry": en, "exit": xt, "date": e.date, "code": e.code, "name": e["name"],
                             "cls": e.cls, "slots": 3, "filled": sum(tr["w"] for tr in trades),
                             "ev_ex": sum(tr["w"] * tr["ex"] for tr in trades) / 3, "trades": trades})
    R = pd.DataFrame(rows)
    T = pd.DataFrame([{**tr, "layer": r.layer, "entry": r.entry, "exit": r.exit, "date": r.date, "cls": r.cls}
                      for r in R.itertuples() for tr in r.trades])
    Sm = H.summarize(R, T, out)
    Sm.to_csv(out / "summary5.csv", index=False, encoding="utf-8-sig")
    pd.set_option("display.width", 260); pd.set_option("display.max_columns", 30)
    print(Sm[["买点", "卖点", "成交率", "每笔超额", "每笔胜率", "每笔最差5%", "持有天数", "事件超额", "判断对", "一般", "判断错", "盈亏平衡准确率", "年份为正"]].round(3).to_string())


if __name__ == "__main__":
    main(*sys.argv[1:4])
