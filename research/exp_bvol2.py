"""底部放量：什么时候买、怎么止盈止损（2026-12-18，用户：思考下这种票什么时候适合买入）。

  python research/exp_bvol2.py 数据目录（fetch_bvol_bao.py 的输出） 输出目录

事件：exp_bvol.screen 选出的股票（不限每天 10 只），同一只票 20 个交易日内的信号算同一次，取第一次。
放量区间 = 信号日往前 5 天：区间低点 = 最低价，区间高点 = 最高价，放量均量 = 信号日的 5 日均量。
事件开始后 15 个交易日内找买点（收盘跌破区间低点就放弃）：
  E0 信号当天收盘买（现在的做法）
  E1 缩量回踩后转强：先出现过"量 < 放量均量 × 0.6 且收盘在 5 日线下"，之后某天收阳且收盘站上 5 日线，当天收盘买
  E2 突破区间高点：收盘 > 区间高点，当天收盘买
  E3 放量突破：收盘 > 区间高点且当天量 ≥ 放量均量，当天收盘买
  E5 回踩区间下沿低吸：最低价碰到 区间低点 × 1.02 就按这个价（开盘更低按开盘）买
卖法：
  XA  盘中破 5 日线
  XS  收盘跌破区间低点次日开盘卖 + 盘中 −8% 硬止损；10 天没涨到 +10% 收盘卖；涨到过 +10% 改用盘中 5 日线
  XH  一半按 +10% 止盈（盘中到价卖），一半按 XS
  XH15 同上，止盈 +15%
  H10 拿满 10 天
超额 = 交易收益 − 同期样本内全部股票等权指数收益。样本前后两段：2022–2024 / 2025–2026。
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exp_bvol as X  # noqa: E402

W, GAP = 15, 20
EXITS = {
    "XA 盘中破5日线": dict(trail="A"),
    "XS 区间低点止损+10天+涨10%后5日线": dict(stop="struct", hard=0.08, time=10, act=0.10, trail="A"),
    "H10 拿10天": dict(hold=10),
}
HALF = {"XH 一半+10%止盈 一半XS": 0.10, "XH15 一半+15%止盈 一半XS": 0.15}


def sim_tp(O, H, L, C, lim, i0, e, j0, lv, tp, p):
    """止盈腿：盘中到 e×(1+tp) 卖；没到之前按 p 的止损 / 时间规则。同一天先碰止损还是止盈不知道时按止损算。"""
    n = len(C)
    target = e * (1 + tp)
    pending = False
    for j in range(j0, n):
        down = C[j - 1] * (1 - lim)
        oneword = H[j] <= down * 1.0005
        k = j - i0
        if pending:
            if not oneword:
                return j, max(O[j], down)
            continue
        if not oneword:
            hard = e * (1 - p["hard"])
            if O[j] < hard:
                return j, max(O[j], down)
            if L[j] < hard:
                return j, hard
            if O[j] >= target:
                return j, O[j]
            if H[j] >= target:
                return j, target
        if C[j] < lv:
            pending = True
        elif k >= p["time"]:
            return j, C[j]
    return n - 1, C[n - 1]


def main(data, out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    df, uni = X.load(data)
    picks = X.screen(df, uni)
    picks = picks[picks.date >= "2022-01-01"]
    # 样本等权指数（不含 ST）
    df["ret"] = df.groupby("symbol", sort=False).close.pct_change()
    mk = df[~df.st.astype(bool) & (df.date >= "2021-12-01")].groupby("date").ret.mean().clip(-0.11, 0.11)
    idx = (1 + mk.fillna(0)).cumprod()
    ma20 = idx.rolling(20).mean()
    rows = []
    want = set(picks.symbol)
    for s, g in df[df.symbol.isin(want)].groupby("symbol", sort=False):
        D, O, H, L, C, V = (g[c].to_numpy() for c in ["date", "open", "high", "low", "close", "vol"])
        v5 = g.v5.to_numpy() if "v5" in g else None
        cs = np.concatenate([[0.0], np.cumsum(C)])
        ii = np.arange(len(C))
        M4 = np.where(ii >= 4, (cs[ii] - cs[np.maximum(ii - 4, 0)]) / 4, np.nan)
        M5 = np.where(ii >= 4, (cs[ii + 1] - cs[np.maximum(ii - 4, 0)]) / 5, np.nan)
        lim = X.lim_of(s)
        sig = np.searchsorted(D, picks[picks.symbol == s].date.to_numpy())
        last = -999
        for si in sig:
            if si - last < GAP or si < 5:
                continue
            last = si
            zl, zh, vs = L[si - 4:si + 1].min(), H[si - 4:si + 1].max(), v5[si]
            ent = {"E0 当天收盘": (si, C[si])}
            dried = False
            for d in range(si + 1, min(si + W, len(C) - 1) + 1):
                if "E5 回踩区间下沿低吸" not in ent and L[d] <= zl * 1.02 and C[d - 1] >= zl:
                    ent["E5 回踩区间下沿低吸"] = (d, min(O[d], zl * 1.02))
                if C[d] < zl:
                    break
                if "E2 突破区间高点" not in ent and C[d] > zh:
                    ent["E2 突破区间高点"] = (d, C[d])
                if "E3 放量突破" not in ent and C[d] > zh and V[d] >= vs:
                    ent["E3 放量突破"] = (d, C[d])
                if "E1 缩量回踩后转强" not in ent and dried and C[d] > M5[d] and C[d] > O[d]:
                    ent["E1 缩量回踩后转强"] = (d, C[d])
                if V[d] < 0.6 * vs and C[d] < M5[d]:
                    dried = True
            for en, (i0, e) in ent.items():
                j0 = i0 + 1
                if j0 >= len(C):
                    continue
                regime = bool(idx.get(D[i0], np.nan) > ma20.get(D[i0], np.nan))
                res = {}
                for xn, p in EXITS.items():
                    jx, px, _ = X.simulate(O, H, L, C, M4, M5, lim, i0, e, j0, zl, p)
                    res[xn] = (jx, px)
                pS = EXITS["XS 区间低点止损+10天+涨10%后5日线"]
                for xn, tp in HALF.items():
                    jt, pt = sim_tp(O, H, L, C, lim, i0, e, j0, zl, tp, pS)
                    jx, px = res["XS 区间低点止损+10天+涨10%后5日线"]
                    res[xn] = ((jt, pt), (jx, px))
                for xn, r in res.items():
                    legs = r if isinstance(r[0], tuple) else (r,)
                    ret = np.mean([px * (1 - X.CS) / (e * (1 + X.CB)) - 1 for _, px in legs])
                    jmax = max(j for j, _ in legs)
                    m = np.mean([idx.get(D[j], np.nan) / idx.get(D[i0], np.nan) - 1 for j, _ in legs])
                    rows.append((en, xn, D[si], s, D[i0], i0 - si, D[jmax], jmax - i0, ret, ret - m, (e - zl) / e, regime))
    t = pd.DataFrame(rows, columns=["entry", "exit", "sig_date", "symbol", "buy_date", "wait", "sell_date", "days", "ret", "ex", "risk", "regime"])
    t.to_csv(out / "trades2.csv.gz", index=False)
    t["period"] = np.where(t.sig_date < "2025-01-01", "前段22-24", "后段25-26")

    def st(x):
        return pd.Series({"笔数": len(x), "每笔%": x.ret.mean() * 100, "中位%": x.ret.median() * 100, "胜率%": (x.ret > 0).mean() * 100,
                          "超额%": x.ex.mean() * 100, "持有天": x.days.mean(), "等几天": x.wait.mean(), "到止损距离%": x.risk.mean() * 100})
    a = t.groupby(["entry", "exit"]).apply(st)
    b = t.pivot_table(index=["entry", "exit"], columns="period", values="ex", aggfunc="mean") * 100
    c = t.pivot_table(index=["entry", "exit"], columns="regime", values="ex", aggfunc="mean").rename(columns={True: "大盘在20日线上", False: "大盘在20日线下"}) * 100
    res = a.join(b.add_prefix("超额 ")).join(c.add_prefix("超额 ")).round(2)
    res.to_csv(out / "summary2.csv")
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 30)
    n_ev = t[t.entry == "E0 当天收盘"].groupby("exit").size().iloc[0]
    print("事件数", n_ev, "（同一只 20 天内只算一次）")
    print(res.to_string())


if __name__ == "__main__":
    main(*sys.argv[1:])
