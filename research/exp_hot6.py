"""主线买卖位置再想一遍（2026-12-07）。

现行：A10b（回到 10 日线 × 1.01 限价，概念指数在 10 日线下不挂）+ N510A（站上过 5 日线后破 5 日线减半、破 10 日线清）。
实盘问题：主线强的票离 10 日线 10%~30%，10 天里很少回踩到，挂不上；回踩到的往往是转弱的（逆向选择）。

新买点（都带“概念指数在 10 日线下不买”，窗口 10 天）：
  R    回踩确认：先回到 10 日线 × 1.01 以内，之后 3 天内出现收盘站上 5 日线且收盘高于前一天最高（反包），次日开盘买
  V    缩量回踩 5 日线：盘中到 5 日线 × 1.01 以内、收盘守住 10 日线、成交额 ≤ 前 5 日均额 70%，次日开盘买
  K    整理后突破（二波）：最高点出现后至少横 3 天、期间收盘都在 10 日线上，收盘突破此前 5 天最高，次日开盘买
新卖点：
  N510A  现行
  N510T  现行 + 浮盈 15% 先卖一半（冲高锁利润）
  TR12   从买入后最高收盘回撤 12% 清仓（不看均线），加 −10% 止损、概念破 10 日线、40 天
用法：python research/exp_hot6.py 本地数据目录 拉取数据目录 输出目录
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exp_hot as H  # noqa: E402
import exp_hot5 as H5  # noqa: E402

ENTRIES = ["A10b", "R", "V", "K"]
EXITS = ["N510A", "N510T", "TR12"]


class Sim6(H5.Sim5):
    def _next_open(self, j, d):
        i = d + 1
        if i < self.n and np.isfinite(self.O[i, j]) and not self.UO[i, j]:
            return [(i, self.O[i, j], 1.0)]
        return []

    def entry(self, kind, j, t):
        if kind == "A10b":
            return H5.Sim5.entry(self, "A10b", j, t)
        end = min(t + H.WIN, self.n - 2)
        if kind == "R":
            touched = None
            for d in range(t, end):
                m10 = self.ma(j, d, 10)
                if np.isfinite(m10) and np.isfinite(self.L[d, j]) and self.L[d, j] <= m10 * 1.01:
                    touched = d
                if touched is not None and d > touched - 0 and d - touched <= 3 and d > t:
                    m5 = self.ma(j, d, 5)
                    c, ph = self.C[d, j], self.H[d - 1, j]
                    if np.isfinite(m5) and np.isfinite(c) and c >= m5 and c > ph and self.board_ok(self._bcode, d):
                        return self._next_open(j, d)
            return []
        if kind == "V":
            for d in range(t, end):
                m5, m10 = self.ma(j, d, 5), self.ma(j, d, 10)
                a5 = np.nanmean(self.A[d - 5:d, j])
                if not (np.isfinite(m5) and np.isfinite(m10) and a5 > 0):
                    continue
                if self.L[d, j] <= m5 * 1.01 and self.C[d, j] >= m10 and self.A[d, j] <= 0.7 * a5 and self.board_ok(self._bcode, d):
                    return self._next_open(j, d)
            return []
        if kind == "K":
            for d in range(t + 3, end):
                win = self.H[d - 5:d, j]
                if not np.isfinite(win).all():
                    continue
                pk = d - 5 + int(np.argmax(win))
                if d - pk < 3:
                    continue
                ok = all(np.isfinite(self.C[k, j]) and np.isfinite(self.ma(j, k, 10)) and self.C[k, j] >= self.ma(j, k, 10)
                         for k in range(pk, d))
                if ok and self.C[d, j] > win.max() and self.board_ok(self._bcode, d):
                    return self._next_open(j, d)
            return []
        raise ValueError(kind)

    def exit(self, kind, j, b, px, t, bcode):
        if kind == "N510A":
            return H5.Sim5.exit(self, "N510A", j, b, px, t, bcode)
        n, out, left = self.n, [], 1.0
        bc = self.B[bcode].to_numpy() if bcode in self.B else None
        cut, armed, took = False, False, False
        peak = self.C[b, j]
        e = b
        while e < n - 1:
            c = self.C[e, j]
            if np.isfinite(c):
                peak = max(peak, c)
                age = e - b
                m5, m10 = self.ma(j, e, 5), self.ma(j, e, 10)
                q = 0.0
                board_weak = bc is not None and np.isfinite(bc[e - 9:e + 1]).all() and bc[e] < bc[e - 9:e + 1].mean()
                if c <= px * (1 + H.STOP) or age + 1 >= H.HOLD_CAP:
                    q = left
                elif age >= 1 and board_weak:
                    q = left
                elif kind == "TR12":
                    if age >= 1 and c <= peak * 0.88:
                        q = left
                elif age >= 1:
                    if np.isfinite(m10) and c < m10:
                        q = left
                    elif not took and c >= px * 1.15:
                        q, took = (0.5 if left > 0.5 else left), True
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
    S = Sim6(W, B, mret)
    rows, dist = [], []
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
            m10 = S.ma(j, t, 10)
            dist.append({"date": e.date, "symbol": s, "cls": e.cls, "dist10": S.C[t, j] / m10 - 1 if np.isfinite(m10) else np.nan})
        for en in ENTRIES:
            for xt in EXITS:
                trades = [{**tr, "symbol": s} for s, j in picks for tr in S.trade(en, xt, j, t, e.code)]
                rows.append({"layer": "换手≥5%", "entry": en, "exit": xt, "date": e.date, "code": e.code, "name": e["name"],
                             "cls": e.cls, "slots": 3, "filled": sum(tr["w"] for tr in trades),
                             "ev_ex": sum(tr["w"] * tr["ex"] for tr in trades) / 3, "trades": trades})
    R = pd.DataFrame(rows)
    T = pd.DataFrame([{**tr, "layer": r.layer, "entry": r.entry, "exit": r.exit, "date": r.date, "cls": r.cls}
                      for r in R.itertuples() for tr in r.trades])
    T.to_csv(out / "trades6.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(dist).to_csv(out / "dist6.csv", index=False, encoding="utf-8-sig")
    Sm = H.summarize(R, T, out)
    Sm.to_csv(out / "summary6.csv", index=False, encoding="utf-8-sig")
    pd.set_option("display.width", 260); pd.set_option("display.max_columns", 30)
    print(Sm[["买点", "卖点", "成交率", "每笔超额", "每笔胜率", "每笔最差5%", "持有天数", "事件超额", "判断对", "一般", "判断错", "盈亏平衡准确率", "年份为正"]].round(3).to_string())


if __name__ == "__main__":
    main(*sys.argv[1:4])
