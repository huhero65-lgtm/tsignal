"""缠论第六轮：什么时候只做一边、什么票适合做（2026-12-25）。

第五轮看到：正T / 反T 的赚亏主要跟着大盘方向走。跑之前写定：
- 规则不动（±40、2 / 1.5 ATR、15 天），把每一轮在开仓信号那天的情况记下来，正T、反T 分开，按五档看每轮净收益。
- 情况（都只用当天收盘及以前）：
  大盘（样本股等权指数）：离 20 日线、离 60 日线、近 5 日涨跌、近 20 日涨跌、站上 20 日线的家数占比；
  个股：近 20 / 60 日涨跌、比大盘强弱（20 日）、ATR 占股价、近 5 天成交额 ÷ 60 天、近 250 天日收益自相关（越负越爱反复）、分数绝对值、量价 v2 分。
- 找：2016–2019 和 2020–2023 两段（随机 700 只）最好档减最差档方向一致，且两段合并按月 t ≥ 3 的，才算“有规律”。
- 每个有规律的条件变成一条开关：不做最差两档（档界用 2016–2023 的）。检验：707 只 2024–25、2026，全市场新股票 2026，自选 10 只 2024 年起。
  采用标准：三组检验都比不加开关好，新股票那组按月 t ≥ 2。
  python research/exp_chan6.py
"""
import pickle
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
import exp_chan5 as H  # noqa: E402

E, X = H.E, H.X
FEATS = ["mkt_ma20", "mkt_ma60", "mkt_r5", "mkt_r20", "breadth", "r20", "r60", "rs20", "atr_pct", "vol_ratio", "autocorr", "score", "vp"]


def hist(n=700, seed=31):
    d = pd.concat([pd.read_parquet(f"/home/claude/data/daily_{y}.parquet") for y in range(2015, 2024)], ignore_index=True)
    d["date"] = pd.to_datetime(d.date).dt.strftime("%Y-%m-%d"); cnt = d.groupby("code").date.count()
    pick = set(np.random.default_rng(seed).choice([c for c in cnt[cnt >= 700].index], n, replace=False)); out = {}
    for code, g in d[d.code.isin(pick)].groupby("code"):
        g = g.sort_values("date").reset_index(drop=True); g = g[g.volume > 0].reset_index(drop=True) if "volume" in g else g
        if g.is_st.astype(bool).mean() > .2:
            continue
        a = g.adj_factor.astype(float); bars = pd.DataFrame({"date": g.date, **{k: g[k] * a for k in ("open", "high", "low", "close")}, "amount": g.amount.astype(float)})
        out[code] = pack(code, bars)
    return out


def pack(code, bars):
    f = E.C.base_features(bars); pct = .2 if code[:3] in ("688", "300", "301") else .1; day = bars.date.astype(str).to_numpy()
    lim = np.where((code[:3] in ("300", "301")) & (day < "2020-08-24"), .1, pct); ro = (bars.open / bars.close.shift(1) - 1).to_numpy()
    return {"o": bars.open.to_numpy(float), "c": bars.close.to_numpy(float), "atr": f.atr.fillna(0).to_numpy(float), "can_sell": ~(ro <= -lim + .003), "can_buy": ~(ro >= lim - .003),
            "stamp": np.where(day < "2023-08-28", .001, .0005), "day": day, "first_ok": day[min(120, len(day) - 1)], "amt": bars.amount.to_numpy(float),
            "F": {"chan_v2": pd.Series(E.C.score_chan(f)).fillna(0).to_numpy()}, "composite": pd.Series(E.C.score_composite(f)).fillna(0).to_numpy()}


def attach(D):
    """每只票逐日的“情况”，[天, 特征]。"""
    ret = pd.DataFrame({k: pd.Series(A["c"], index=A["day"]).pct_change() for k, A in D.items()}).sort_index()
    idx = (1 + ret.clip(-.21, .21).mean(axis=1).fillna(0)).cumprod()
    ab = pd.DataFrame({k: (lambda c: (c > c.rolling(20).mean()).where(c.rolling(20).mean().notna()))(pd.Series(A["c"], index=A["day"])).astype(float) for k, A in D.items()}).sort_index().mean(axis=1)
    M = pd.DataFrame({"mkt_ma20": idx / idx.rolling(20).mean() - 1, "mkt_ma60": idx / idx.rolling(60).mean() - 1, "mkt_r5": idx.pct_change(5), "mkt_r20": idx.pct_change(20), "breadth": ab})
    for A in D.values():
        c = pd.Series(A["c"]); m = M.reindex(A["day"]).to_numpy(); r = c.pct_change(); am = pd.Series(A.get("amt", np.full(len(c), np.nan)))
        r20 = c.pct_change(20)
        A["X"] = np.column_stack([m, r20, c.pct_change(60), r20 - m[:, 3], A["atr"] / c, am.rolling(5).mean() / am.rolling(60).mean(), r.rolling(250, min_periods=120).corr(r.shift(1)),
                                  np.abs(A["F"]["chan_v2"]), A["composite"]]).astype(np.float32)
        A["mret"] = idx.reindex(A["day"]).to_numpy()
    return D


def rounds(D, a, b, gate=None):
    """逐轮：月份、方向、净收益、同期大盘、特征。gate(X) → (允许正T, 允许反T)。"""
    out, yrs = [], 0.0
    for A in D.values():
        ii = np.flatnonzero((A["day"] >= max(a, A["first_ok"])) & (A["day"] <= b))
        if len(ii) < 40:
            continue
        st, en = int(ii[0]), int(ii[-1]) + 1; yrs += (en - st) / 242; z = A["F"]["chan_v2"]; S, B = z >= 40, z <= -40
        gs, gb = gate(A["X"]) if gate else (True, True)
        K, I, J, R = H.run(A["o"], A["c"], A["atr"], S & gs, B & gb, B, S, A["can_sell"], A["can_buy"], A["stamp"], 2., 1.5, 15, st, en)
        if len(R):
            out.append(np.column_stack([[int(A["day"][i][:4]) * 12 + int(A["day"][i][5:7]) for i in I], K, R, K * (A["mret"][J] / A["mret"][I] - 1), A["X"][I - 1]]))
    return np.concatenate(out), yrs


def tmon(m, x):
    u, inv = np.unique(m, return_inverse=True); s = np.bincount(inv, weights=x - x.mean())
    return x.mean() / ((s ** 2).sum() ** .5 / len(x)) if len(x) > 1 else 0


def main():
    f = Path("/tmp/chan6.pkl")
    if f.exists():
        hi, oos, new, watch = pickle.load(open(f, "rb"))
    else:
        oos, watch = E.oos_data(), X.watch_data(); new = H.fresh(set(oos) | set(watch)); hi = hist()
        for D in (oos, watch):
            for A in D.values():
                A["F"] = {"chan_v2": A["F"]["chan_v2"], "g": None}
        b = pd.read_parquet("/tmp/fxp/fx/bars.parquet", columns=["symbol", "date", "amt", "vol"]); b = b[b.vol > 0]; b["code"] = b.symbol.str[:6]; b["date"] = b.date.astype(str)
        for code, g in b[b.code.isin(new)].groupby("code"):
            new[code]["amt"] = g.set_index("date").amt.reindex(new[code]["day"]).to_numpy(float)
        t = pd.read_parquet("/home/claude/oos/tencent_daily.parquet"); t["date"] = pd.to_datetime(t.date).dt.strftime("%Y-%m-%d"); t["amt"] = t.vol * t.rclose
        for code, g in t[t.code.isin(oos)].groupby("code"):
            oos[code]["amt"] = g.drop_duplicates("date").set_index("date").amt.reindex(oos[code]["day"]).to_numpy(float)
        w = pd.read_parquet("/home/claude/w10/bao_daily.parquet")
        for code, g in w[w.code.isin(watch)].groupby("code"):
            watch[code]["amt"] = g.drop_duplicates("date").set_index("date").amount.reindex(watch[code]["day"]).to_numpy(float)
        for D in (hi, oos, new):
            attach(D)
        mk = {d: v for A in oos.values() for d, v in zip(A["day"], A["X"][:, :5])}; attach(watch)       # 自选的大盘用 707 只的（2022-06 起）
        im = {d: v for A in oos.values() for d, v in zip(A["day"], A["mret"])}
        for A in watch.values():
            A["X"][:, :5] = np.array([mk.get(d, [np.nan] * 5) for d in A["day"]]); A["X"][:, 7] = A["X"][:, 5] - A["X"][:, 3]; A["mret"] = np.array([im.get(d, np.nan) for d in A["day"]])
        pickle.dump((hi, oos, new, watch), open(f, "wb"))
    P = [("2016-19", hi, "2016-01-01", "2019-12-31"), ("2020-23", hi, "2020-01-01", "2023-12-31")]
    T = [("707 24-25", oos, "2024-01-02", "2025-12-31"), ("707 2026", oos, "2026-01-01", "2026-11-26"), ("新股票 2026", new, "2026-01-01", "2026-12-01"), ("自选 24-26", watch, "2024-01-02", "2026-11-26")]
    base = {}
    print("数据", len(hi), len(oos), len(new), len(watch)); print("\n各段：方向 轮数 每轮净% / 扣同期大盘后%")
    for nm, D, a, b in P + T:
        r, y = rounds(D, a, b); base[nm] = (r, y); r = r[np.isfinite(r[:, 3])]
        print(nm, f"年降成本 {25 * r[:, 2].sum() / y:.2f}%", *[f"{lab} {int((r[:, 1] == k).sum())} {r[r[:, 1] == k, 2].mean() * 100:+.2f}/{(r[r[:, 1] == k, 2] - r[r[:, 1] == k, 3]).mean() * 100:+.2f}" for k, lab in ((-1, "正T"), (1, "反T"))])
    R1, R2 = base["2016-19"][0], base["2020-23"][0]; RR = np.concatenate([R1, R2]); rules = []
    print("\n特征五档（2016–2023，每轮净%）：低→高 | 两段的 高−低 | t")
    for k, lab in ((-1, "正T"), (1, "反T")):
        for j, fn in enumerate(FEATS):
            c = 4 + j; q = RR[(RR[:, 1] == k) & np.isfinite(RR[:, c])]; cut = np.quantile(q[:, c], [.2, .4, .6, .8]); g = np.searchsorted(cut, q[:, c]); mu = [q[g == i, 2].mean() * 100 for i in range(5)]
            dif = []
            for R in (R1, R2):
                w = R[(R[:, 1] == k) & np.isfinite(R[:, c])]; gg = np.searchsorted(cut, w[:, c]); dif.append((w[gg == 4, 2].mean() - w[gg == 0, 2].mean()) * 100)
            z = np.where(g == 4, q[:, 2] - q[g == 0, 2].mean(), np.where(g == 0, 0, np.nan)); e = g == 4
            xs = np.where(e, q[:, 2] / e.mean(), np.where(g == 0, -q[:, 2] / (g == 0).mean(), 0)); t = tmon(q[:, 0], xs)
            ok = dif[0] * dif[1] > 0 and abs(t) >= 3
            print(f"{lab} {fn:9s}", " ".join(f"{m:+.2f}" for m in mu), "|", " ".join(f"{x:+.2f}" for x in dif), f"| {t:+.1f}", "★" if ok else "")
            if ok:
                rules.append((k, lab, j, fn, "≥" if t > 0 else "≤", cut[1] if t > 0 else cut[2]))
    print("\n开关检验：年降成本（不加 → 加），按月 t；对/年")
    for k, lab, j, fn, op, x in rules:
        def gate(Z, k=k, j=j, op=op, x=x):
            ok = (Z[:, j] >= x) if op == "≥" else (Z[:, j] <= x)
            return (ok, True) if k == -1 else (True, ok)
        line = []
        for nm, D, a, b in P + T:
            r, y = rounds(D, a, b, gate); r0, y0 = base[nm]; ms = np.unique(r0[:, 0]); dm = np.array([(r[r[:, 0] == m, 2].sum() - r0[r0[:, 0] == m, 2].sum()) * 25 / y for m in ms])
            line.append(f"{nm}: {25 * r0[:, 2].sum() / y0:+.2f}→{25 * r[:, 2].sum() / y:+.2f} (t{dm.mean() / dm.std() * len(dm) ** .5:+.1f}, {len(r) / y:.1f})")
        print(f"{lab} 只在 {fn} {op} {x:.3f} 时做 | " + " | ".join(line))


if __name__ == "__main__":
    main()
