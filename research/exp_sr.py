"""按“支撑位 / 压力位”做T 的回测（docs/strategy.md 4.23）。

关键位和自选日报 / 个股分析里的一样（app/report.py key_levels）：60 日高低、20 日高低、10/20/60 日线、
近 120 天放量区均价（前 2 段）、筹码平均成本；现价上方最近的是压力位 R1，下方最近的是支撑位 S1（1% 以内的合并）。
每天收盘后按当天的关键位挂第二天的限价单（盘中碰到就成交，日K判断）：

- 空闲时：第二天碰到 R1 → 开正T（卖出），碰到 S1 → 开反T（买入）；开盘就越过的按开盘价成交；
  同一天两个都碰到（日K分不清先后）→ 按离开盘价近的那个算。
- 正T 买回：碰到目标位（开仓时的 S1，或 dynamic=每天更新的 S1）按目标位成交；收盘 ≥ 卖出价 + 1.5×ATR 止损、
  满 15 个交易日超时，都是次日开盘买回。反T 对称。开仓当天不平仓（日K分不清先后，保守）。
- 限价单要“穿过”关键位 0.1% 才算成交（只碰到不一定排得上）；开盘涨停不能买、开盘跌停不能卖。
- 成本和信号回测一样：佣金万 2.5、印花税（2023-08-28 前 0.1%、之后 0.05%）、开盘 / 止损成交单边滑点 0.05%。
- 年降成本 = 机动仓 25% × 每年各对收益之和（和“历史信号回测”口径一致，app/evaluate.py）。

对照：同一批股票、同一段时间里现有 6 个指标的信号做T（run_pairs，线上参数）；
安慰剂：把每天“关键位离现价的距离”随机打乱到别的日子（距离分布不变、位置是乱的），看关键位本身有没有用。

用法：python research/exp_sr.py [watch|hot|panel] [股票数]
"""
import glob
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import indicators as ind                                       # noqa: E402
from indicators.core import THRESHOLDS, TRACK_PARAMS           # noqa: E402
from research.engine2 import COMM, SLIP, run_pairs             # noqa: E402

HOT = Path("/home/claude/hot_p")
PANEL = Path("/home/claude/data")
OUT = Path(__file__).resolve().parent / "results"
WATCH = ("301201.SZ 603613.SH 601020.SH 688228.SH 688230.SH 688622.SH 301577.SZ 301611.SZ 300666.SZ 300679.SZ "
         "688629.SH 301209.SZ 301095.SZ 301285.SZ 688135.SH 688596.SH 688652.SH 301392.SZ").split()
SWING = 0.25
THRU = 0.001          # 穿过关键位 0.1% 才算成交
SL_ATR, MAX_DAYS = TRACK_PARAMS["sl_atr"], TRACK_PARAMS["max_days"]


# ---------------- 数据 ----------------
def load_hot(symbols=None, n=None, seed=0):
    s = pd.concat([pd.read_parquet(f) for f in sorted(glob.glob(str(HOT / "stocks_2024_*.parquet")))])
    s = s.drop_duplicates(["symbol", "date"])
    fl = pd.read_parquet(HOT / "floats.parquet").set_index("symbol")["float_shares"]
    syms = sorted(s.symbol.unique())
    if symbols is None:
        syms = [x for x in syms if not x.endswith(".BJ")]
        syms = list(np.random.default_rng(seed).choice(syms, size=min(n, len(syms)), replace=False))
    else:
        syms = [x for x in symbols if x in set(syms)]
    out = {}
    for sym, g in s[s.symbol.isin(syms)].groupby("symbol"):
        g = g.sort_values("date").reset_index(drop=True)
        f = fl.get(sym)
        g["turnover"] = g["vol"] / f if f and f > 0 else np.nan
        out[sym] = g[["date", "open", "high", "low", "close", "amount", "turnover"]]
    return out


def load_panel(n, seed=0, years=range(2016, 2024)):
    d = pd.concat([pd.read_parquet(PANEL / f"daily_{y}.parquet",
                                   columns=["date", "code", "open", "high", "low", "close", "amount", "turnover", "adj_factor", "is_st"])
                   for y in years])
    d = d[~d.code.str.endswith(".BJ")]
    syms = list(np.random.default_rng(seed).choice(sorted(d.code.unique()), size=n, replace=False))
    out = {}
    for sym, g in d[d.code.isin(syms)].groupby("code"):
        g = g.sort_values("date").reset_index(drop=True)
        for k in ("open", "high", "low", "close"):
            g[k] = g[k].astype(float) * g["adj_factor"].astype(float)       # 后复权
        g["turnover"] = g["turnover"].astype(float) / 100
        g["date"] = pd.to_datetime(g["date"]).dt.strftime("%Y-%m-%d")
        out[sym] = g[["date", "open", "high", "low", "close", "amount", "turnover"]]
    return out


# ---------------- 关键位（逐日，和 report.key_levels 一样） ----------------
def levels(g):
    """返回 R1, S1, R1 名称, S1 名称（第 i 天收盘后算，用于第 i+1 天）。"""
    o, h, l, c, a = (g[k].to_numpy(float) for k in ("open", "high", "low", "close", "amount"))
    n = len(c)
    atr = g["atr"].to_numpy(float)
    cd = g["chip_cost_dev"].to_numpy(float)
    cs = pd.Series(c)
    ma = {k: cs.rolling(k).mean().to_numpy() for k in (10, 20, 60)}
    hh60 = pd.Series(h).rolling(60).max().to_numpy(); ll60 = pd.Series(l).rolling(60).min().to_numpy()
    hh20 = pd.Series(h).rolling(20).max().to_numpy(); ll20 = pd.Series(l).rolling(20).min().to_numpy()
    med = pd.Series(a).rolling(60, min_periods=20).median().shift(1).to_numpy()
    hot = np.where(np.isfinite(med) & (med > 0) & (a >= 2.5 * med))[0]
    avgp = (o + h + l + c) / 4
    R = np.full(n, np.nan); S = np.full(n, np.nan); RN = np.empty(n, object); SN = np.empty(n, object)
    for i in range(60, n):
        px = c[i]
        cand = [(hh60[i], "60日高"), (ll60[i], "60日低"), (hh20[i], "20日高"), (ll20[i], "20日低"),
                (ma[10][i], "10日线"), (ma[20][i], "20日线"), (ma[60][i], "60日线")]
        hz = hot[(hot >= i - 119) & (hot <= i)]
        if len(hz):
            zs, cur = [], [hz[0]]
            for j in hz[1:]:
                if j - cur[-1] > 3:
                    zs.append(cur); cur = []
                cur.append(j)
            zs.append(cur)
            zz = []
            for z in zs:
                z = np.array(z)
                vol = a[z] / avgp[z]
                zz.append((a[z].sum(), a[z].sum() / vol.sum()))
            zz.sort(key=lambda x: -x[0])
            cand += [(v, "放量区均价") for _, v in zz[:2]]
        if np.isfinite(cd[i]) and atr[i] > 0:
            cand.append((px - cd[i] * atr[i], "筹码成本"))
        up = sorted([x for x in cand if np.isfinite(x[0]) and x[0] > px * 1.002], key=lambda x: x[0])
        dn = sorted([x for x in cand if np.isfinite(x[0]) and x[0] < px * 0.998], key=lambda x: -x[0])

        def first(xs):
            if not xs:
                return np.nan, ""
            v, nm = xs[0]
            names = [nm] + [m for w, m in xs[1:] if abs(w / v - 1) < 0.01]
            return v, "、".join(dict.fromkeys(names))
        R[i], RN[i] = first(up)
        S[i], SN[i] = first(dn)
    return R, S, RN, SN


# ---------------- 按关键位做T ----------------
def sim_sr(g, R, S, st, en, dynamic=False, stop=True, both_rule="near"):
    o, h, l, c = (g[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    atr = g["atr"].to_numpy(float)
    dates = g["date"].astype(str).to_numpy()
    stamp = np.where(dates < "2023-08-28", 0.001, 0.0005)
    pc = np.r_[np.nan, c[:-1]]
    lim = g.attrs.get("lim", 0.095)
    can_sell = ~(o <= pc * (1 - lim)); can_buy = ~(o >= pc * (1 + lim))
    rows = []
    state = 0; E = 0.0; ei = 0; tgt = 0.0; satr = 0.0; pend = 0; lvl_name = ""
    for j in range(st, en):
        y = j - 1
        # 1) 次日开盘执行收盘时定下的平仓（止损 / 超时）
        if pend and state:
            if state == -1 and can_buy[j]:
                px = o[j] * (1 + SLIP)
                rows.append((-1, ei, j, (E * (1 - COMM - stamp[ei]) - px * (1 + COMM)) / E, pend, lvl_name)); state = 0; pend = 0
            elif state == 1 and can_sell[j]:
                px = o[j] * (1 - SLIP)
                rows.append((1, ei, j, (px * (1 - COMM - stamp[j]) - E * (1 + COMM)) / E, pend, lvl_name)); state = 0; pend = 0
            if state == 0:
                continue                      # 平仓那天不开新的
        # 2) 持有中：目标位限价单
        if state == -1 and j > ei:
            t = S[y] if dynamic and np.isfinite(S[y]) and S[y] < E else tgt
            fill = o[j] if o[j] <= t else (t if l[j] < t * (1 - THRU) else None)
            if fill is not None and (fill != o[j] or can_buy[j]):
                px = fill * (1 + SLIP) if fill == o[j] else fill
                rows.append((-1, ei, j, (E * (1 - COMM - stamp[ei]) - px * (1 + COMM)) / E, 2, lvl_name)); state = 0; pend = 0
                continue
        elif state == 1 and j > ei:
            t = R[y] if dynamic and np.isfinite(R[y]) and R[y] > E else tgt
            fill = o[j] if o[j] >= t else (t if h[j] > t * (1 + THRU) else None)
            if fill is not None and (fill != o[j] or can_sell[j]):
                px = fill * (1 - SLIP) if fill == o[j] else fill
                rows.append((1, ei, j, (px * (1 - COMM - stamp[j]) - E * (1 + COMM)) / E, 2, lvl_name)); state = 0; pend = 0
                continue
        # 3) 空闲：开仓限价单（用前一天收盘后的关键位）
        if state == 0 and np.isfinite(R[y]) and np.isfinite(S[y]) and atr[y] > 0:
            r, s = R[y], S[y]
            hit_r = o[j] >= r or h[j] > r * (1 + THRU)
            hit_s = o[j] <= s or l[j] < s * (1 - THRU)
            side = 0
            if hit_r and hit_s:
                if both_rule == "skip":
                    side = 0
                else:
                    side = -1 if abs(r - o[j]) <= abs(o[j] - s) else 1
            elif hit_r:
                side = -1
            elif hit_s:
                side = 1
            if side == -1 and (o[j] < r or can_sell[j]):
                E = o[j] * (1 - SLIP) if o[j] >= r else r
                state, ei, tgt, satr, lvl_name = -1, j, s, atr[y], g.attrs["RN"][y]
            elif side == 1 and (o[j] > s or can_buy[j]):
                E = o[j] * (1 + SLIP) if o[j] <= s else s
                state, ei, tgt, satr, lvl_name = 1, j, r, atr[y], g.attrs["SN"][y]
        # 4) 收盘检查止损 / 超时（次日开盘执行）
        if state and not pend and j < en - 1:
            if stop and state == -1 and c[j] >= E + SL_ATR * satr:
                pend = 3
            elif stop and state == 1 and c[j] <= E - SL_ATR * satr:
                pend = 3
            elif j - ei + 1 >= MAX_DAYS:
                pend = 4
    return rows


def summarize(rets, kinds, years):
    rets, kinds = np.asarray(rets, float), np.asarray(kinds)
    out = {}
    for nm, m in (("全部", np.ones(len(rets), bool)), ("正T", kinds == -1), ("反T", kinds == 1)):
        r = rets[m]
        out[nm] = {"对数": int(m.sum()), "每年对数": round(m.sum() / years, 1), "胜率%": round((r > 0).mean() * 100, 1) if len(r) else None,
                   "每对平均%": round(r.mean() * 100, 2) if len(r) else None, "年降成本%": round(SWING * r.sum() / years * 100, 2)}
    return out


def run(stocks, tag, n_placebo=5):
    t0 = time.time()
    recs, pairs = [], []
    ind_rows = []
    for sym, df in stocks.items():
        if len(df) < 200:
            continue
        g = ind.compute_all(df)
        code = sym.split(".")[0]
        g.attrs["lim"] = 0.195 if code.startswith(("300", "301", "688", "689")) else 0.095
        R, S, RN, SN = levels(g)
        g.attrs["RN"], g.attrs["SN"] = RN, SN
        atr = g["atr"].fillna(0).to_numpy(float)
        st = int(np.argmax(atr > 0)) + 61
        en = len(g)
        if en - st < 120:
            continue
        years = (en - st) / 244
        c = g["close"].to_numpy(float)
        for var, kw in (("固定目标", {}), ("每天更新目标", {"dynamic": True}), ("固定目标·不止损", {"stop": False}),
                        ("同日双碰不开", {"both_rule": "skip"})):
            rows = sim_sr(g, R, S, st, en, **kw)
            for k, oi, ci, r, why, nm in rows:
                pairs.append((tag, sym, var, k, g.date.iat[oi], g.date.iat[ci], ci - oi, r, why, nm))
            recs.append((tag, sym, var, years, len(rows), sum(r for *_, r, _w, _n in rows)))
        # 安慰剂：关键位离现价的距离打乱到别的日子
        dR, dS = R / c - 1, S / c - 1
        ok = np.where(np.isfinite(dR) & np.isfinite(dS))[0]
        for sd in range(n_placebo):
            rng = np.random.default_rng(1000 + sd)
            perm = ok.copy(); rng.shuffle(perm)
            R2, S2 = R.copy(), S.copy()
            R2[ok], S2[ok] = c[ok] * (1 + dR[perm]), c[ok] * (1 + dS[perm])
            rows = sim_sr(g, R2, S2, st, en)
            for k, oi, ci, r, why, nm in rows:
                pairs.append((tag, sym, f"安慰剂{sd}", k, g.date.iat[oi], g.date.iat[ci], ci - oi, r, why, ""))
            recs.append((tag, sym, f"安慰剂{sd}", years, len(rows), sum(r for *_, r, _w, _n in rows)))
        # 现有指标（线上参数），同一段
        o = g["open"].to_numpy(float)
        pc = np.r_[np.nan, c[:-1]]
        lim = g.attrs["lim"]
        can_sell = ~(o <= pc * (1 - lim)); can_buy = ~(o >= pc * (1 + lim))
        stamp = np.where(g["date"].astype(str).to_numpy() < "2023-08-28", 0.001, 0.0005)
        for k in ind.INDICATORS:
            s_th, b_th = THRESHOLDS[k]
            sc = np.nan_to_num(g["score_" + k].to_numpy(float), nan=0.0)
            kinds, opens, closes, rets, reasons = run_pairs(o, c, atr, sc, can_sell, can_buy, stamp, float(s_th), float(b_th),
                                                            float(TRACK_PARAMS["tp_atr"]), float(TRACK_PARAMS["sl_atr"]),
                                                            int(TRACK_PARAMS["max_days"]), True, True, st, en)
            for kk, oi, ci, r, why in zip(kinds, opens, closes, rets, reasons):
                pairs.append((tag, sym, "指标·" + ind.SHORT_NAMES[k], int(kk), g.date.iat[oi], g.date.iat[ci], int(ci - oi), float(r), int(why), ""))
            recs.append((tag, sym, "指标·" + ind.SHORT_NAMES[k], years, len(rets), float(rets.sum())))
    P = pd.DataFrame(pairs, columns=["sample", "symbol", "rule", "kind", "open", "close", "days", "ret", "why", "level"])
    Rc = pd.DataFrame(recs, columns=["sample", "symbol", "rule", "years", "n", "sumret"])
    print(f"{tag}: {Rc.symbol.nunique()} 只，{time.time() - t0:.0f} 秒")
    return P, Rc


def report(P, Rc):
    out = []
    for (smp, rule), r in Rc.groupby(["sample", "rule"]):
        yrs = r.years.sum()
        p = P[(P["sample"] == smp) & (P.rule == rule)]
        s = summarize(p.ret, p.kind, yrs)
        out.append({"样本": smp, "规则": rule, "股票": r.symbol.nunique(), "股票·年": round(yrs, 1),
                    **{f"{a}{b}": v for a, d in s.items() for b, v in d.items()},
                    "平均持有天": round(p.days.mean(), 1) if len(p) else None,
                    "止盈占比%": round((p.why == 2).mean() * 100, 1) if len(p) else None,
                    "止损占比%": round((p.why == 3).mean() * 100, 1) if len(p) else None,
                    "单股年降成本中位%": round(float(np.median(SWING * r.sumret / r.years * 100)), 2)})
    return pd.DataFrame(out)


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "watch"
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 300
    if which == "watch":
        stocks = load_hot(WATCH)
    elif which == "hot":
        stocks = load_hot(n=n, seed=7)
    else:
        stocks = load_panel(n, seed=7)
    P, Rc = run(stocks, which)
    OUT.mkdir(exist_ok=True)
    P.to_parquet(OUT / f"sr_pairs_{which}.parquet")
    Rc.to_csv(OUT / f"sr_stock_{which}.csv", index=False)
    rep = report(P, Rc)
    rep.to_csv(OUT / f"sr_summary_{which}.csv", index=False)
    pd.set_option("display.width", 250); pd.set_option("display.max_columns", 40)
    print(rep[["规则", "股票·年", "全部对数", "全部每年对数", "全部胜率%", "全部每对平均%", "全部年降成本%", "正T年降成本%", "反T年降成本%",
               "平均持有天", "止盈占比%", "止损占比%", "单股年降成本中位%"]].to_string(index=False))
