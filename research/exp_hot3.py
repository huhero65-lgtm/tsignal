"""热点打法：按用户的均线规则回测（2026-12-02）。复用 exp_hot.py 的数据、事件、选股和成交规则。

  python research/exp_hot3.py 本地数据目录 拉取数据目录 输出目录

用户规则：强势股基本不破 5 日线，回到 5 日线附近就吸；弱一点的回到 10 日线附近吸；只要不破 5 日线不减仓，
破 5 日线减仓，破 20 日线清仓。

买点（主线认定后 10 个交易日内，每天收盘后挂次日限价，最低价碰到即成交，价格 = min(开盘, 限价)，一字板不算）：
  AS  分强弱：最近 5 个交易日收盘都在 5 日线上方 = 强势，挂 5 日线 × 1.01；否则挂 10 日线 × 1.01
  AS3 分强弱（宽松）：最近 3 个交易日收盘在 5 日线上方且 5 日线向上 = 强势
  A5 / A10  只挂 5 日线 / 只挂 10 日线（对照）
卖点（收盘判断，次日按均价卖，开盘跌停顺延；都带 −10% 止损、最长 40 天）：
  U    用户规则：买入后收盘跌破 5 日线先卖一半（只减一次），收盘跌破 20 日线清仓
  U5   收盘跌破 5 日线就全部卖
  U20  不减仓，收盘跌破 20 日线才清仓
  UB   用户规则 + 概念指数跌破 10 日线清仓
  TP   方案 A：涨 20% 卖一半，概念指数跌破 10 日线清仓（对照）
"破线"从买入后第二天开始判断（买入当天本来就是回踩日）。
选股：自选股优先、不够从概念成分补（剔除和概念相关 < 0.5 的），每条主线 3 只；"换手≥5%" 组只选近 5 日平均换手率 ≥ 5% 的
（2024 年以后的换手率用 2023 年底和今天的流通股本插值估算），"不限换手" 组作对照。
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exp_hot as H  # noqa: E402

ENTRIES = ["AS", "AS3", "A5", "A10"]
EXITS = ["U", "U5", "U20", "UB", "TP"]


class Sim3(H.Sim):
    def strong(self, j, d, strict=True):
        if strict:
            for k in range(d - 4, d + 1):
                m = self.ma(j, k, 5)
                if not np.isfinite(m) or self.C[k, j] < m:
                    return False
            return True
        for k in range(d - 2, d + 1):
            m = self.ma(j, k, 5)
            if not np.isfinite(m) or self.C[k, j] < m:
                return False
        m0, m1 = self.ma(j, d - 1, 5), self.ma(j, d, 5)
        return np.isfinite(m0) and m1 > m0

    def entry(self, kind, j, t):
        if kind in ("A5", "A10"):
            return super().entry(kind, j, t)
        n = self.n
        for d in range(t, min(t + H.WIN, n - 1)):
            m = 5 if self.strong(j, d, strict=(kind == "AS")) else 10
            ma = self.ma(j, d, m)
            if not np.isfinite(ma):
                continue
            lim, i = ma * 1.01, d + 1
            if np.isfinite(self.L[i, j]) and self.L[i, j] <= lim and self.H[i, j] > self.L[i, j]:
                return [(i, min(self.O[i, j], lim), 1.0)]
        return []

    def exit(self, kind, j, b, px, t, bcode):
        if kind == "TP":
            return super().exit("TP", j, b, px, t, bcode)
        n, out, left = self.n, [], 1.0
        bc = self.B[bcode].to_numpy() if bcode in self.B else None
        cut = False
        e = b
        while e < n - 1:
            c = self.C[e, j]
            if np.isfinite(c):
                age = e - b
                m5, m20 = self.ma(j, e, 5), self.ma(j, e, 20)
                q = 0.0
                if c <= px * (1 + H.STOP) or age + 1 >= H.HOLD_CAP:
                    q = left
                elif age >= 1:
                    if kind in ("U", "UB", "U20") and np.isfinite(m20) and c < m20:
                        q = left
                    elif kind == "U5" and np.isfinite(m5) and c < m5:
                        q = left
                    elif kind == "UB" and bc is not None and np.isfinite(bc[e - 9:e + 1]).all() and bc[e] < bc[e - 9:e + 1].mean():
                        q = left
                    elif kind in ("U", "UB") and not cut and np.isfinite(m5) and c < m5:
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
    print("事件", len(ev), ev.cls.value_counts().to_dict(), flush=True)
    H.ENTRIES, H.EXITS = ENTRIES, EXITS
    S = Sim3(W, B, mret)
    rows = []
    for _, e in ev.iterrows():
        t = int(e.i)
        cand0 = [(s, S.col[s]) for s in members.get(e.code, []) if s in S.col and S.eligible(S.col[s], t)]
        key = lambda x: -np.nan_to_num(S.r20(x[1], t), nan=-9)      # noqa: E731

        def picks_of(cand):
            fill = sorted([x for x in cand if np.nan_to_num(S.corr(x[1], t, e.code), nan=0) >= 0.5], key=key)
            watch = sorted([x for x in cand if x[0] in H.WATCH], key=key)[:3]
            return (watch + [x for x in fill if x not in watch])[:3]
        cand5 = [x for x in cand0 if np.nan_to_num(S.turn5(x[1], t), nan=0) >= 5]
        for layer, picks in (("换手≥5%", picks_of(cand5)), ("不限换手", picks_of(cand0))):
            for en in ENTRIES:
                for xt in EXITS:
                    trades = [{**tr, "symbol": s} for s, j in picks for tr in S.trade(en, xt, j, t, e.code)]
                    rows.append({"layer": layer, "entry": en, "exit": xt, "date": e.date, "code": e.code, "name": e["name"],
                                 "cls": e.cls, "slots": 3, "filled": sum(tr["w"] for tr in trades),
                                 "ev_ex": sum(tr["w"] * tr["ex"] for tr in trades) / 3, "trades": trades})
    R = pd.DataFrame(rows)
    T = pd.DataFrame([{**tr, "layer": r.layer, "entry": r.entry, "exit": r.exit, "date": r.date, "cls": r.cls}
                      for r in R.itertuples() for tr in r.trades])
    T.to_csv(out / "trades3.csv", index=False, encoding="utf-8-sig")
    Sm = H.summarize(R, T, out)
    Sm.to_csv(out / "summary3.csv", index=False, encoding="utf-8-sig")
    pd.set_option("display.width", 260); pd.set_option("display.max_columns", 30)
    for lay in ("换手≥5%", "不限换手"):
        x = Sm[Sm.样本 == lay]
        for k in ("事件超额", "盈亏平衡准确率"):
            print(lay, k)
            print(x.pivot(index="买点", columns="卖点", values=k).reindex(ENTRIES)[EXITS].mul(100).round(2).to_string())


if __name__ == "__main__":
    main(*sys.argv[1:4])
