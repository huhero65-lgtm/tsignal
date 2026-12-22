"""日线另外 5 个指标（量价、回归、形态、背驰、筹码）第二轮优化（2026-12-22，用户：除了缠论，另外几个策略再琢磨优化）。

  python research/exp_others2.py            # 全部
  python research/exp_others2.py --no-ml    # 只跑规则类

和 4.12 不重复的新做法：
- 量价 v2：不再预测“10 天涨跌”，直接按线上做T规则打标签——第 t 天收盘开正T（次日开盘卖、2 倍 ATR 止盈 / 1.5 倍止损 / 15 天）的收益
  减去开反T 的收益（三重关卡标签，López de Prado 的做法）；LightGBM 和岭回归两种，特征 50 多个（不用换手率，真样本外也能算）。
  训练：全市场随机 1200 只（排除检验用的股票和自选），2016-01 ~ 2020-06，2020 下半年早停；之后的数据都没见过。
- 形态 v2：同一个标签，只用形态开关 ×（高位 / 低位）做岭回归，让数据决定每个形态的权重（可以是负的）。
- 回归：布林带窗口 10 / 20 / 30 × 宽度 1.5 / 2 / 2.5 × 确认（无 / 阴阳线 / 收盘拐头）；再加“× 区间位置”。
- 背驰：4.12 里自选股最好的斜率 0.9、平均成交额 0.9，第一次拿真样本外检验。
- 筹码：区间位置换成 60 日收盘百分位排名；上方套牢盘 / 下方支撑加分。

检验（都和同频随机做T比，3 档相同频率平均；双向、2 / 1.5 倍 ATR、15 天、次日开盘、机动仓 25%）：
  选参 = 自选前 5 只 2020-07 ~ 2023-12；验证 A = 同 5 只 2024-01 ~ 2026-11；验证 B = 后加的 5 只；
  全市场 = 科创创业、主板各 300 只，2019–20 / 2021–23 两段（真实换手率）；
  真样本外 = 研究股票池 707 只（腾讯前复权），2024-01 ~ 2026-11，阈值用它自己 2022-06 ~ 2023-12 的分布定。
"""
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from numba import njit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
import indicators.core as C  # noqa: E402
import exp_chip as X  # noqa: E402
import exp_mature as M  # noqa: E402
from engine2 import run_pairs, random_scores  # noqa: E402

OUT = Path("/home/claude/w10")
FREQS = [(0.05, 0.15), (0.03, 0.10), (0.07, 0.20)]
TH_ONLINE = {"量价": (90, -60), "回归": (100, -100), "形态": (45, -20), "背驰": (50, -50), "筹码": (45, -55), "缠论": (40, -40)}
T0 = time.time()


def log(*a):
    print(f"[{time.time() - T0:6.0f}s]", *a, flush=True)


# ---------------------------------------------------------------- 标签：按线上做T规则
@njit(cache=True)
def t_labels(o, c, atr, tp, sl, maxd):
    """第 t 天收盘发信号、t+1 开盘成交：正T（先卖）/ 反T（先买）各自的收益（不扣成本，不看分数平仓）。"""
    n = len(c)
    rs = np.full(n, np.nan); rb = np.full(n, np.nan)
    for t in range(n - 2):
        a = atr[t]
        if not (a > 0):
            continue
        base = o[t + 1]
        # 正T
        for j in range(t + 1, min(n - 1, t + 1 + maxd)):
            if c[j] <= base - tp * a or c[j] >= base + sl * a or j == t + maxd:
                rs[t] = (base - o[j + 1]) / base
                break
        for j in range(t + 1, min(n - 1, t + 1 + maxd)):
            if c[j] >= base + tp * a or c[j] <= base - sl * a or j == t + maxd:
                rb[t] = (o[j + 1] - base) / base
                break
    return rs, rb


# ---------------------------------------------------------------- 特征（不用换手率）
PAT = [k for k in list(C.PAT_T) + list(C.PAT_B)] + ["T_frac", "B_frac", "T_rsi", "B_rsi", "B_volrise"]


def ml_features(g):
    o, h, l, c, v = (g[k].to_numpy(np.float64) for k in ("open", "high", "low", "close", "amount"))
    s = pd.Series
    atr = g.atr.to_numpy(np.float64)
    ap = atr / c
    cs = s(c)
    F = {}
    F["dev20"] = g.dev20.clip(-6, 6).to_numpy(); F["pos60"] = g.pos60.to_numpy(); F["rsi"] = g.rsi.to_numpy()
    F["slope60"] = g.ma60_slope.clip(-5, 5).to_numpy(); F["ret5"] = g.ret5.to_numpy(); F["volr"] = g.volr.to_numpy()
    F["atrp"] = ap
    for k in (1, 3, 10, 20):
        F[f"r{k}"] = np.clip((c / cs.shift(k).to_numpy() - 1) / ap, -15, 15)
    for n_ in (5, 10):
        F[f"dev{n_}"] = np.clip((c - cs.rolling(n_).mean().to_numpy()) / atr, -6, 6)
    ma = cs.rolling(20).mean(); sd = cs.rolling(20).std()
    pb = ((cs - (ma - 2 * sd)) / (4 * sd)).to_numpy()
    F["pb"] = np.clip(pb, -1, 2); F["pb1"] = np.r_[np.nan, F["pb"][:-1]]
    llv, hhv = s(l).rolling(9).min(), s(h).rolling(9).max()
    rsv = ((cs - llv) / (hhv - llv).replace(0, np.nan) * 100)
    kk = rsv.ewm(alpha=1 / 3, adjust=False).mean(); dd = kk.ewm(alpha=1 / 3, adjust=False).mean(); j = (3 * kk - 2 * dd)
    F["kdj_j"] = j.to_numpy(); F["kdj_dj"] = j.diff().to_numpy()
    dif = cs.ewm(span=12, adjust=False).mean() - cs.ewm(span=26, adjust=False).mean(); dea = dif.ewm(span=9, adjust=False).mean()
    F["dif"] = np.clip(dif.to_numpy() / atr, -6, 6); F["hist"] = np.clip((dif - dea).to_numpy() / atr, -4, 4)
    vs = s(v)
    v5, v20, v60 = vs.rolling(5).mean(), vs.rolling(20).mean(), vs.rolling(60).mean()
    F["v5_20"] = np.log((v5 / v20).clip(0.1, 10)).to_numpy(); F["v20_60"] = np.log((v20 / v60).clip(0.1, 10)).to_numpy()
    F["v1_5"] = np.log((vs / v5.shift(1)).clip(0.1, 10)).to_numpy()
    rng = np.where(h - l > 0, h - l, np.nan)
    F["upsh"] = (h - np.maximum(o, c)) / rng; F["dnsh"] = (np.minimum(o, c) - l) / rng
    F["body"] = np.clip((c - o) / atr, -4, 4); F["clv"] = (c - l) / rng
    pc = cs.shift(1).to_numpy()
    F["gap"] = np.clip((o - pc) / atr, -4, 4)
    hh250, ll250 = s(h).rolling(250, min_periods=120).max(), s(l).rolling(250, min_periods=120).min()
    F["pos250"] = ((cs - ll250) / (hh250 - ll250)).to_numpy()
    hh20, ll20 = s(h).rolling(20).max(), s(l).rolling(20).min()
    F["dd20"] = np.clip((c - hh20.to_numpy()) / atr, -10, 0); F["ru20"] = np.clip((c - ll20.to_numpy()) / atr, 0, 10)
    F["since_hi20"] = s(h).rolling(20).apply(lambda x: 19 - int(np.argmax(x)), raw=True).to_numpy()
    F["since_lo20"] = s(l).rolling(20).apply(lambda x: 19 - int(np.argmin(x)), raw=True).to_numpy()
    for k in PAT:
        F[k] = g[k].astype(float).to_numpy()
    for k in ("T_chan", "B_chan", "T_chan_k23", "B_chan_k23", "T_chan_div", "B_chan_div"):
        F[k] = X.decay(g[k].astype(float).to_numpy())
    return pd.DataFrame(F)


# ---------------------------------------------------------------- 训练集（全市场，排除检验股票）
def train_panel(exclude, n=1200, seed=11):
    d = pd.concat([pd.read_parquet(f"/home/claude/data/daily_{y}.parquet") for y in range(2015, 2022)], ignore_index=True)
    d["date"] = pd.to_datetime(d.date).dt.strftime("%Y-%m-%d")
    cnt = d.groupby("code").date.count()
    codes = [c for c in cnt[cnt >= 600].index if c not in exclude]
    pick = set(np.random.default_rng(seed).choice(codes, min(n, len(codes)), replace=False))
    rows = []
    for code, g in d[d.code.isin(pick)].groupby("code"):
        g = g.sort_values("date").reset_index(drop=True)
        if g.is_st.astype(bool).mean() > 0.2:
            continue
        adj = g.adj_factor.astype(float)
        bars = pd.DataFrame({"date": g.date, "open": g.open * adj, "high": g.high * adj, "low": g.low * adj,
                             "close": g.close * adj, "amount": g.amount.astype(float)})
        gg = C.base_features(bars)
        Fm = ml_features(gg)
        rs, rb = t_labels(bars.open.to_numpy(float), bars.close.to_numpy(float), gg.atr.fillna(0).to_numpy(float), 2.0, 1.5, 15)
        Fm = Fm.astype(np.float32)
        Fm["y"] = rs - rb; Fm["date"] = g.date.to_numpy(); Fm["code"] = code
        Fm = Fm.iloc[120:]
        rows.append(Fm[Fm.y.notna()])
    return pd.concat(rows, ignore_index=True)


def fit_models(P):
    import lightgbm as lgb
    feats = [c for c in P.columns if c not in ("y", "date", "code")]
    tr = P[(P.date >= "2016-01-01") & (P.date <= "2020-06-01")]
    va = P[(P.date >= "2020-07-01") & (P.date <= "2020-12-31")]
    tr = tr.iloc[::2]
    y_tr = tr.y.clip(-0.3, 0.3); y_va = va.y.clip(-0.3, 0.3)
    params = dict(objective="huber", alpha=0.05, learning_rate=0.03, num_leaves=31, min_data_in_leaf=400, feature_fraction=0.7,
                  bagging_fraction=0.7, bagging_freq=1, lambda_l2=10.0, verbose=-1, num_threads=2, seed=3)
    dtr = lgb.Dataset(tr[feats], y_tr); dva = lgb.Dataset(va[feats], y_va)
    bst = lgb.train(params, dtr, 2000, valid_sets=[dva], callbacks=[lgb.early_stopping(100, verbose=False)])
    p_tr = bst.predict(tr[feats], num_iteration=bst.best_iteration)
    q_gbm = np.quantile(p_tr, np.linspace(0, 1, 201))
    from scipy.stats import spearmanr
    ic = spearmanr(bst.predict(va[feats], num_iteration=bst.best_iteration), va.y).correlation
    log(f"LightGBM：{bst.best_iteration} 棵树，验证期秩相关 {ic:.4f}")
    # 岭回归（全部特征，缺失补 0，标准化）
    def ridge(cols, lam=50.0):
        Xt = tr[cols].to_numpy(np.float64)
        mu = np.nanmean(Xt, 0); sd = np.nanstd(Xt, 0); sd[sd == 0] = 1
        Z = np.nan_to_num((Xt - mu) / sd)
        w = np.linalg.solve(Z.T @ Z + lam * len(Z) / 1000 * np.eye(Z.shape[1]), Z.T @ y_tr.to_numpy())
        pt = Z @ w
        Zv = np.nan_to_num((va[cols].to_numpy(np.float64) - mu) / sd)
        log(f"岭回归 {len(cols)} 个特征：验证期秩相关 {spearmanr(Zv @ w, va.y).correlation:.4f}")
        return {"cols": cols, "mu": mu, "sd": sd, "w": w, "q": np.quantile(pt, np.linspace(0, 1, 201))}
    rid_all = ridge(feats)
    pat_cols = [k for k in PAT if k in feats]
    imp = sorted(zip(bst.feature_importance("gain"), feats), reverse=True)[:15]
    log("LightGBM 最重要的特征：", ", ".join(f"{n}" for _, n in imp))
    return {"bst": bst, "feats": feats, "q_gbm": q_gbm, "ridge": rid_all, "pat_cols": pat_cols}


def pattern_model(P):
    """形态 v2：形态开关 ×（高位 / 低位）做岭回归。"""
    from scipy.stats import spearmanr
    tr = P[(P.date >= "2016-01-01") & (P.date <= "2020-06-01")].iloc[::2]
    va = P[(P.date >= "2020-07-01") & (P.date <= "2020-12-31")]
    def design(D):
        pos = D.pos60.fillna(0.5).to_numpy()
        hi = np.clip((pos - 0.5) * 2, 0, 1); lo = np.clip((0.5 - pos) * 2, 0, 1)
        cols = {}
        for k in PAT:
            f = D[k].to_numpy()
            cols[k + "_hi"] = f * hi; cols[k + "_lo"] = f * lo
        return pd.DataFrame(cols)
    Zt = design(tr); Zv = design(va)
    A = Zt.to_numpy(); y = tr.y.clip(-0.3, 0.3).to_numpy()
    w = np.linalg.solve(A.T @ A + 200.0 * np.eye(A.shape[1]), A.T @ y)
    pt = A @ w
    log(f"形态 v2：验证期秩相关 {spearmanr(Zv.to_numpy() @ w, va.y).correlation:.4f}")
    top = sorted(zip(w, Zt.columns))
    log("形态 v2 权重（看底最强 5 个）：", ", ".join(f"{n} {x * 1e4:.1f}" for x, n in top[:5]))
    log("形态 v2 权重（看顶最强 5 个）：", ", ".join(f"{n} {x * 1e4:.1f}" for x, n in top[-5:]))
    nz = pt[pt != 0]
    return {"w": w, "design": design, "q": np.quantile(nz, np.linspace(0, 1, 201)), "weights": dict(zip(Zt.columns, w))}


def to_score(p, q):
    return np.interp(p, q, np.linspace(-100, 100, len(q)))


# ---------------------------------------------------------------- 各算法
def boll_reentry(c, o, n, k, confirm):
    s = pd.Series(c)
    ma = s.rolling(n).mean(); sd = s.rolling(n).std()
    pb = np.nan_to_num(((s - (ma - k * sd)) / (2 * k * sd)).to_numpy(), nan=0.5)
    pb1 = np.r_[0.5, pb[:-1]]
    t = (pb1 > 1) & (pb <= 1); b = (pb1 < 0) & (pb >= 0)
    if confirm == "阴阳线":
        t &= c < o; b &= c > o
    elif confirm == "拐头":
        pc = np.r_[c[0], c[:-1]]
        t &= c < pc; b &= c > pc
    return t.astype(float), b.astype(float)


def variants(A, MD):
    """返回 {(分, 算法): 分数数组}。A 是一只股票的数据（含 F、g）。"""
    F = A["F"]; g = F["g"]
    o, h, l, c, v = (g[k].to_numpy(np.float64) for k in ("open", "high", "low", "close", "amount"))
    pos = F["pos60"]; hi, lo = np.clip((pos - 0.5) * 2, 0, 1), np.clip((0.5 - pos) * 2, 0, 1)
    V = {("缠论", "缠论 v2（主指标，对照）"): F["chan_v2"]}
    # 量价
    V[("量价", "线上（岭回归，预测 10 天涨跌）")] = A["composite"]
    if MD is not None:
        Fm = A["Fm"]
        p = MD["bst"].predict(Fm[MD["feats"]], num_iteration=MD["bst"].best_iteration)
        V[("量价", "v2：LightGBM，按做T规则打标签")] = to_score(p, MD["q_gbm"])
        R = MD["ridge"]
        Z = np.nan_to_num((Fm[R["cols"]].to_numpy(np.float64) - R["mu"]) / R["sd"])
        V[("量价", "v2：岭回归，按做T规则打标签")] = to_score(Z @ R["w"], R["q"])
        PM = MD["pat"]
        pp = PM["design"](Fm).to_numpy() @ PM["w"]
        V[("形态", "v2：形态权重按做T规则学出来")] = np.where(pp == 0, 0.0, to_score(pp, PM["q"]))
        for k in [("量价", "v2：LightGBM，按做T规则打标签"), ("量价", "v2：岭回归，按做T规则打标签"), ("形态", "v2：形态权重按做T规则学出来")]:
            arr = np.nan_to_num(V[k]); arr[:120] = 0.0; V[k] = arr
    # 回归
    V[("回归", "线上（布林带 20 / 2，回到带内）")] = np.nan_to_num(C.score_meanrev(g))
    for n_ in (10, 20, 30):
        for k in (1.5, 2.0, 2.5):
            for cf in ("无", "阴阳线", "拐头"):
                if (n_, k, cf) == (20, 2.0, "无"):
                    continue
                t, b = boll_reentry(c, o, n_, k, cf)
                V[("回归", f"布林带 {n_} / {k}，确认：{cf}")] = 100 * (X.decay(t) - X.decay(b))
    t, b = boll_reentry(c, o, 20, 2.0, "无")
    V[("回归", "布林带 20 / 2 × 区间位置")] = 100 * (X.decay(t) * np.maximum(hi, 0.3) - X.decay(b) * np.maximum(lo, 0.3))
    # 形态
    V[("形态", "线上")] = np.nan_to_num(C.score_pattern(g))
    volk_t = ["T_volfall", "T_voldiv", "T_maxvol"]; volk_b = ["B_volrise_q", "B_voldiv", "B_minvol"]
    vt = sum(g[k].astype(float).to_numpy() * C.PAT_T[k] for k in volk_t); vb = sum(g[k].astype(float).to_numpy() * C.PAT_B[k] for k in volk_b)
    V[("形态", "只用量价形态（4.12 最好）")] = np.clip(vt * hi - vb * lo, -100, 100) * 1.5
    # 背驰
    V[("背驰", "线上（MACD 同色面积 0.8）")] = np.nan_to_num(C.score_chan2(g))
    pdh = np.nan_to_num(hi * 0.5 + np.clip(g.dev20.to_numpy() / 3, 0, 1) * 0.5)
    pdl = np.nan_to_num(lo * 0.5 + np.clip(-g.dev20.to_numpy() / 3, 0, 1) * 0.5)
    for name, mid in (("斜率", 4), ("平均成交额", 6)):
        a, b = M.chan_ev(h, l, c, v, mid, 0.9, False, 1.0, 4)
        ta, ba = (a == 1).astype(float), (b == 1).astype(float)
        V[("背驰", f"{name}背驰 0.9")] = np.clip(X.decay(ta * (60 + 30 * pdh)) - X.decay(ba * (60 + 30 * pdl)), -100, 100)
    # 筹码（要换手率）
    if A.get("has_turn", True):
        cd = F["cdev"]
        V[("筹码", "线上（区间位置 / 偏离平均成本各半）")] = X.chan_with(F, (0.5 * hi + 0.5 * np.clip(cd / 3, 0, 1), 0.5 * lo + 0.5 * np.clip(-cd / 3, 0, 1)))
        pr = pd.Series(c).rolling(60).rank(pct=True).fillna(0.5).to_numpy()
        phi, plo = np.clip((pr - 0.5) * 2, 0, 1), np.clip((0.5 - pr) * 2, 0, 1)
        V[("筹码", "百分位排名 / 偏离平均成本各半")] = X.chan_with(F, (0.5 * phi + 0.5 * np.clip(cd / 3, 0, 1), 0.5 * plo + 0.5 * np.clip(-cd / 3, 0, 1)))
        ab, be = A["above"], A["below"]
        base = V[("筹码", "线上（区间位置 / 偏离平均成本各半）")]
        V[("筹码", "线上 + 套牢盘 / 支撑盘加分")] = np.clip(base + 20 * np.where(base > 0, ab, 0) - 20 * np.where(base < 0, be, 0), -100, 100)
    return V


# ---------------------------------------------------------------- 数据
def add_chip_extra(d):
    for A in d.values():
        g = A["F"]["g"]
        A["above"] = np.nan_to_num(g.chip_above.to_numpy(float)) if "chip_above" in g else np.zeros(len(g))
        A["below"] = np.nan_to_num(g.chip_below.to_numpy(float)) if "chip_below" in g else np.zeros(len(g))


def chip_extra_from_feats(A, turn, avgp):
    from chip import chip_features
    g = A["F"]["g"]
    h, l, c = (g[k].to_numpy(float) for k in ("high", "low", "close"))
    _, _, _, ab, be = chip_features(h, l, c, avgp, turn, A["F"]["atr"])
    A["above"] = np.nan_to_num(ab); A["below"] = np.nan_to_num(be)


def oos_data():
    """研究股票池 707 只（腾讯前复权日K，2022-06 ~ 2026-11），没有换手率。"""
    import oos_tencent as O
    t = pd.read_parquet("/home/claude/oos/tencent_daily.parquet").sort_values(["code", "date"])
    t["date"] = pd.to_datetime(t.date).dt.strftime("%Y-%m-%d")
    t["amount"] = t.vol * 100 * (t.open + t.high + t.low + t.close) / 4
    out = {}
    for code, g in t.groupby("code"):
        g = g[g.vol > 0].reset_index(drop=True)
        if len(g) < 300:
            continue
        bars = g[["date", "open", "high", "low", "close", "amount"]].copy()
        gg = C.base_features(bars)
        day = g.date.to_numpy()
        pct = np.array([O.limit_pct(code, g.name.iloc[i], day[i]) for i in range(len(g))])
        rpc = g.rclose.shift(1).to_numpy()
        ro = g.ropen.to_numpy() / rpc - 1
        F = {"g": gg, "atr": gg.atr.fillna(0).to_numpy(float), "pos60": gg.pos60.fillna(0.5).to_numpy(),
             "chan_v2": pd.Series(C.score_chan(gg)).fillna(0).to_numpy(), "T_chan": gg.T_chan.to_numpy(float),
             "B_chan": gg.B_chan.to_numpy(float), "T_k23": gg.T_chan_k23.to_numpy(float), "B_k23": gg.B_chan_k23.to_numpy(float)}
        out[code] = {"o": bars.open.to_numpy(float), "c": bars.close.to_numpy(float), "atr": F["atr"],
                     "can_sell": ~(ro <= -pct + 0.003), "can_buy": ~(ro >= pct - 0.003),
                     "stamp": np.full(len(g), 0.0005), "day": day, "first_ok": day[min(120, len(g) - 1)], "F": F,
                     "composite": pd.Series(C.score_composite(gg)).fillna(0).to_numpy(), "has_turn": False}
    return out


def attach_ml(d):
    for A in d.values():
        A["Fm"] = ml_features(A["F"]["g"])


# ---------------------------------------------------------------- 检验
def ev(stocks, a, b, sc, th, rng, reps):
    r, nn = X.evaluate(stocks, a, b, sc, th)
    rr = X.evaluate_rand(stocks, a, b, sc, th, rng, reps=reps)
    return r - rr, nn, r


def main(use_ml=True):
    watch = X.watch_data()
    for A in watch.values():
        g = A["F"]["g"]
    mk = X.market_data()
    log("自选 / 全市场就绪", len(watch), {k: len(v) for k, v in mk.items()})
    # 自选和全市场的套牢盘 / 支撑盘（X.feats 只返回了前三个筹码特征，重算一遍）
    d = pd.read_parquet("/home/claude/w10/bao_daily.parquet")
    d = d[(d.tradestatus == "1") & (d.volume > 0) & (d.date < "2026-11-27")].sort_values(["code", "date"])
    for code, g in d.groupby("code"):
        g = g.reset_index(drop=True)
        chip_extra_from_feats(watch[code], (g.turn / 100).to_numpy(float), ((g.open + g.high + g.low + g.close) / 4).to_numpy(float))
    md = pd.concat([pd.read_parquet(f"/home/claude/data/daily_{y}.parquet") for y in range(2018, 2024)], ignore_index=True)
    md["date"] = pd.to_datetime(md.date).dt.strftime("%Y-%m-%d")
    allm = {c: A for v in mk.values() for c, A in v.items()}
    for code, g in md[md.code.isin(list(allm))].groupby("code"):
        g = g.sort_values("date").reset_index(drop=True)
        adj = g.adj_factor.astype(float)
        chip_extra_from_feats(allm[code], (g.turnover.astype(float) / 100).to_numpy(), (g.vwap * adj).to_numpy(float))
    del md
    oos = oos_data()
    log("真样本外就绪", len(oos))
    MD = None
    if use_ml:
        exclude = set(watch) | set(allm)
        P = train_panel(exclude)
        log("训练集", len(P), "行", P.code.nunique(), "只")
        MD = fit_models(P)
        MD["pat"] = pattern_model(P)
        import pickle
        pickle.dump({"feats": MD["feats"], "q_gbm": MD["q_gbm"], "ridge": MD["ridge"], "pat_w": MD["pat"]["weights"], "pat_q": MD["pat"]["q"]},
                    open(OUT / "others2_models.pkl", "wb"))
        MD["bst"].save_model(str(OUT / "others2_gbm.txt"))
        del P
        for dd in [watch, oos] + list(mk.values()):
            attach_ml(dd)
        log("特征就绪")
    for dd in [watch, oos] + list(mk.values()):
        for A in dd.values():
            A["V"] = variants(A, MD)
            A.pop("Fm", None)
    log("分数就绪")
    f5 = {c: A for c, A in watch.items() if A["group"] == "first5"}
    n5 = {c: A for c, A in watch.items() if A["group"] == "new5"}
    keys = list(next(iter(watch.values()))["V"])
    rows = []
    for key in keys:
        fam, name = key
        sw = {c: A["V"][key] for c, A in watch.items()}
        sm = {k: {c: A["V"][key] for c, A in v.items()} for k, v in mk.items()}
        so = {c: A["V"][key] for c, A in oos.items() if key in A["V"]}
        for fq in FREQS + ["线上阈值"]:
            online = fq == "线上阈值"
            if online and not (name.startswith("线上") or fam == "缠论"):
                continue
            th = TH_ONLINE[fam] if online else X.thq(sw, f5, "2020-07-01", "2023-12-31", *fq)
            row = {"分": fam, "算法": name, "频率": "线上阈值" if online else f"{int(fq[0] * 100)}%/{int(fq[1] * 100)}%"}
            rng = np.random.default_rng(8)
            for col, stocks, a, b in (("选参", f5, "2020-07-01", "2023-12-31"), ("验证A", f5, "2024-01-02", "2026-11-26"),
                                      ("验证B", n5, "2000-01-01", "2026-11-26")):
                r, nn, raw = ev(stocks, a, b, sw, th, rng, 3)
                row[col] = r
                if col == "验证A":
                    row["对数/年"] = nn
            for per, (a, b) in (("全市场19-20", ("2019-01-01", "2020-12-31")), ("全市场21-23", ("2021-01-01", "2023-12-29"))):
                mm = []
                for k, stocks in mk.items():
                    thm = TH_ONLINE[fam] if online else X.thq(sm[k], stocks, "2019-01-01", "2020-12-31", *fq)
                    mm.append(ev(stocks, a, b, sm[k], thm, rng, 1)[0])
                row[per] = float(np.mean(mm))
            if so:
                tho = TH_ONLINE[fam] if online else X.thq(so, oos, "2022-06-01", "2023-12-29", *fq)
                r, nn, raw = ev(oos, "2024-01-02", "2026-11-26", so, tho, rng, 1)
                row["真样本外24-26"] = r; row["真样本外原始"] = raw; row["真样本外对数/年"] = nn
            rows.append({k: (round(v, 2) if isinstance(v, float) else v) for k, v in row.items()})
            log(rows[-1])
    df = pd.DataFrame(rows)
    df.to_csv(OUT / "others2_results.csv", index=False)
    cols = ["选参", "验证A", "验证B", "全市场19-20", "全市场21-23", "真样本外24-26"]
    s = df[df.频率 != "线上阈值"].groupby(["分", "算法"], sort=False)[cols + ["对数/年"]].mean().round(2)
    s.to_csv(OUT / "others2_summary.csv")
    log("\n" + s.to_string())


if __name__ == "__main__":
    main(use_ml="--no-ml" not in sys.argv)
