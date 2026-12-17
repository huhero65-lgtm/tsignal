"""量价图规则（用户给的 7 张图）逐条事件检验 + 做T回测（2026-12-17）。

  python research/exp_vp_charts.py events    # 逐条：信号后 5/10/20 天相对同日全样本平均的超额
  python research/exp_vp_charts.py pairs     # 规则组合成量价分，做T回测，和线上量价综合比

数据：大盘股 779 只（2015-07~2023-12）、类似股票 800 只（科创 / 创业 / 高波动小盘，2015~2023）、大样本 707 只（2022-06~2026-11）。
样本内 2016-2021，样本外 2022-2026。前瞻收益 = 次日开盘买、第 h 天收盘，减去同一天同一组所有股票的平均（去掉大盘涨跌）。
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
import indicators.core as C  # noqa: E402
import exp_composite as E  # noqa: E402

OUT = ROOT / "research/results"
HS = (5, 10, 20)


def bars_panel():
    p = pd.read_parquet("/home/claude/swing/panel.parquet")
    p["date"] = pd.to_datetime(p.date).dt.strftime("%Y-%m-%d")
    for code, g in p.groupby("code"):
        b = g.sort_values("date")[["date", "aopen", "ahigh", "alow", "aclose", "amount"]].rename(
            columns={"aopen": "open", "ahigh": "high", "alow": "low", "aclose": "close"}).reset_index(drop=True)
        yield code, b


def bars_similar(n=800):
    d = E.load_full(range(2015, 2024))
    watch = set(pd.read_parquet("/home/claude/w9/daily.parquet").code.unique())
    codes = set(E.similar_universe(d, watch, n_max=n))
    for code, g in d[d.code.isin(codes)].groupby("code"):
        b = g.sort_values("date")[["date", "aopen", "ahigh", "alow", "aclose", "amount"]].rename(
            columns={"aopen": "open", "ahigh": "high", "alow": "low", "aclose": "close"}).reset_index(drop=True)
        yield code, b


def bars_large():
    t = pd.read_parquet("/home/claude/oos/tencent_daily_closed.parquet").sort_values(["code", "date"])
    t["amount"] = t.vol * 100 * (t.open + t.high + t.low + t.close) / 4
    t["date"] = pd.to_datetime(t.date).dt.strftime("%Y-%m-%d")
    for code, g in t.groupby("code", sort=False):
        yield code, g[["date", "open", "high", "low", "close", "amount"]].reset_index(drop=True)


SETS = {"大盘股": bars_panel, "类似股票": bars_similar, "大样本24-26": bars_large}


def events():
    rows = []
    for name, gen in SETS.items():
        parts = []
        for code, b in gen():
            if len(b) < 150:
                continue
            g = C.base_features(b)
            S = C.vp_signals(g)
            o, c = g.open.to_numpy(float), g.close.to_numpy(float)
            df = pd.DataFrame({"date": g.date.to_numpy(), "code": code})
            for h in HS:
                fo = np.r_[o[1:], np.nan]
                fc = np.r_[c[h:], np.full(h, np.nan)]
                df[f"f{h}"] = fc / fo - 1
            for k, v in S.items():
                df[k] = v
            df["T_voldiv"] = g.T_voldiv.to_numpy()      # 线上“新高缩量”（卖）对照
            df["B_voldiv"] = g.B_voldiv.to_numpy()      # 线上“新低缩量”（买）对照
            df["B_minvol"] = g.B_minvol.to_numpy()
            parts.append(df.iloc[60:])
        a = pd.concat(parts, ignore_index=True)
        for h in HS:
            a[f"f{h}"] = a[f"f{h}"].clip(-0.6, 1.5)
            a[f"x{h}"] = a[f"f{h}"] - a.groupby("date")[f"f{h}"].transform("mean")
        a["per"] = np.where(a.date < "2016-01-01", "", np.where(a.date <= "2021-12-31", "样本内16-21", "样本外22-26"))
        a = a[a.per != ""]
        flags = list(C.VP_NAMES) + ["T_voldiv", "B_voldiv", "B_minvol"]
        for k in flags:
            for per, s in a[a[k]].groupby("per"):
                r = {"组": name, "规则": C.VP_NAMES.get(k, k), "key": k, "区间": per, "次数": len(s),
                     "每股每年": round(len(s) / (a[a.per == per].shape[0] / 244), 2)}
                for h in HS:
                    x = s[f"x{h}"].dropna()
                    r[f"超额{h}天%"] = round(x.mean() * 100, 2)
                    r[f"t{h}"] = round(x.mean() / (x.std() / np.sqrt(max(len(x), 2))), 1) if len(x) > 2 else None
                    r[f"跑赢{h}天%"] = round((x > 0).mean() * 100, 1)
                rows.append(r)
                print(r, flush=True)
    out = pd.DataFrame(rows)
    out.to_csv(OUT / "vp_charts_events.csv", index=False)
    return out


# ---------------- 做T回测 ----------------
TOP_W = {"VP_climax_top": 40, "VP_stall_top": 30, "VP_top_break": 40}
BOT_W = {"VP_climax_bot": 40, "VP_stall_bot": 30, "VP_minvol_low": 30, "VP_breakout": 40}


def vp_score(g, top_w=TOP_W, bot_w=BOT_W, shrink_filter=False):
    S = C.vp_signals(g)
    n = len(g)
    top = sum(S[k].astype(float) * w for k, w in top_w.items()) if top_w else np.zeros(n)
    bot = sum(S[k].astype(float) * w for k, w in bot_w.items()) if bot_w else np.zeros(n)
    if shrink_filter:       # 图2：缩量上涨还会涨 → 不卖；缩量下跌还会跌 → 不买
        top = np.where(S["VP_shrink_up"], 0.0, top)
        bot = np.where(S["VP_shrink_dn"], 0.0, bot)
    return np.asarray(top - bot, float)


def _arr_from(g, o, c, can_sell, can_buy, day, first_ok):
    return {"o": o, "c": c, "atr": g.atr.fillna(0).to_numpy(float), "can_sell": can_sell, "can_buy": can_buy,
            "stamp": np.where(day < "2023-08-28", 0.001, 0.0005), "day": day, "first_ok": first_ok, "g": g}


def sets_all():
    import exp_watch5 as W
    out = {}
    daily = W.prep_daily(pd.read_parquet("/home/claude/w9/daily.parquet"))
    prev = {c: dict(zip(g.date, g.rclose.shift(1))) for c, g in daily.groupby("code")}
    first5 = set(pd.read_csv(ROOT / "research/data/watch5.csv").code)
    f5, n4 = {}, {}
    for code, g in daily.groupby("code"):
        A = W.arrays(g, prev[code])
        bars = g[["date", "open", "high", "low", "close", "amount"]].reset_index(drop=True)
        A["g"] = C.base_features(bars)
        (f5 if code in first5 else n4)[code] = A
    out["自选5只"], out["自选新4只"] = f5, n4
    p = pd.read_parquet("/home/claude/swing/panel.parquet")
    p["date"] = pd.to_datetime(p.date).dt.strftime("%Y-%m-%d")
    big = {}
    for code, g0 in p.groupby("code"):
        g0 = g0.sort_values("date").reset_index(drop=True)
        b = g0[["date", "aopen", "ahigh", "alow", "aclose", "amount"]].rename(
            columns={"aopen": "open", "ahigh": "high", "alow": "low", "aclose": "close"})
        if len(b) < 200:
            continue
        g = C.base_features(b)
        day = b.date.to_numpy()
        big[code] = _arr_from(g, b.open.to_numpy(float), b.close.to_numpy(float), ~g0.open_at_down.to_numpy(bool),
                              ~g0.open_at_up.to_numpy(bool), day, day[60])
    out["大盘股"] = big
    d = E.load_full(range(2015, 2024))
    sim = E.similar_universe(d, set(f5) | set(n4))
    rng = np.random.default_rng(1)
    hold_codes = set(rng.choice(sim, min(300, len(sim)), replace=False))
    hold = {}
    for code, g0 in d[d.code.isin(hold_codes)].groupby("code"):
        g0 = g0.sort_values("date").reset_index(drop=True)
        b = g0[["date", "aopen", "ahigh", "alow", "aclose", "amount"]].rename(
            columns={"aopen": "open", "ahigh": "high", "alow": "low", "aclose": "close"})
        if len(b) < 200:
            continue
        g = C.base_features(b)
        day = b.date.to_numpy()
        hold[code] = _arr_from(g, b.open.to_numpy(float), b.close.to_numpy(float), ~(g0.open <= g0.down_limit + 0.001).to_numpy(),
                               ~(g0.open >= g0.up_limit - 0.001).to_numpy(), day, day[min(60, len(day) - 1)])
    out["类似股票"] = hold
    del d
    t = pd.read_parquet("/home/claude/oos/tencent_daily_closed.parquet").sort_values(["code", "date"])
    t["amount"] = t.vol * 100 * (t.open + t.high + t.low + t.close) / 4
    f = pd.read_parquet("/home/claude/oos/tencent_features.parquet").sort_values(["code", "date"])
    f["day"] = f.date.dt.strftime("%Y-%m-%d")
    fg = dict(tuple(f.groupby("code")))
    large = {}
    for code, g in t.groupby("code", sort=False):
        ff = fg.get(code)
        if ff is None or len(ff) != len(g):
            continue
        b = g[["date", "open", "high", "low", "close", "amount"]].reset_index(drop=True)
        gg = C.base_features(b)
        day = ff.day.to_numpy()
        A = _arr_from(gg, ff.aopen.to_numpy(float), ff.aclose.to_numpy(float), ~ff.open_at_down.to_numpy(bool),
                      ~ff.open_at_up.to_numpy(bool), day, day[0])
        A["atr"] = ff.atr.fillna(0).to_numpy(float)
        large[code] = A
    out["大样本"] = large
    return out


WINDOWS = [("自选5只", "2020-07-01", "2023-12-31", "自选5只 20-23"), ("自选5只", "2024-01-02", "2026-11-26", "自选5只 24-26"),
           ("自选新4只", "2000-01-01", "2026-11-26", "自选新4只"), ("大盘股", "2016-01-01", "2021-12-31", "大盘股 16-21（样本内）"),
           ("大盘股", "2022-01-01", "2023-12-29", "大盘股 22-23"), ("类似股票", "2022-01-01", "2023-12-29", "类似股票 22-23"),
           ("大样本", "2024-01-02", "2026-11-26", "大样本 24-26")]


def _freq(stocks, a, b, sc, th):
    v = [sc[c][(A["day"] >= max(a, A["first_ok"])) & (A["day"] <= b)] for c, A in stocks.items()]
    v = np.concatenate(v) if v else np.array([])
    return float((v >= th[0]).mean()) if len(v) else 0.0, float((v <= th[1]).mean()) if len(v) else 0.0


def _quant_th(stocks, a, b, sc, p_hi, p_lo):
    v = np.concatenate([sc[c][(A["day"] >= max(a, A["first_ok"])) & (A["day"] <= b)] for c, A in stocks.items()])
    return float(np.quantile(v, 1 - p_hi)) if p_hi > 0 else 1e9, float(np.quantile(v, p_lo)) if p_lo > 0 else -1e9


def pairs(variants=None):
    from engine2 import random_scores
    S = sets_all()
    print("数据就绪", {k: len(v) for k, v in S.items()}, flush=True)
    variants = variants or {
        "图规则（原样）": dict(),
        "图规则 + 缩量过滤": dict(shrink_filter=True),
        "检验后保留：高位天量卖 + 低位放量大跌买": dict(top_w={"VP_climax_top": 40}, bot_w={"VP_climax_bot": 40}),
        "检验后修正：放量类都当顶": dict(top_w={"VP_climax_top": 40, "VP_breakout": 40, "VP_stall_bot": 30}, bot_w={"VP_climax_bot": 40}),
        "量价综合 + 高位天量 / 低位放量大跌": dict(top_w={"VP_climax_top": 40}, bot_w={"VP_climax_bot": 40}, base="comp"),
    }
    rows = []
    for setname, a, b, label in WINDOWS:
        st = S[setname]
        comp = {c: np.nan_to_num(np.asarray(C.score_composite(A["g"]), float)) for c, A in st.items()}
        chan = {c: np.nan_to_num(np.asarray(C.INDICATORS["chan"][1](A["g"]), float)) for c, A in st.items()}
        r = {"区间": label}
        r["量价综合（线上 90/−60）"], r["量价综合 次/年"] = E.evaluate(st, a, b, comp, (90, -60))
        r["缠论（线上 40/−40）"], _ = E.evaluate(st, a, b, chan, C.THRESHOLDS["chan"])
        for vn, kw in variants.items():
            kw = dict(kw)
            base = kw.pop("base", None)
            th = (90, -60) if base == "comp" else (30, -30)
            vs = {c: vp_score(A["g"], **kw) + (comp[c] if base == "comp" else 0) for c, A in st.items()}
            val, n = E.evaluate(st, a, b, vs, th)
            r[vn], r[vn + " 次/年"] = val, n
            ph, pl = _freq(st, a, b, vs, th)
            # 同频对照：量价综合按同样出信号比例取阈值；随机 5 次平均
            thc = _quant_th(st, a, b, comp, ph, pl)
            r[vn + " | 同频量价综合"], _ = E.evaluate(st, a, b, comp, thc)
            rnd = []
            for seed in range(5):
                rg = np.random.default_rng(seed)
                rs = {c: random_scores(len(A["c"]), ph, pl, rg) for c, A in st.items()}
                rnd.append(E.evaluate(st, a, b, rs, (999, -999))[0])
            r[vn + " | 同频随机"] = float(np.mean(rnd))
        rows.append({k: (round(v, 2) if isinstance(v, float) else v) for k, v in r.items()})
        print(rows[-1], flush=True)
    pd.DataFrame(rows).to_csv(OUT / "vp_charts_pairs.csv", index=False)


if __name__ == "__main__":
    {"events": events, "pairs": pairs}[sys.argv[1]]()
