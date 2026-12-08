"""大盘暴跌后次日早盘买（2026-12-08 用户提出：昨天大跌、今天回升，应该今天早盘买）。

两部分：
A. 全市场事件研究：大盘（全市场等权）当天跌 ≥ 2% / 3% / 4% 后，次日开盘买入全部股票（等权），
   持有到第 1 / 3 / 5 / 10 天收盘的平均收益，和所有交易日次日开盘买的基准比。另看热点主线候选股（同 exp_hot6 的事件和选股）。
B. 放进主线策略：在 10 天买入窗口里，
   A10b      现行：回到 10 日线 × 1.01（概念指数在 10 日线下不挂）
   D2 / D3   窗口内第一次出现大盘跌 ≥ 2% / ≥ 3% 的那天，次日开盘买（不看概念指数）
   A10b+D2   两者谁先到用谁
 卖点：N510A（现行）；H3 / H5 买入后第 3 / 5 天收盘卖（专门吃反弹）。
 成本 0.3% 来回。同时给绝对收益和相对全市场等权的超额（抄底赚的主要是大盘反弹，超额看不出来）。

  python research/exp_dip.py 本地数据目录 拉取数据目录 输出目录
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exp_hot as H  # noqa: E402
import exp_hot6 as H6  # noqa: E402

ENTRIES = ["A10b", "D2", "D3", "A10b+D2"]
EXITS = ["N510A", "H3", "H5"]
THRS = [-0.02, -0.03, -0.04]


class SimD(H6.Sim6):
    def __init__(self, W, B, mret):
        super().__init__(W, B, mret)
        self.mr = mret.to_numpy()

    def entry(self, kind, j, t):
        if kind == "A10b":
            return H6.Sim6.entry(self, "A10b", j, t)
        if kind in ("D2", "D3"):
            thr = -0.02 if kind == "D2" else -0.03
            for d in range(t + 1, min(t + H.WIN, self.n - 2)):
                if self.mr[d] <= thr:
                    return self._next_open(j, d)
            return []
        if kind == "A10b+D2":
            a = self.entry("A10b", j, t)
            b = self.entry("D2", j, t)
            if a and b:
                return a if a[0][0] <= b[0][0] else b
            return a or b
        raise ValueError(kind)

    def exit(self, kind, j, b, px, t, bcode):
        if kind in ("H3", "H5"):
            k = b + (2 if kind == "H3" else 4)
            while k < self.n and not np.isfinite(self.C[k, j]):
                k += 1
            return [(k, self.C[k, j], 1.0)] if k < self.n else []
        return H6.Sim6.exit(self, "N510A", j, b, px, t, bcode)

    def trade(self, entry, exit_, j, t, bcode):
        res = super().trade(entry, exit_, j, t, bcode)
        return res


def part_a(W, mret, out):
    O, C = W["open"].to_numpy(), W["close"].to_numpy()
    age = W["close"].notna().cumsum().to_numpy()
    ok = (age > 60) & ~W["st"].to_numpy() & ~W["up_open"].to_numpy()      # 次日开盘不是涨停（买得进）
    n = len(mret)
    mr = mret.to_numpy()
    rows = []
    for d in range(61, n - 11):
        b = d + 1
        okb = ok[b] & np.isfinite(O[b])
        if okb.sum() < 100:
            continue
        r = {"date": str(W["close"].index[d]), "mret": mr[d]}
        for h in (1, 3, 5, 10):
            x = C[b + h - 1] / O[b] - 1
            r[f"r{h}"] = np.nanmean(np.clip(x[okb], -0.6, 1.5))
        rows.append(r)
    D = pd.DataFrame(rows)
    D.to_csv(out / "dip_market_days.csv", index=False, encoding="utf-8-sig")
    res = []
    for name, g in [("所有交易日", D)] + [(f"大盘跌≥{-t:.0%}", D[D.mret <= t]) for t in THRS] + \
            [("大盘涨≥2%", D[D.mret >= 0.02])]:
        for per, gg in (("2015-2023", g[g.date < "2024"]), ("2024-2026", g[g.date >= "2024"]), ("全部", g)):
            if not len(gg):
                continue
            res.append({"情形": name, "时期": per, "天数": len(gg),
                        **{f"次日开盘买·持有{h}天": gg[f"r{h}"].mean() for h in (1, 3, 5, 10)},
                        **{f"{h}天上涨比例": (gg[f"r{h}"] > 0).mean() for h in (1, 5)}})
    S = pd.DataFrame(res)
    S.to_csv(out / "dip_market_summary.csv", index=False, encoding="utf-8-sig")
    print(S.round(4).to_string(), flush=True)
    return D


def main(local, fetched, out):
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    W = H.load_panel(local, fetched)
    mret = H.market_ew(W)
    part_a(W, mret, out)
    names, members, B = H.load_boards(fetched, W)
    ev = H.find_events(B, mret, names, members, set(W["close"].columns))
    ev = ev[ev.i <= len(W["close"].index) - 61]
    S = SimD(W, B, mret)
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
                             "ev_ex": sum(tr["w"] * tr["ex"] for tr in trades) / 3,
                             "ev_ret": sum(tr["w"] * tr["ret"] for tr in trades) / 3, "trades": trades})
    R = pd.DataFrame(rows)
    T = pd.DataFrame([{**tr, "layer": r.layer, "entry": r.entry, "exit": r.exit, "date": r.date, "cls": r.cls}
                      for r in R.itertuples() for tr in r.trades])
    T.to_csv(out / "dip_trades.csv", index=False, encoding="utf-8-sig")
    Sm = H.summarize(R, T, out)
    absr = []
    for (en, xt), g in R.groupby(["entry", "exit"]):
        tg = T[(T.entry == en) & (T.exit == xt)]
        absr.append({"买点": en, "卖点": xt, "每笔绝对收益": np.average(tg.ret, weights=tg.w) if len(tg) else np.nan,
                     "绝对胜率": np.average(tg.ret > 0, weights=tg.w) if len(tg) else np.nan,
                     "事件绝对收益": g.ev_ret.mean(), "笔数": len(tg)})
    Sm = Sm.merge(pd.DataFrame(absr), on=["买点", "卖点"])
    Sm.to_csv(out / "dip_summary.csv", index=False, encoding="utf-8-sig")
    pd.set_option("display.width", 300); pd.set_option("display.max_columns", 30)
    print(Sm[["买点", "卖点", "成交率", "笔数", "每笔绝对收益", "绝对胜率", "每笔超额", "每笔胜率", "持有天数", "事件超额",
              "事件绝对收益", "判断对", "判断错", "盈亏平衡准确率", "年份为正", "分年"]].round(4).to_string())


if __name__ == "__main__":
    main(*sys.argv[1:4])
