"""量价分重新训练试验。

  python research/exp_composite.py

训练数据：本地全市场日K（/home/claude/data，2015-07 ~ 2023-12，后复权 = 价格 × 复权因子，真实成交额）。
- “类似股票”：科创板 / 创业板，或 2020-2023 年日均波动（ATR/价）≥ 3% 且中位市值 ≤ 300 亿；排除管理员自选 9 只；最多 800 只
- “大盘股”：研究股票池（/home/claude/swing/panel.parquet，779 只）
训练区间 2016-01 ~ 2021-12；“类似股票 2022-23”为留出检验；2024 年以后完全不参与训练。
模型：岭回归（标准化后 λ = 1000，与线上一致），分数 = 训练集预测值分位数映射到 −100 ~ 100 再取负。
检验：自选 9 只三组、类似股票 2022-23、大样本 707 只 2024-26；相同出信号频率下比较（3 档），双向做T，15 天，2 / 1.5。
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
import indicators.core as C  # noqa: E402
from engine2 import run_pairs  # noqa: E402
import exp_watch5 as W  # noqa: E402

DATA = Path("/home/claude/data")
FREQS = [(0.05, 0.15), (0.03, 0.10), (0.07, 0.20)]
BASE_COLS = None


def X_of(g, extended=False):
    """线上量价分的 24 个特征（+ 可选缠论 v2 特征）。g 为 C.base_features 的结果。"""
    X = pd.DataFrame({"dev20": g.dev20.clip(-4, 4), "pos60": g.pos60 - 0.5, "rsi": (g.rsi - 50) / 50,
                      "slope": g.ma60_slope.clip(-3, 3), "ret5": g.ret5, "volr": g.volr})
    for b in C.LIN_BIN:
        X[b] = g[b].astype(float)
    if extended:
        hi = ((g.pos60 - 0.5) * 2).clip(0, 1); lo = ((0.5 - g.pos60) * 2).clip(0, 1)
        X["chan_top"] = g.T_chan.astype(float) * hi
        X["chan_bot"] = g.B_chan.astype(float) * lo
        X["k23_top"] = g.T_chan_k23.astype(float); X["k23_bot"] = g.B_chan_k23.astype(float)
        X["chan_v2"] = pd.Series(C.score_chan(g)).fillna(0).to_numpy() / 100
    return X


def prep(df):
    """df: date(str), open, high, low, close, amount（复权）→ (g, X_base, X_ext, 前瞻收益)"""
    g = C.base_features(df)
    o, c = g.open.to_numpy(float), g.close.to_numpy(float)
    fwd = {}
    for h in (3, 5, 10):
        fo = np.r_[o[1:], np.nan]
        fc = np.r_[c[h:], np.full(h, np.nan)]
        fwd[h] = fc / fo - 1
    return g, X_of(g), X_of(g, True), fwd


def load_full(years):
    parts = [pd.read_parquet(DATA / f"daily_{y}.parquet") for y in years]
    d = pd.concat(parts, ignore_index=True)
    d["date"] = pd.to_datetime(d.date).dt.strftime("%Y-%m-%d")
    for k in ("open", "high", "low", "close"):
        d["a" + k] = d[k].astype(float) * d.adj_factor.astype(float)
    return d


def similar_universe(d, exclude, n_max=800, seed=0):
    x = d[(d.date >= "2020-01-01")].copy()
    x["vol"] = (x.high - x.low) / x.close
    st = x.groupby("code").agg(vol=("vol", "median"), mv=("total_mv", "median"), n=("date", "count"))
    board = st.index.str[:3].isin(["688", "300", "301"])
    ok = (st.n >= 400) & ((board) | ((st.vol >= 0.03) & (st.mv <= 3e6)))     # total_mv 单位万元：300 亿 = 3e6
    codes = [c for c in st[ok].index if c not in exclude]
    rng = np.random.default_rng(seed)
    if len(codes) > n_max:
        codes = list(rng.choice(codes, n_max, replace=False))
    return codes


def build_train(d, codes, a, b):
    Xb, Xe, Y = [], [], {3: [], 5: [], 10: []}
    for code, g0 in d[d.code.isin(codes)].groupby("code"):
        bars = g0[["date", "aopen", "ahigh", "alow", "aclose", "amount"]].rename(
            columns={"aopen": "open", "ahigh": "high", "alow": "low", "aclose": "close"}).sort_values("date").reset_index(drop=True)
        if len(bars) < 200:
            continue
        g, xb, xe, fwd = prep(bars)
        m = (bars.date >= a) & (bars.date <= b)
        m = m.to_numpy() & (np.arange(len(bars)) >= 60)
        Xb.append(xb[m]); Xe.append(xe[m])
        for h in Y:
            Y[h].append(fwd[h][m])
    return pd.concat(Xb, ignore_index=True), pd.concat(Xe, ignore_index=True), {h: np.concatenate(v) for h, v in Y.items()}


def fit(X, y, lam=1000.0):
    ok = X.notna().all(axis=1).to_numpy() & np.isfinite(y)
    X, y = X[ok], y[ok]
    y = np.clip(y, np.quantile(y, 0.005), np.quantile(y, 0.995))
    mu, sd = X.mean(), X.std().replace(0, 1)
    Z = ((X - mu) / sd).to_numpy()
    yc = y - y.mean()
    w = np.linalg.solve(Z.T @ Z + lam * np.eye(Z.shape[1]), Z.T @ yc)
    p = Z @ w
    return {"cols": list(X.columns), "mu": mu, "sd": sd, "w": w, "quantiles": np.quantile(p, np.linspace(0, 1, 201))}


def score_with(M, X):
    Xc = X[M["cols"]]
    p = (((Xc - M["mu"]) / M["sd"]).to_numpy() @ M["w"])
    s = -np.interp(p, M["quantiles"], np.linspace(-100, 100, len(M["quantiles"])))
    s[Xc.isna().any(axis=1).to_numpy()] = 0
    return s


def prod_model():
    m = C._model()
    return {"cols": m["cols"], "mu": pd.Series(m["mu"]), "sd": pd.Series(m["sd"]), "w": np.array(m["w"]), "quantiles": np.array(m["quantiles"])}


# ---------- 检验数据 ----------
def watch_sets():
    daily = W.prep_daily(pd.read_parquet("/home/claude/w9/daily.parquet"))
    prev = {c: dict(zip(g.date, g.rclose.shift(1))) for c, g in daily.groupby("code")}
    first5 = set(pd.read_csv(ROOT / "research/data/watch5.csv").code)
    out = {}
    for code, g in daily.groupby("code"):
        A = W.arrays(g, prev[code])
        bars = g[["date", "open", "high", "low", "close", "amount"]].reset_index(drop=True)
        gg, xb, xe, _ = prep(bars)
        A["Xb"], A["Xe"], A["group"] = xb, xe, ("first5" if code in first5 else "new4")
        out[code] = A
    return out


def holdout_sets(d, codes):
    out = {}
    for code, g0 in d[d.code.isin(codes)].groupby("code"):
        g0 = g0.sort_values("date").reset_index(drop=True)
        bars = g0[["date", "aopen", "ahigh", "alow", "aclose", "amount"]].rename(
            columns={"aopen": "open", "ahigh": "high", "alow": "low", "aclose": "close"})
        if len(bars) < 200:
            continue
        gg, xb, xe, _ = prep(bars)
        day = bars.date.to_numpy()
        out[code] = {"o": bars.open.to_numpy(float), "c": bars.close.to_numpy(float), "atr": gg.atr.fillna(0).to_numpy(float),
                     "can_sell": ~(g0.open <= g0.down_limit + 0.001).to_numpy(), "can_buy": ~(g0.open >= g0.up_limit - 0.001).to_numpy(),
                     "stamp": np.where(day < "2023-08-28", 0.001, 0.0005), "day": day, "first_ok": day[min(60, len(day) - 1)],
                     "Xb": xb, "Xe": xe}
    return out


def large_sets():
    t = pd.read_parquet("/home/claude/oos/tencent_daily_closed.parquet").sort_values(["code", "date"])
    t["amount"] = t.vol * 100 * (t.open + t.high + t.low + t.close) / 4
    f = pd.read_parquet("/home/claude/oos/tencent_features.parquet").sort_values(["code", "date"])
    f["day"] = f.date.dt.strftime("%Y-%m-%d")
    fg = dict(tuple(f.groupby("code")))
    out = {}
    for code, g in t.groupby("code", sort=False):
        ff = fg.get(code)
        if ff is None or len(ff) != len(g):
            continue
        bars = g[["date", "open", "high", "low", "close", "amount"]].reset_index(drop=True)
        gg, xb, xe, _ = prep(bars)
        day = ff.day.to_numpy()
        out[code] = {"o": ff.aopen.to_numpy(float), "c": ff.aclose.to_numpy(float), "atr": ff.atr.fillna(0).to_numpy(float),
                     "can_sell": ~ff.open_at_down.to_numpy(bool), "can_buy": ~ff.open_at_up.to_numpy(bool), "day": day,
                     "stamp": np.where(day < "2023-08-28", 0.001, 0.0005), "first_ok": day[0], "Xb": xb, "Xe": xe}
    return out


def evaluate(stocks, a, b, scores, th):
    tot, yrs, n = 0.0, 0.0, 0
    for code, A in stocks.items():
        ii = np.flatnonzero((A["day"] >= max(a, A["first_ok"])) & (A["day"] <= b))
        if len(ii) < 40:
            continue
        st, en = int(ii[0]), int(ii[-1]) + 1
        _, _, _, r, _ = run_pairs(A["o"], A["c"], A["atr"], scores[code], A["can_sell"], A["can_buy"], A["stamp"],
                                  th[0], th[1], 2.0, 1.5, 15, True, True, st, en)
        tot += r.sum(); n += len(r); yrs += (en - st) / 242
    return (0.25 * tot / yrs * 100 if yrs else np.nan), (n / yrs if yrs else np.nan)


def thresholds(stocks_scores, stocks, a, b, qt, qb):
    v = np.concatenate([stocks_scores[c][(A["day"] >= max(a, A["first_ok"])) & (A["day"] <= b)] for c, A in stocks.items()])
    return float(np.quantile(v, 1 - qt)), float(np.quantile(v, qb))


def main():
    watch = watch_sets()
    excl = set(watch)
    d = load_full(range(2015, 2024))
    sim = similar_universe(d, excl)
    print("类似股票", len(sim), flush=True)
    rng = np.random.default_rng(1)
    hold_codes = list(rng.choice(sim, min(300, len(sim)), replace=False))
    Xb, Xe, Y = build_train(d, sim, "2016-01-01", "2021-12-31")
    print("训练样本", len(Xb), flush=True)
    panel = pd.read_parquet("/home/claude/swing/panel.parquet")
    panel["date"] = pd.to_datetime(panel.date).dt.strftime("%Y-%m-%d")
    Pb, Pe, PY = build_train(panel, panel.code.unique(), "2016-01-01", "2021-12-31")
    models = {
        "线上模型（大盘股 2016-20，10 天）": (prod_model(), "b"),
        "类似股票 2016-21，10 天": (fit(Xb, Y[10]), "b"),
        "类似股票 2016-21，5 天": (fit(Xb, Y[5]), "b"),
        "类似股票 2016-21，3 天": (fit(Xb, Y[3]), "b"),
        "类似股票 2016-21，5 天 + 缠论v2特征": (fit(Xe, Y[5]), "e"),
        "类似股票 2016-21，10 天 + 缠论v2特征": (fit(Xe, Y[10]), "e"),
        "大盘股 2016-21，5 天": (fit(Pb, PY[5]), "b"),
        "大盘股 2016-21，10 天（重训，对照）": (fit(Pb, PY[10]), "b"),
    }
    hold = holdout_sets(d, hold_codes)
    large = large_sets()
    print("检验数据就绪", len(hold), len(large), flush=True)
    rows = []
    for name, (M, kind) in models.items():
        key = "Xb" if kind == "b" else "Xe"
        sw = {c: score_with(M, A[key]) for c, A in watch.items()}
        sh = {c: score_with(M, A[key]) for c, A in hold.items()}
        sl = {c: score_with(M, A[key]) for c, A in large.items()}
        f5 = {c: A for c, A in watch.items() if A["group"] == "first5"}
        n4 = {c: A for c, A in watch.items() if A["group"] == "new4"}
        for qt, qb in FREQS:
            th = thresholds(sw, f5, "2020-07-01", "2023-12-31", qt, qb)
            thh = thresholds(sh, hold, "2022-01-01", "2023-12-29", qt, qb)
            thl = thresholds(sl, large, "2023-04-03", "2023-12-29", qt, qb)
            row = {"模型": name, "频率": f"{int(qt * 100)}%/{int(qb * 100)}%"}
            row["选参"], _ = evaluate(f5, "2020-07-01", "2023-12-31", sw, th)
            row["验证A"], row["对数"] = evaluate(f5, "2024-01-02", "2026-11-26", sw, th)
            row["验证B"], _ = evaluate(n4, "2000-01-01", "2026-11-26", sw, th)
            row["类似股票22-23"], _ = evaluate(hold, "2022-01-01", "2023-12-29", sh, thh)
            row["大样本24-26"], _ = evaluate(large, "2024-01-02", "2026-11-26", sl, thl)
            rows.append({k: (round(v, 2) if isinstance(v, float) else v) for k, v in row.items()})
            print(rows[-1], flush=True)
    pd.DataFrame(rows).to_csv("/home/claude/w9/composite_results.csv", index=False)


if __name__ == "__main__":
    main()
