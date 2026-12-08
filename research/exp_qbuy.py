"""量化主线买点再测（2026-12-08，用户：持仓一直是空的）。卖点固定 N510A（现行），概念指数在 10 日线下不挂（同现行）。
  A10b         现行：10 日线 × 1.01 限价
  A10x3/x5/x8  10 日线 × 1.03 / 1.05 / 1.08 限价（放宽，更容易成交）
  H0+A10b      主线开始次日开盘先买半仓，另一半挂 10 日线 × 1.01
  A10b+F5      挂 10 日线 × 1.01，窗口第 5 天还没成交就次日开盘买入（保证有仓位）
  python research/exp_qbuy.py 本地数据目录 拉取数据目录 输出目录
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exp_hot as H  # noqa: E402
import exp_hot6 as H6  # noqa: E402

ENTRIES = ["A10b", "A10x3", "A10x5", "A10x8", "H0+A10b", "A10b+F5"]


class SimB(H6.Sim6):
    def _lim(self, j, t, mult):
        for d in range(t, min(t + H.WIN, self.n - 1)):
            if not self.board_ok(self._bcode, d):
                continue
            ma = self.ma(j, d, 10)
            if not np.isfinite(ma):
                continue
            lim, i = ma * mult, d + 1
            if np.isfinite(self.L[i, j]) and self.L[i, j] <= lim and self.H[i, j] > self.L[i, j]:
                return [(i, min(self.O[i, j], lim), 1.0)]
        return []

    def entry(self, kind, j, t):
        if kind == "A10b":
            return self._lim(j, t, 1.01)
        if kind.startswith("A10x"):
            return self._lim(j, t, 1 + int(kind[4:]) / 100)
        if kind == "H0+A10b":
            a = [(i, p, 0.5) for i, p, _ in self._next_open(j, t)]
            b = [(i, p, 0.5) for i, p, _ in self._lim(j, t, 1.01)]
            return a + b
        if kind == "A10b+F5":
            a = self._lim(j, t, 1.01)
            if a and a[0][0] <= t + 5:
                return a
            return self._next_open(j, t + 5)
        raise ValueError(kind)


def main(local, fetched, out):
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    W = H.load_panel(local, fetched)
    mret = H.market_ew(W)
    names, members, B = H.load_boards(fetched, W)
    ev = H.find_events(B, mret, names, members, set(W["close"].columns))
    ev = ev[ev.i <= len(W["close"].index) - 61]
    S = SimB(W, B, mret)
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
            trades = [{**tr, "symbol": s} for s, j in picks for tr in S.trade(en, "N510A", j, t, e.code)]
            rows.append({"layer": "换手≥5%", "entry": en, "exit": "N510A", "date": e.date, "code": e.code, "name": e["name"],
                         "cls": e.cls, "slots": 3, "filled": sum(tr["w"] for tr in trades),
                         "ev_ex": sum(tr["w"] * tr["ex"] for tr in trades) / 3, "trades": trades})
    R = pd.DataFrame(rows)
    T = pd.DataFrame([{**tr, "layer": r.layer, "entry": r.entry, "exit": r.exit, "date": r.date, "cls": r.cls}
                      for r in R.itertuples() for tr in r.trades])
    Sm = H.summarize(R, T, out)
    Sm.to_csv(out / "qbuy_summary.csv", index=False, encoding="utf-8-sig")
    pd.set_option("display.width", 300); pd.set_option("display.max_columns", 30)
    print(Sm[["买点", "成交率", "每笔超额", "每笔胜率", "持有天数", "事件超额", "判断对", "一般", "判断错", "盈亏平衡准确率", "年份为正", "分年"]].round(4).to_string())


if __name__ == "__main__":
    main(*sys.argv[1:4])
