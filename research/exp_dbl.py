"""双涨停模式回测（2026-12-09，用户口述的打法，见 docs/strategy.md 4.28）。

事件：连续两个收盘涨停（第一板前一天不是涨停）。起点 P0 = 第一板前一天收盘，一板中位 = P0 × (1 + 第一板涨幅 / 2)，
C1 / C2 = 第一 / 第二板收盘，连板结束那天（第一天不再收盘涨停）起 20 个交易日内挂单回调买入。
条件（用户口述 → 日线近似）：
  低位   起点在近 120 日收盘区间的下 40%，且起点前 60 日涨幅 ≤ 20%
  换手   起点前 20 日平均换手 ≤ 3%，两个板里至少一个换手 ≥ 8% 且 ≥ 板前均值 4 倍
  涨速   两个板都是：一字 / 开盘就涨停，或者高开 ≥ 2% 且全天没跌破昨收（看不到封板时间，只能这样近似）
牛熊：上证指数收盘在年线（250 日均线）上方 = 牛市（research/data_small/sh_regime.txt，按连板结束前一天判断）。
买点：牛市挂一板中位，熊市挂起点；最低价碰到即成交，价格 = min(开盘, 限价)。
卖点（推荐方案 S7-C2-T10）：
  止损   收盘低于起点 × (1 − 7%) → 次日开盘卖光
  止盈   最高价碰到 C2 先卖一半（价格 = max(开盘, C2)）；剩下一半：再收盘涨停就拿着，涨停断了次日开盘卖，没涨停的收盘破 5 日线次日开盘卖
  时间   买入后 10 个交易日还没碰到 C2，第 10 天收盘卖光；最长拿 40 天
  变体   止损 5/7/10%，前一半目标 C1 / C2 / 板内最高价，时间 5/10/20 天；对照：固定拿 5/10/20 天收盘卖。
成本 0.3% 来回；跌停开盘卖不出顺延。2024 年以后只有概念成分股的日K（不是全市场），换手率为估算。
  python research/exp_dbl.py 本地数据目录 拉取数据目录 输出目录
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exp_hot as H  # noqa: E402

COST = 0.003


def regime(dates):
    txt = (Path(__file__).resolve().parent / "data_small" / "sh_regime.txt").read_text().split("\n")[1].split()
    sw = [("20" + x[:2] + "-" + x[2:4] + "-" + x[4:6], x[6] == "B") for x in txt]
    out, k, cur = [], 0, None
    for d in dates:
        while k < len(sw) and sw[k][0] <= d:
            cur = sw[k][1]; k += 1
        out.append(cur)
    return np.array(out, dtype=object)


def find_events(W, bull):
    O, Hh, L, C = (W[k].to_numpy() for k in ("open", "high", "low", "close"))
    UC, UO, ST, TO = W["up_close"].to_numpy(), W["up_open"].to_numpy(), W["st"].to_numpy(), W["to"].to_numpy()
    dates, syms = W["close"].index, W["close"].columns
    n = len(dates)
    age = np.isfinite(C).cumsum(axis=0)
    ev = []
    for j in range(C.shape[1]):
        uc = UC[:, j]
        idx = np.where(uc[2:] & uc[1:-1] & ~uc[:-2])[0] + 2          # i = 第二板
        for i in idx:
            d1, d0 = i - 1, i - 2
            if age[d0, j] < 125 or ST[i, j] or ST[d0, j] or i + 3 >= n:
                continue
            e = i + 1
            while e < n and uc[e]:
                e += 1
            if e >= n - 2:
                continue
            p0, c1, c2 = C[d0, j], C[d1, j], C[i, j]
            if not (np.isfinite(p0) and p0 > 0):
                continue
            w120 = C[d0 - 119:d0 + 1, j]
            lo, hi = np.nanmin(w120), np.nanmax(w120)
            pos = (p0 - lo) / (hi - lo) if hi > lo else 0.5
            r60 = p0 / C[d0 - 60, j] - 1 if np.isfinite(C[d0 - 60, j]) else np.nan
            to_pre = np.nanmean(TO[d0 - 19:d0 + 1, j])
            to1, to2 = TO[d1, j], TO[i, j]

            def fast(k):
                pc = C[k - 1, j]
                return bool(UO[k, j]) or (O[k, j] / pc - 1 >= 0.02 and L[k, j] >= pc * 0.999)
            to_b = np.nanmax(TO[d1:e, j])
            pe = C[e - 1, j]
            shape = "其他"
            if O[e, j] / pe - 1 >= 0.02 and C[e, j] <= O[e, j] * 0.95 and TO[e, j] >= 1.5 * to_b:
                shape = "高开放量大阴（乌云盖顶）"
            elif O[e, j] <= pe * 1.0 and abs(C[e, j] / O[e, j] - 1) <= 0.02:
                shape = "低开平走"
            ev.append({"symbol": syms[j], "j": j, "d1": d1, "i": i, "e": e, "date": dates[i], "boards": e - d1,
                       "p0": p0, "c1": c1, "c2": c2, "bmax": np.nanmax(Hh[d1:e, j]), "g1": c1 / p0 - 1,
                       "pos120": pos, "r60": r60, "to_pre": to_pre, "to1": to1, "to2": to2, "to_e": TO[e, j],
                       "fast": fast(d1) and fast(i), "shape": shape, "bull": bull[e - 1]})
    E = pd.DataFrame(ev)
    E["low"] = (E.pos120 <= 0.4) & (E.r60 <= 0.20)
    E["spike"] = (E.to_pre <= 3) & (np.maximum(E.to1, E.to2) >= np.maximum(8, 4 * E.to_pre))
    return E


class Sim:
    def __init__(self, W, mret):
        self.O, self.H, self.L, self.C = (W[k].to_numpy() for k in ("open", "high", "low", "close"))
        self.UC, self.UO, self.DO = W["up_close"].to_numpy(), W["up_open"].to_numpy(), W["dn_open"].to_numpy()
        self.n = self.C.shape[0]
        self.mk = (1 + mret).cumprod().to_numpy()

    def buy(self, ev, lim, win=20):
        j = ev.j
        for k in range(ev.e, min(ev.e + win, self.n - 1)):
            if not np.isfinite(self.L[k, j]) or self.UO[k, j]:
                continue
            if self.L[k, j] <= lim:
                return k, min(self.O[k, j], lim)
        return None, None

    def _sell_open(self, j, d):
        k = d + 1
        while k < self.n and (not np.isfinite(self.O[k, j]) or self.DO[k, j]):
            k += 1
        return (k, self.O[k, j]) if k < self.n else (None, None)

    def exit(self, ev, k, px, stop=0.07, tgt="C2", tmax=10, hold=None, cap=40):
        j, C, O, H = ev.j, self.C, self.O, self.H
        if hold:
            d = k + hold - 1
            while d < self.n and not np.isfinite(C[d, j]):
                d += 1
            return [(d, C[d, j], 1.0)] if d < self.n else []
        t = {"C1": ev.c1, "C2": ev.c2, "Hmax": ev.bmax}[tgt]
        out, left, half = [], 1.0, False
        d = k
        while d < min(k + cap, self.n - 1):
            c = C[d, j]
            if not np.isfinite(c):
                d += 1; continue
            if d > k and not half and np.isfinite(H[d, j]) and H[d, j] >= t:
                out.append((d, max(O[d, j], t), 0.5)); left, half = 0.5, True
            sell = False
            if c < ev.p0 * (1 - stop):
                sell = True
            elif half:
                if self.UC[d, j]:
                    pass
                elif d > k and self.UC[d - 1, j]:
                    sell = True
                else:
                    m5 = np.nanmean(C[d - 4:d + 1, j])
                    sell = c < m5 and d > k
            elif d - k + 1 >= tmax:
                out.append((d, c, left)); return out
            if sell:
                kk, p = self._sell_open(j, d)
                if kk is not None:
                    out.append((kk, p, left))
                return out
            d += 1
        dd = min(k + cap, self.n - 1)
        out.append((dd, C[dd, j], left))
        return out

    def trade(self, ev, buy_mode, **kw):
        if buy_mode == "牛市中位/熊市起点":
            lim = ev.p0 * (1 + ev.g1 / 2) if ev.bull else ev.p0
        elif buy_mode == "都挂一板中位":
            lim = ev.p0 * (1 + ev.g1 / 2)
        elif buy_mode == "都挂起点":
            lim = ev.p0
        else:
            raise ValueError(buy_mode)
        k, px = self.buy(ev, lim)
        if k is None:
            return None
        xs = self.exit(ev, k, px, **kw)
        if not xs:
            return None
        ret = sum(w * (p / px - 1) for _, p, w in xs) - COST
        last = max(d for d, _, _ in xs)
        mret = self.mk[last] / self.mk[k - 1] - 1
        return {"k": k, "px": px, "ret": ret, "ex": ret - mret, "days": last - k + 1,
                "hit_half": any(w == 0.5 for _, _, w in xs[:1]) and len(xs) > 1}


def stats(R, name):
    if not len(R):
        return {"方案": name, "笔数": 0}
    y = R.date.str[:4]
    by = R.groupby(y).ret.mean()
    return {"方案": name, "笔数": len(R), "平均收益": R.ret.mean(), "中位": R.ret.median(), "胜率": (R.ret > 0).mean(),
            "平均超额": R.ex.mean(), "最差5%": R.ret.quantile(0.05), "最好5%": R.ret.quantile(0.95), "平均天数": R.days.mean(),
            "年份为正": f"{(by > 0).sum()}/{len(by)}", "2015-20": R[y < "2021"].ret.mean(), "2021-26": R[y >= "2021"].ret.mean()}


def main(local, fetched, out):
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    W = H.load_panel(local, fetched)
    mret = H.market_ew(W)
    dates = list(W["close"].index)
    bull = regime(dates)
    E = find_events(W, bull)
    E.drop(columns=["j"]).to_csv(out / "dbl_events.csv", index=False, encoding="utf-8-sig")
    print(f"两连板事件 {len(E)}；低位 {E.low.sum()}，换手突增 {E.spike.sum()}，涨速 {E.fast.sum()}，三条都满足 {(E.low & E.spike & E.fast).sum()}", flush=True)
    S = Sim(W, mret)
    sets = {"全部两连板": E.index == E.index, "低位": E.low, "换手突增": E.spike, "涨速": E.fast,
            "低位+换手": E.low & E.spike, "低位+换手+涨速（完整模式）": E.low & E.spike & E.fast}
    rows, res = [], []
    main_kw = dict(stop=0.07, tgt="C2", tmax=10)

    def run(mask, buy_mode, kw, tag):
        rs = []
        for ev in E[mask].itertuples():
            r = S.trade(ev, buy_mode, **kw)
            if r:
                rs.append({**r, "symbol": ev.symbol, "date": ev.date, "bull": ev.bull, "shape": ev.shape, "boards": ev.boards})
        R = pd.DataFrame(rs)
        st = stats(R, tag)
        st["成交率"] = len(R) / max(int(mask.sum()), 1)
        return R, st

    # 1) 条件对比（推荐买卖点）
    for nm, m in sets.items():
        R, st = run(m, "牛市中位/熊市起点", main_kw, f"{nm}｜推荐买卖")
        res.append(st)
        if nm.startswith("低位+换手+涨速"):
            Rfull = R
    # 2) 完整模式：买点、卖点变体
    full = sets["低位+换手+涨速（完整模式）"]
    base = sets["低位+换手"]
    for bm in ("都挂一板中位", "都挂起点"):
        res.append(run(full, bm, main_kw, f"完整模式｜{bm}")[1])
    for stop in (0.05, 0.07, 0.10):
        for tgt in ("C1", "C2", "Hmax"):
            for tmax in (5, 10, 20):
                if (stop, tgt, tmax) == (0.07, "C2", 10):
                    continue
                res.append(run(full, "牛市中位/熊市起点", dict(stop=stop, tgt=tgt, tmax=tmax), f"完整模式｜止损{stop:.0%} 目标{tgt} 时间{tmax}天")[1])
    for h in (5, 10, 20):
        res.append(run(full, "牛市中位/熊市起点", dict(hold=h), f"完整模式｜固定拿{h}天")[1])
        res.append(run(sets["全部两连板"], "牛市中位/熊市起点", dict(hold=h), f"全部两连板｜固定拿{h}天")[1])
    Sm = pd.DataFrame(res)
    Sm.to_csv(out / "dbl_summary.csv", index=False, encoding="utf-8-sig")
    pd.set_option("display.width", 320); pd.set_option("display.max_columns", 20); pd.set_option("display.max_rows", 80)
    print(Sm.round(4).to_string(index=False), flush=True)
    # 3) 完整模式分组：牛熊、连板结束那天形态、连板数
    if len(Rfull):
        Rfull.to_csv(out / "dbl_trades_full.csv", index=False, encoding="utf-8-sig")
        g = []
        for col in ("bull", "shape", "boards"):
            for v, gg in Rfull.groupby(col):
                g.append({"分组": f"{col}={v}", **{k: v2 for k, v2 in stats(gg, "").items() if k != "方案"}})
        G = pd.DataFrame(g)
        G.to_csv(out / "dbl_groups.csv", index=False, encoding="utf-8-sig")
        print(G.round(4).to_string(index=False), flush=True)
    # 低位+换手（不要求涨速）的分组，样本更多
    R2, _ = run(base, "牛市中位/熊市起点", main_kw, "")
    g = []
    for col in ("bull", "shape"):
        for v, gg in R2.groupby(col):
            g.append({"分组": f"低位+换手 {col}={v}", **{k: v2 for k, v2 in stats(gg, "").items() if k != "方案"}})
    print(pd.DataFrame(g).round(4).to_string(index=False), flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:4])
