"""双涨停：止盈改成“回到前高卖一半、剩下破 5 日线卖完”，以及没回到前高时的几种离场（2026-12-09，在 exp_dbl12 漏洞修正版基础上）。原说明：双涨停完整策略：漏洞修正版（2026-12-09）。和 exp_dbl11 相比：
 1) 只做主板（10% 涨跌停），所有连板日换手都 < 10%（之前只查前两个板）
 2) 买入成交更保守：最低价要低于挂单价 0.5% 以上才算成交（只是“碰到”可能排不上队）
 3) 一字跌停当天卖不出，止损顺延到下一个能卖的交易日按开盘价卖；T 字跌停按跌停价卖
 4) 同一只股票同一时间只做一笔：挂单中或持有中，新出现的连板事件不算
 5) 组合层面：最多同时 5 只、每只 10% 资金（按信号先后，满了就放弃），给出年化、最大回撤、最长连亏
 6) 样本内 / 外：2015-2020 定规则，2021-2026 看是否还成立
规则：两连板（主板，非 ST，上市满 125 天）；起涨前价 ≤ 30、市值 ≤ 200 亿、低位；连板日换手都 < 10%；
     连板结束起 20 天内挂起涨点买；盘中跌破买入价 5% 止损；盘中到二板收盘价止盈；最长 10 天，第 10 天收盘卖。
  在 research 目录下：python exp_dbl12.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exp_hot as H  # noqa: E402
import exp_dbl as D  # noqa: E402
import exp_dbl3 as D3  # noqa: E402

LOC, FET = "/home/claude/data", "/home/claude/hot_p"


def main(out="/home/claude/dbl3"):
    W = H.load_panel(LOC, FET); mret = H.market_ew(W)
    dates, syms = W["close"].index, W["close"].columns
    E = D.find_events(W, D.regime(list(dates)))
    rc, fc = D3.raw_panel(LOC, FET, dates, syms)
    a = pd.concat([pd.read_parquet(f, columns=["date", "code", "total_mv"]) for f in sorted(Path(LOC).glob("daily_20*.parquet"))])
    a["date"] = pd.to_datetime(a.date).dt.strftime("%Y-%m-%d")
    tm = a.pivot(index="date", columns="code", values="total_mv").reindex(index=dates, columns=syms)
    TM, FC, RC = tm.to_numpy(), fc.to_numpy(), rc.to_numpy()
    TO = W["to"].to_numpy()
    d0, jj = (E.d1 - 1).to_numpy(), E.j.to_numpy()
    E["cap"] = np.where(np.isfinite(TM[d0, jj]), TM[d0, jj], FC[d0, jj]) / 1e8
    E["price"] = RC[d0, jj]
    E["to_all"] = [np.nanmax(TO[r.d1:r.e, r.j]) for r in E.itertuples()]
    E["main"] = E.symbol.str[:2].isin(["60", "00"]) & ~E.symbol.str.endswith(".BJ")
    sel = E.main & (E.price <= 30) & (E.cap <= 200) & E.low & (E.to_all < 10)
    C = W["close"].to_numpy(); O = W["open"].to_numpy(); Hh = W["high"].to_numpy(); L = W["low"].to_numpy()
    n = C.shape[0]

    def one_word_down(j, d):
        pc = C[d - 1, j]
        return np.isfinite(Hh[d, j]) and Hh[d, j] <= pc * 0.901

    UC = W["up_close"].to_numpy()

    def ma5(j, d):
        return np.nanmean(C[d - 4:d + 1, j])

    def sim(ev, through=0.005, stop=0.05, cap=10, up=0.0, noreach="到期", cap2=20):
        """前高 = 第一板到买入前一天的最高价。碰到前高先卖一半（max(开盘, 前高)），剩下收盘破 5 日线次日开盘卖。
        没碰到前高时（noreach）：到期 = 第 cap 天收盘卖光；破5 = 买入后收盘破 5 日线次日开盘卖光（第 2 天起）；
        浮盈10破5 = 收盘曾经高于买入价 10% 后再破 5 日线卖光，否则第 cap 天收盘卖；最长 cap2 天。"""
        j, lim = ev.j, ev.p0 * (1 + up)
        k = None
        for d in range(ev.e, min(ev.e + 20, n - 1)):
            if not np.isfinite(L[d, j]) or W["up_open"].iat[d, j]:
                continue
            if L[d, j] <= lim * (1 - through):
                k, px = d, min(O[d, j], lim); break
        if k is None or k + cap2 + 3 >= n:
            return None
        hi = np.nanmax(Hh[ev.d1:k, j])
        sl = px * (1 - stop)
        out, left, half, pend, best = [], 1.0, False, False, px
        for d in range(k + 1, min(k + cap2 + 15, n - 1)):
            if not np.isfinite(C[d, j]):
                continue
            pc = C[d - 1, j]
            if pend:
                if one_word_down(j, d):
                    continue
                out.append((max(O[d, j], pc * 0.9), left, d, "止损")); return k, px, out
            if L[d, j] <= sl and not half:
                if one_word_down(j, d):
                    pend = True; continue
                out.append((max(min(O[d, j], sl), pc * 0.9), left, d, "止损")); return k, px, out
            if not half and Hh[d, j] >= hi:
                out.append((max(O[d, j], hi), 0.5, d, "前高卖半")); left, half = 0.5, True
            c = C[d, j]; best = max(best, c)
            brk = c < ma5(j, d)
            if half:
                if brk or d - k + 1 >= cap2:
                    kk, p = (d, c) if d - k + 1 >= cap2 else self_sell(j, d)
                    out.append((p, left, kk, "破5日线")); return k, px, out
                continue
            if noreach == "破5" and brk:
                kk, p = self_sell(j, d); out.append((p, left, kk, "未到前高·破5日线")); return k, px, out
            if noreach == "浮盈10破5" and best >= px * 1.10 and brk:
                kk, p = self_sell(j, d); out.append((p, left, kk, "未到前高·浮盈后破5日线")); return k, px, out
            if d - k + 1 >= cap:
                out.append((c, left, d, "未到前高·到期")); return k, px, out
        return None

    def self_sell(j, d):
        k = d + 1
        while k < n and (not np.isfinite(O[k, j]) or one_word_down(j, k)):
            k += 1
        return (k, O[k, j]) if k < n else (d, C[d, j])

    def run(kw):
        rr, busy = [], {}
        for ev in E[sel].sort_values("e").itertuples():
            if busy.get(ev.symbol, -1) >= ev.e:
                continue
            r = sim(ev, **kw)
            if r is None:
                busy[ev.symbol] = ev.e + 20; continue
            k, px, xs = r
            last = max(x[2] for x in xs); busy[ev.symbol] = last
            ret = sum(w * (p / px - 1) for p, w, _, _ in xs) - D.COST
            rr.append({"date": ev.date, "ret": ret, "days": last - k + 1, "why": xs[0][3] if len(xs) == 1 else "前高卖半",
                       "half": any(x[3] == "前高卖半" for x in xs), "buy_i": k, "sell_i": last, "sell_date": dates[last]})
        return pd.DataFrame(rr)

    def tst(R, name):
        st = D.stats(R.assign(ex=R.ret), name)
        st["到前高比例"] = R.half.mean(); st["止损比例"] = (R.why == "止损").mean(); st["最差单笔"] = R.ret.min()
        return st

    def port(R):
        held, taken = [], []
        for t in R.sort_values(["buy_i", "date"]).itertuples():
            held = [h for h in held if h >= t.buy_i]
            if len(held) >= 5:
                continue
            held.append(t.sell_i); taken.append(t)
        P = pd.DataFrame([t._asdict() for t in taken])
        pnl = P.groupby("sell_date").ret.sum() * 0.10
        eq = (1 + pnl.reindex(dates).fillna(0)).cumprod()
        yrs = (pd.Timestamp(dates[-1]) - pd.Timestamp(dates[0])).days / 365.25
        return {"组合年化": eq.iloc[-1] ** (1 / yrs) - 1, "最大回撤": (eq / eq.cummax() - 1).min()}

    res = []
    for nm, kw in (("没到前高：第10天收盘卖", dict(noreach="到期")),
                   ("没到前高：收盘破5日线就卖", dict(noreach="破5")),
                   ("没到前高：浮盈过10%后破5日线卖，否则第10天卖", dict(noreach="浮盈10破5")),
                   ("没到前高：第20天收盘卖", dict(noreach="到期", cap=20)),
                   ("没到前高：浮盈过10%后破5日线卖，否则第20天卖", dict(noreach="浮盈10破5", cap=20)),
                   ("（参考）挂单价起涨点×1.01，没到前高第10天卖", dict(noreach="到期", up=0.01))):
        R = run(kw)
        for lab, g in (("全部", R), ("2021-26", R[R.date >= "2021"])):
            st = tst(g, f"{nm}｜{lab}")
            if lab == "全部":
                st.update(port(R))
            res.append(st)
    Sm = pd.DataFrame(res)
    Sm.to_csv(Path(out) / "dbl13_summary.csv", index=False, encoding="utf-8-sig")
    pd.set_option("display.width", 320); pd.set_option("display.max_columns", 25)
    print(Sm[["方案", "笔数", "平均收益", "胜率", "到前高比例", "止损比例", "平均天数", "最差5%", "最好5%", "最差单笔", "年份为正", "组合年化", "最大回撤"]].round(4).to_string(index=False))
    return

    rows = []
    busy_until = {}
    for ev in E[sel].sort_values("e").itertuples():
        if busy_until.get(ev.symbol, -1) >= ev.e:              # 同一只票还在挂单或持有
            continue
        r = sim(ev)
        if r is None:
            busy_until[ev.symbol] = ev.e + 20
            continue
        k, px, p, d, why = r
        busy_until[ev.symbol] = d
        rows.append({"symbol": ev.symbol, "date": ev.date, "buy_i": k, "buy_date": dates[k], "sell_i": d, "sell_date": dates[d],
                     "px": px, "sell": p, "ret": p / px - 1 - D.COST, "why": why, "days": d - k + 1, "bull": ev.bull})
    T = pd.DataFrame(rows)
    T.to_csv(Path(out) / "dbl12_trades.csv", index=False, encoding="utf-8-sig")

    def tstats(R, name):
        st = D.stats(R.assign(ex=R.ret), name)
        st.update({f"{w}比例": (R.why.str.startswith(w)).mean() for w in ("止损", "止盈", "到期")})
        st["最差单笔"] = R.ret.min()
        return st

    res = [tstats(T, "全部（逐笔）"), tstats(T[T.date < "2021"], "样本内 2015-2020"), tstats(T[T.date >= "2021"], "样本外 2021-2026"),
           tstats(T[T.bull == True], "牛市（上证在年线上）"), tstats(T[T.bull == False], "熊市")]   # noqa: E712
    # 对比：成交不保守 / 不顺延跌停（看各修正的影响）
    for nm, kw in (("对比：碰到就成交", dict(through=0.0)), ("挂单价=起涨点×1.01（保守成交）", dict(up=0.01)), ("挂单价=起涨点×1.02（保守成交）", dict(up=0.02)), ("挂单价=起涨点×1.03（保守成交）", dict(up=0.03)), ("不止损（保守成交，止盈二板价，10天）", dict(stop=0.99)), ("止损8%（保守成交）", dict(stop=0.08))):
        rr = []
        busy = {}
        for ev in E[sel].sort_values("e").itertuples():
            if busy.get(ev.symbol, -1) >= ev.e:
                continue
            r = sim(ev, **kw)
            if r is None:
                busy[ev.symbol] = ev.e + 20; continue
            k, px, p, d, why = r; busy[ev.symbol] = d
            rr.append({"date": ev.date, "ret": p / px - 1 - D.COST, "why": why, "days": d - k + 1})
        if nm.startswith("挂单价"):
            RR = pd.DataFrame(rr); res.append(tstats(RR[RR.date >= "2021"], nm + "｜样本外 2021-26")) if False else None
        RR = pd.DataFrame(rr)
        res.append(tstats(RR, nm))
        res.append(tstats(RR[RR.date >= "2021"], nm + "｜样本外 2021-26"))
    # 组合：最多 5 只、每只 10%
    held, taken = [], []
    for t in T.sort_values(["buy_i", "date"]).itertuples():
        held = [h for h in held if h >= t.buy_i]
        if len(held) >= 5:
            continue
        held.append(t.sell_i); taken.append(t)
    P = pd.DataFrame([t._asdict() for t in taken])
    pnl = P.groupby("sell_date").ret.sum() * 0.10
    eq = (1 + pnl.reindex(dates).fillna(0)).cumprod()
    yrs = (pd.Timestamp(dates[-1]) - pd.Timestamp(dates[0])).days / 365.25
    dd = (eq / eq.cummax() - 1).min()
    streak = mx = 0
    for r in P.sort_values("sell_i").ret:
        streak = streak + 1 if r <= 0 else 0; mx = max(mx, streak)
    yearly = eq.groupby(pd.Index(dates).str[:4]).last().pct_change()
    yearly.iloc[0] = eq.groupby(pd.Index(dates).str[:4]).last().iloc[0] - 1
    port = {"组合笔数": len(P), "放弃（满仓）": len(T) - len(P), "年化": eq.iloc[-1] ** (1 / yrs) - 1, "总收益": eq.iloc[-1] - 1,
            "最大回撤": dd, "最长连亏笔数": mx, "平均仓位": float(np.mean([0]))}
    occ = np.zeros(n)
    for t in P.itertuples():
        occ[t.buy_i:t.sell_i + 1] += 0.10
    port["平均仓位"] = occ.mean()
    Sm = pd.DataFrame(res)
    Sm.to_csv(Path(out) / "dbl12_summary.csv", index=False, encoding="utf-8-sig")
    pd.set_option("display.width", 320); pd.set_option("display.max_columns", 25)
    print(Sm[["方案", "笔数", "平均收益", "中位", "胜率", "止损比例", "止盈比例", "到期比例", "平均天数", "最差5%", "最差单笔", "年份为正", "2015-20", "2021-26"]].round(4).to_string(index=False))
    print({k: (round(v, 4) if isinstance(v, float) else v) for k, v in port.items()})
    print("逐年组合收益：", {k: round(v, 3) for k, v in yearly.items()})
    print("事件：选中", int(sel.sum()), "去重后成交", len(T))


if __name__ == "__main__":
    main()
