"""底部放量：买入后怎么卖（2026-12-18，用户：破 5 日线就清是不是太紧，止损位怎么设）。

  python research/exp_bvol.py 数据目录（fetch_bvol.py 的输出） 输出目录

选股（每个交易日收盘重算东方财富条件选股，和定时任务同一套条件）：
  非 ST（baostock 当天状态）、上市满 365 天、收阳（收 > 开）、近 5 日没涨停；5 日均量 > 60 日均量 × 1.6 且 > 20 日均量 × 1.3；
  近 5 日涨跌 −3% ~ 10%、近 60 日涨跌 < 15%；收盘离 120 日最高价跌 15% 以上、离 60 日最低价涨不到 25%；
  流通市值 < 150 亿（成交额 ÷ 换手率）；价格 ≥ 1。真阳线（涨）优先，按量能倍数（5 日均量 ÷ 60 日均量）取前 10。
买：a = 选股当天收盘价（近似 14:30 买）；b = 次日开盘（开盘涨停买不到）。T+1，买入当天不卖。
卖法（同一批买点，只换卖法）：
  A   盘中跌破 5 日线（破位价 = 前 4 天收盘均价）按破位价卖，开盘就在下面按开盘价 —— 现在的规则
  B   收盘跌破 5 日线，次日开盘卖
  H5/H10/H20  拿满 5 / 10 / 20 个交易日收盘卖（看选股本身有没有优势）
  C   收盘跌破"放量区间低点"（选股当天往前 5 天最低价）次日开盘卖 + 盘中 −8% 硬止损；
      N 天没涨到 +act 就收盘卖（时间止损）；涨到过 +act 以后改用 A（C-A）或 B（C-B）跟踪
  D   盘中固定止损 −x% + 时间止损 + 涨到过 +act 后用 A 跟踪
  所有卖法最多拿 60 个交易日；一字跌停卖不出顺延；费用：买 0.026%，卖 0.156%（含印花税 0.05%、滑点 0.08%）。
统计：逐笔（全部信号，不受资金限制）+ 组合（每只 5% 净值、每天最多买 10 只、不重复持有、现金不够就不买）。
局限：前复权价格（涨跌停价按真实涨跌幅判断）；用收盘数据选股（实盘 14:24 用盘中数据，当天量没走完）；
  每天 10 只全买（实盘由人挑）；含已退市股票（baostock）。
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

CB, CS = 0.00026, 0.00156
CAP = 60


def lim_of(sym):
    return 0.20 if sym[:3] in ("300", "301", "688", "689") else 0.10


# ---------------- 数据和选股 ----------------
def load(d):
    """两种数据：baostock（bars_*.parquet 带 st / turn / pct，basic_*.parquet 带上市日期，含已退市）或腾讯（universe.csv）。"""
    d = Path(d)
    df = pd.concat([pd.read_parquet(f) for f in sorted(d.glob("bars_*.parquet"))], ignore_index=True)
    for c in ["open", "high", "low", "close", "vol"]:
        df[c] = df[c].astype("float64")
    df = df[(df.close > 0) & (df.open > 0) & (df.vol > 0)].sort_values(["symbol", "date"]).reset_index(drop=True)
    if list(d.glob("basic_*.parquet")):
        b = pd.concat([pd.read_parquet(f) for f in sorted(d.glob("basic_*.parquet"))], ignore_index=True)
        b["symbol"] = b.code.str[3:] + "." + b.code.str[:2].str.upper()
        uni = b.rename(columns={"code_name": "name"})[["symbol", "name", "ipoDate", "outDate"]]
    else:
        uni = pd.read_csv(d / "universe.csv", dtype={"symbol": str})
    return df, uni


def screen(df, uni, k_long=1.6, k_mid=1.3):
    g = df.groupby("symbol", sort=False)
    r = lambda col, n, fn: getattr(g[col].rolling(n), fn)().reset_index(level=0, drop=True)  # noqa: E731
    df["v5"], df["v20"], df["v60"] = r("vol", 5, "mean"), r("vol", 20, "mean"), r("vol", 60, "mean")
    df["pc"] = g.close.shift(1)
    lim = df.symbol.map(lim_of)
    if "st" in df:                                   # baostock：真实涨跌幅（%）和当天是否 ST
        df["pct"] = df.pct.astype("float64") / 100
        lim = np.where(df.st, 0.05, lim)
    else:
        df["pct"] = df.close / df.pc - 1
    df["zt"] = (df.pct >= lim - 0.003).astype(float)
    df["zt5"] = r("zt", 5, "max")
    df["r5"] = df.close / g.close.shift(5) - 1
    df["r60"] = df.close / g.close.shift(60) - 1
    df["hh120"], df["ll60"] = r("high", 120, "max"), r("low", 60, "min")
    df["low5"] = r("low", 5, "min")
    df["n"] = g.cumcount()
    info = uni.set_index("symbol")
    if "ipoDate" in uni:
        ipo = pd.to_datetime(info.ipoDate.reindex(df.symbol).to_numpy())
        listed = pd.Series((pd.to_datetime(df.date).to_numpy() - ipo).days > 365, index=df.index)
        df["mcap"] = df.amount / (df.turn.astype("float64") / 100) / 1e8
        is_st = df.st.astype(bool)
    else:
        first = g.date.transform("min")
        listed = (first <= df.date.min()) | ((pd.to_datetime(df.date) - pd.to_datetime(first)).dt.days > 365)
        shares = (info.nmc * 1e4 / info.price.replace(0, np.nan)).reindex(df.symbol).to_numpy()
        df["mcap"] = shares * df.close.to_numpy() / 1e8
        is_st = df.symbol.isin(uni[uni.name.str.contains("ST|退", na=False)].symbol)
    df["vr"] = df.v5 / df.v60
    sig = (~is_st & listed & (df.n >= 120) & (df.close > df.open) & (df.zt5 == 0)
           & (df.v5 > k_long * df.v60) & (df.v5 > k_mid * df.v20) & df.r5.between(-0.03, 0.10) & (df.r60 < 0.15)
           & (df.close / df.hh120 - 1 < -0.15) & (df.close / df.ll60 - 1 < 0.25) & (df.mcap < 150) & (df.close >= 1))
    c = df[sig].copy()
    c["up"] = (c.pct > 0).astype(int)
    c = c.sort_values(["date", "up", "vr"], ascending=[True, False, False])
    c["rank"] = c.groupby("date").cumcount() + 1
    return c


# ---------------- 卖出模拟 ----------------
RULES = {
    "A 盘中破5日线（现在）": dict(trail="A"),
    "B 收盘破5日线次日开盘": dict(trail="B"),
    "H5 拿5天": dict(hold=5), "H10 拿10天": dict(hold=10), "H20 拿20天": dict(hold=20),
}
for n in (5, 8, 12):
    for act in (0.08, 0.12):
        RULES[f"C-A 区间低点+硬止损8% 时间{n}天 涨{int(act * 100)}%后盘中5日线"] = dict(stop="struct", hard=0.08, time=n, act=act, trail="A")
        RULES[f"C-B 区间低点+硬止损8% 时间{n}天 涨{int(act * 100)}%后收盘5日线"] = dict(stop="struct", hard=0.08, time=n, act=act, trail="B")
for sp in (0.05, 0.07, 0.10):
    for n in (8, None):
        RULES[f"D 固定止损{int(sp * 100)}% 时间{n or '无'}天 涨8%后盘中5日线"] = dict(stop="fixed", sp=sp, time=n, act=0.08, trail="A")
RULES["A+时间8天 涨8%前"] = dict(trail="A", time=8, act=0.08, trail_always=True)


def simulate(O, H, L, C, M4, M5, lim, i0, e, j0, struct_lv, p):
    """i0 = 买入那天的下标，j0 = 第一个能卖的下标，e = 买入价；M4[j] = 前 4 天收盘均价（盘中破位价），M5[j] = 含当天的 5 日线。
    返回 (卖出下标, 价格, 原因)。"""
    n = len(C)
    pending, act_on = False, p.get("act") is None
    for j in range(j0, n):
        pc = C[j - 1]
        down = pc * (1 - lim)
        oneword = H[j] <= down * 1.0005
        k = j - i0
        if pending:
            if not oneword:
                return j, max(O[j], down), "次日开盘"
            continue
        if not oneword:
            lv = []
            trail_on = p.get("trail") == "A" and (act_on or p.get("trail_always"))
            if trail_on and j >= 4:
                lv.append((M4[j], "破5日线"))
            if not act_on:
                if p.get("stop") == "fixed":
                    lv.append((e * (1 - p["sp"]), "固定止损"))
                elif p.get("stop") == "struct":
                    lv.append((e * (1 - p["hard"]), "硬止损"))
            if lv:
                top, why = max(lv)
                if O[j] < top:
                    return j, max(O[j], down), why
                if L[j] < top:
                    return j, top, why
        # 收盘判断
        if p.get("hold") and k >= p["hold"]:
            return j, C[j], "到期"
        if p.get("trail") == "B" and (act_on or p.get("stop") is None) and j >= 4 and C[j] < M5[j]:
            pending = True
        if not act_on and p.get("stop") == "struct" and C[j] < struct_lv:
            pending = True
        if not pending and p.get("time") and not act_on and k >= p["time"]:
            return j, C[j], "时间止损"
        if not pending and k >= CAP:
            return j, C[j], "最长60天"
        if p.get("act") is not None and H[j] >= e * (1 + p["act"]):
            act_on = True
    return n - 1, C[n - 1], "未结束"


def trades(df, picks, mode, rules, top=10):
    want = set(picks.symbol)
    arr = {}
    for s, g in df[df.symbol.isin(want)].groupby("symbol", sort=False):
        C = g.close.to_numpy()
        cs = np.concatenate([[0.0], np.cumsum(C)])
        idx = np.arange(len(C))
        M4 = np.where(idx >= 4, (cs[idx] - cs[np.maximum(idx - 4, 0)]) / 4, np.nan)
        M5 = np.where(idx >= 4, (cs[idx + 1] - cs[np.maximum(idx - 4, 0)]) / 5, np.nan)
        arr[s] = (g.date.to_numpy(), g.open.to_numpy(), g.high.to_numpy(), g.low.to_numpy(), C, M4, M5)
    out = []
    for x in picks[picks["rank"] <= top].itertuples():
        D, O, H, L, C, M4, M5 = arr[x.symbol]
        i = int(np.searchsorted(D, x.date))
        lim = lim_of(x.symbol)
        if mode == "a":
            i0, e, j0 = i, C[i], i + 1
        else:
            if i + 1 >= len(C) or O[i + 1] >= C[i] * (1 + lim) * 0.9995:
                continue
            i0, e, j0 = i + 1, O[i + 1], i + 2
        if j0 >= len(C):
            continue
        for name, p in rules.items():
            jx, px, why = simulate(O, H, L, C, M4, M5, lim, i0, e, j0, x.low5, p)
            out.append((name, x.date, x.symbol, x.rank, D[i0], e, D[jx], px, why, jx - i0, px * (1 - CS) / (e * (1 + CB)) - 1))
    return pd.DataFrame(out, columns=["rule", "sig_date", "symbol", "rank", "buy_date", "buy_px", "sell_date", "sell_px", "why", "days", "ret"])


def stats(t):
    w, lo = t[t.ret > 0].ret, t[t.ret <= 0].ret
    return pd.Series({"笔数": len(t), "每笔平均%": t.ret.mean() * 100, "中位数%": t.ret.median() * 100, "胜率%": (t.ret > 0).mean() * 100,
                      "平均赚%": w.mean() * 100, "平均亏%": lo.mean() * 100, "盈亏比": w.sum() / -lo.sum() if lo.sum() < 0 else np.nan,
                      "平均持有天": t.days.mean(), "2天内卖掉%": (t.days <= 2).mean() * 100, "最差%": t.ret.min() * 100})


def portfolio(t, closes, dates, slot=0.05, per_day=10):
    """每只 slot 净值；每天按排名最多买 per_day 只；不重复持有；现金不够就不买。返回 (日净值 Series, 买入笔数)。"""
    buys = t.sort_values(["buy_date", "rank"]).groupby("buy_date")
    sells = {}
    nav_prev, cash, held, n_buy, navs = 1.0, 1.0, {}, 0, []
    for d in dates:
        for sym in sells.pop(d, []):
            sh, px = held.pop(sym)
            cash += sh * px * (1 - CS)
        if d in buys.groups:
            for x in buys.get_group(d).head(per_day).itertuples():
                if x.symbol in held:
                    continue
                amt = min(slot * nav_prev, cash)
                if amt < slot * nav_prev * 0.5:
                    break
                cash -= amt
                held[x.symbol] = (amt / (x.buy_px * (1 + CB)), x.sell_px)
                sells.setdefault(x.sell_date, []).append(x.symbol)
                n_buy += 1
        row = closes.loc[d]
        mv = 0.0
        for s, (sh, px) in held.items():
            c = row.get(s, np.nan)
            mv += sh * (c if c == c else px)          # 停牌没有收盘价时先按卖出价估
        nav_prev = cash + mv
        navs.append(nav_prev)
    return pd.Series(navs, index=dates), n_buy


def pstats(nav, n_buy):
    yrs = len(nav) / 244
    dd = (nav / nav.cummax() - 1).min()
    rets = nav.pct_change().dropna()
    return pd.Series({"年化%": (nav.iloc[-1] ** (1 / yrs) - 1) * 100, "累计%": (nav.iloc[-1] - 1) * 100, "最大回撤%": dd * 100,
                      "夏普": rets.mean() / rets.std() * np.sqrt(244) if rets.std() > 0 else np.nan, "买入笔数": n_buy})


def main(data, out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    df, uni = load(data)
    picks = screen(df, uni)
    picks = picks[picks.date >= "2022-01-01"]
    print("数据", df.date.min(), df.date.max(), "股票", df.symbol.nunique(), "信号", len(picks), "天数", picks.date.nunique(), flush=True)
    picks.to_csv(out / "picks.csv", index=False, columns=["date", "symbol", "rank", "close", "pct", "vr", "r5", "r60", "mcap"])
    dates = sorted(df.date[df.date >= "2022-01-01"].unique())
    sub = df[df.date >= "2022-01-01"]
    closes = sub.pivot(index="date", columns="symbol", values="close").ffill()
    lines = []
    for mode in ("a", "b"):
        t = trades(df, picks, mode, RULES)
        t.to_csv(out / f"trades_{mode}.csv.gz", index=False)
        st = t.groupby("rule").apply(stats)
        t["year"] = t.sig_date.str[:4]
        yr = t.pivot_table(index="rule", columns="year", values="ret", aggfunc="mean") * 100
        ps = {}
        for name, g in t.groupby("rule"):
            nav, nb = portfolio(g, closes, dates)
            ps[name] = pstats(nav, nb)
            if name in ("A 盘中破5日线（现在）", "B 收盘破5日线次日开盘", "H10 拿10天"):
                nav.to_csv(out / f"nav_{mode}_{name.split()[0]}.csv")
        res = st.join(pd.DataFrame(ps).T).join(yr.add_prefix("年")).sort_values("每笔平均%", ascending=False)
        res.round(2).to_csv(out / f"summary_{mode}.csv")
        lines.append(f"\n## 买入 {'当天收盘' if mode == 'a' else '次日开盘'}\n\n" + res.round(2).to_string())
        why = t.groupby(["rule", "why"]).size().unstack(fill_value=0)
        why.to_csv(out / f"why_{mode}.csv")
    (out / "summary.txt").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main(*sys.argv[1:])
