"""量化主线卖点补充（2026-12-08，依据 12-02~12-08 自选股复盘）：在现行 N510A 上加两条“先卖一半”：
  X15 / X20  收盘高于 10 日线 15% / 20% 以上（涨太远）→ 次日卖一半（只一次）
  GD         高开低走：开盘高于昨收 1% 以上、收阴、收在当天振幅最低 15% 以内 → 次日卖一半（只一次）
买点固定 A10b（现行）。其余同 exp_hot6。
  python research/exp_qexit.py 本地数据目录 拉取数据目录 输出目录
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exp_hot as H  # noqa: E402
import exp_hot6 as H6  # noqa: E402

EXITS = ["N510A", "N510A+X15", "N510A+X20", "N510A+GD", "N510A+X15+GD"]


class SimQ(H6.Sim6):
    def exit(self, kind, j, b, px, t, bcode):
        if kind == "N510A":
            return H6.Sim6.exit(self, "N510A", j, b, px, t, bcode)
        xthr = 0.15 if "X15" in kind else 0.20 if "X20" in kind else None
        gd = "GD" in kind
        n, out, left = self.n, [], 1.0
        bc = self.B[bcode].to_numpy() if bcode in self.B else None
        cut, armed, took = False, False, False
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
                    o, h, lo, pc = self.O[e, j], self.H[e, j], self.L[e, j], self.C[e - 1, j]
                    ext = xthr is not None and np.isfinite(m10) and c >= m10 * (1 + xthr)
                    gdo = gd and np.isfinite(o) and np.isfinite(pc) and h > lo and o >= pc * 1.01 and c < o and (c - lo) <= 0.15 * (h - lo)
                    if np.isfinite(m10) and c < m10:
                        q = left
                    elif bc is not None and np.isfinite(bc[e - 9:e + 1]).all() and bc[e] < bc[e - 9:e + 1].mean():
                        q = left
                    elif not took and (ext or gdo):
                        q, took = min(0.5, left), True
                    elif not cut and np.isfinite(m5):
                        if not armed:
                            armed = c >= m5
                        elif c < m5:
                            q, cut = min(0.5, left), True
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
    S = SimQ(W, B, mret)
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
        for xt in EXITS:
            trades = [{**tr, "symbol": s} for s, j in picks for tr in S.trade("A10b", xt, j, t, e.code)]
            rows.append({"layer": "换手≥5%", "entry": "A10b", "exit": xt, "date": e.date, "code": e.code, "name": e["name"],
                         "cls": e.cls, "slots": 3, "filled": sum(tr["w"] for tr in trades),
                         "ev_ex": sum(tr["w"] * tr["ex"] for tr in trades) / 3, "trades": trades})
    R = pd.DataFrame(rows)
    T = pd.DataFrame([{**tr, "layer": r.layer, "entry": r.entry, "exit": r.exit, "date": r.date, "cls": r.cls}
                      for r in R.itertuples() for tr in r.trades])
    Sm = H.summarize(R, T, out)
    Sm.to_csv(out / "qexit_summary.csv", index=False, encoding="utf-8-sig")
    pd.set_option("display.width", 300); pd.set_option("display.max_columns", 30)
    print(Sm[["卖点", "成交率", "每笔超额", "每笔胜率", "每笔最差5%", "持有天数", "事件超额", "判断对", "一般", "判断错", "盈亏平衡准确率", "年份为正", "分年"]].round(4).to_string())


if __name__ == "__main__":
    main(*sys.argv[1:4])
