"""三个量化账户的买入规则加上“不买因子打分最低 20%”有没有用（2026-12-18，接 factorlab）。

打分（每天，股票池 = 非 ST、非北交所、上市满 120 天、当天有成交；只用当天收盘及以前的数据）：
- 等权合成：factorlab 入选的 67 个因子，按样本内方向，截面排名 − 0.5 相加。没有训练，2016 年起都能用（方向用 2016–2021 定，样本内略乐观）
- LightGBM：同样 67 个因子，2016–2020 训练、2021 验证，只看 2022 年以后（样本外）
决策用“买入前一天收盘”的打分（挂单 / 收盘买之前就能算出来，不用到买入当天的数据）。

三个账户的交易（各自原来的回测，规则同线上）：
- 热点主线：exp_hot5（买 = 回到 10 日线 × 1.01 挂单；卖 = 站上 5 日线后破 5 减半、破 10 / 概念破 10 / −10% / 40 天离场）
- 双涨停：exp_dbl19 定稿（止损 8% + 回到起涨点 1.5% 以内 + 收盘站回 5 日线收盘买 + 涨 8% 先卖一半）
- 底部放量 v2：exp_bvol2 的 E1（缩量回踩后转强收盘买）+ XH（一半 +10% 止盈、一半 区间低点 / −8% / 10 天 / 涨 10% 后破 5 日线），
  收盘复核放量（5 天里 ≥ 3 天成交额 ≥ 放量前 60 日均额 × 1.5、没有哪天超过 5 天总额一半），大盘（股票池等权指数）在 20 日线上才买。
  这里在全市场日线上重做（原回测是 1600 只、2022 年起），成交量用成交额，没做“形态分前 10”。
比较：被过滤掉的（打分最低 20%）和留下的，每笔收益、相对大盘的超额、胜率，样本内（≤ 2021）/ 样本外（≥ 2022）、逐年。
"""
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alpha  # noqa: E402

from factorlab import data, evaluate, library  # noqa: E402

OUT = Path(__file__).parent / "results"
DAILY = data.CACHE / "daily"
T0 = time.time()


def log(*a):
    print(f"[{time.time() - T0:5.0f}s]", *a, flush=True)


# ---------------- 打分 ----------------
def rank_u(P, x):
    x = np.where(P.U & np.isfinite(x), x, np.nan)
    alpha.set_ctx(groups=P.N, flags=0)
    r = P.from_sm(alpha.CC_RANK(P.to_sm(x)))
    r[~np.isfinite(x)] = np.nan
    return r


def scores(P):
    f = pd.read_csv(OUT / "flab_factors.csv")
    kept = list(f[f["关5入选"]]["因子"])
    signs = dict(zip(f["因子"], np.sign(f["IC5_样本内"])))
    DAILY.mkdir(exist_ok=True)
    fac = {k: fn for k, _, _, fn in library.all_factors()}
    for k in kept:
        p = DAILY / f"{k}.npy"
        if not p.exists():
            np.save(p, rank_u(P, fac[k](P)).astype(np.float16))
    library._CTX.clear()
    library.Ctx._seq.clear()
    P.drop(*list(P._c))
    log(f"{len(kept)} 个因子的每天排名好了")
    load = lambda k: np.load(DAILY / f"{k}.npy", mmap_mode="r")  # noqa: E731
    if not (DAILY / "_ew.npy").exists():
        s = np.zeros((P.T, P.N))
        n = np.zeros((P.T, P.N))
        for k in kept:
            x = (load(k).astype(np.float64) - 0.5) * signs[k]
            m = np.isfinite(x)
            s += np.where(m, x, 0)
            n += m
        s[n < len(kept) / 2] = np.nan
        np.save(DAILY / "_ew.npy", rank_u(P, s).astype(np.float32))
    if not (DAILY / "_lgb.npy").exists():
        import lightgbm as lgb
        E = evaluate.Evaluator(P)
        y = E.yr[5]
        rows = np.load(data.CACHE / "rows.npy")
        d = P.dates

        def mat(sel_rows):
            m = np.zeros((P.T, P.N), bool)
            m[sel_rows] = True
            m &= P.U & np.isfinite(y)
            X = np.empty((int(m.sum()), len(kept)), np.float32)
            for j, k in enumerate(kept):
                X[:, j] = load(k)[m]
            return X, y[m].astype(np.float32)
        tr = rows[(d[rows] >= data.START) & (d[rows] <= "2020-12-31")]
        va = rows[(d[rows] >= "2021-01-01") & (d[rows] <= data.IS_END)]
        Xtr, ytr = mat(tr)
        Xva, yva = mat(va)
        del E
        params = {"objective": "regression", "learning_rate": 0.05, "num_leaves": 210, "max_depth": 8, "min_data_in_leaf": 500,
                  "colsample_bytree": 0.8879, "subsample": 0.8789, "subsample_freq": 1, "lambda_l1": 205.7, "lambda_l2": 580.98,
                  "num_threads": 2, "verbose": -1, "seed": 7}
        mdl = lgb.train(params, lgb.Dataset(Xtr, ytr), 1000, valid_sets=[lgb.Dataset(Xva, yva)],
                        callbacks=[lgb.early_stopping(50, verbose=False)])
        log(f"LightGBM 最佳轮数 {mdl.best_iteration}")
        del Xtr, Xva
        out = np.full((P.T, P.N), np.nan, np.float32)
        for y0 in range(2016, 2027):
            sel = np.where((d >= f"{y0}-01-01") & (d <= f"{y0}-12-31"))[0]
            if not len(sel):
                continue
            m = np.zeros((P.T, P.N), bool)
            m[sel] = True
            m &= P.U
            X = np.empty((int(m.sum()), len(kept)), np.float32)
            for j, k in enumerate(kept):
                X[:, j] = load(k)[m]
            out[m] = mdl.predict(X, num_iteration=mdl.best_iteration)
        np.save(DAILY / "_lgb.npy", rank_u(P, out.astype(np.float64)).astype(np.float32))
    return np.load(DAILY / "_ew.npy"), np.load(DAILY / "_lgb.npy")


# ---------------- 三个账户的交易 ----------------
def trades_dbl():
    import exp_dbl19 as D19
    import exp_dbl18 as B
    import exp_hot as H
    W, dates, E = B.setup()
    mret = H.market_ew(W)
    E = E[E.L250 == True].reset_index(drop=True)   # noqa: E712
    bt = D19.Bt2(W, dates, mret)
    R = D19.run(bt, E, f=("F2",), stop=0.08, tp1=0.08)
    R["buy_idx"] = R.buy_i.astype(int)
    R["sell_idx"] = R.sell_i.astype(int)
    R["ret_"] = R.ret
    return R[["symbol", "buy_idx", "sell_idx", "ret_"]].rename(columns={"ret_": "ret"})


def trades_hot():
    import exp_hot as H
    import exp_hot5 as H5
    W = H.load_panel(data.LOC, data.FET)
    mret = H.market_ew(W)
    names, members, B = H.load_boards(data.FET, W)
    ev = H.find_events(B, mret, names, members, set(W["close"].columns))
    ev = ev[ev.i <= len(W["close"].index) - 61]
    S = H5.Sim5(W, B, mret)
    pos = {d: i for i, d in enumerate(W["close"].index)}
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
        for s, j in picks:
            for tr in S.trade("A10b", "N510A", j, t, e.code):
                b = pos[tr["buy"]]
                rows.append({"symbol": s, "buy_idx": b, "ret": tr["ret"], "ex_own": tr["ex"], "days": tr["days"]})
    return pd.DataFrame(rows)


def trades_bvol(P):
    import exp_bvol as X
    import exp_bvol2 as X2
    c, o, h, l, amt, to = P.close, P.open, P.high, P.low, P.amt, P.to
    roll = lambda a, n, how, mp=None: getattr(pd.DataFrame(a).rolling(n, min_periods=mp or n), how)().to_numpy()  # noqa: E731
    v5, v20, v60 = roll(amt, 5, "mean"), roll(amt, 20, "mean"), roll(amt, 60, "mean")
    zt5 = roll(P.upc.astype(float), 5, "max")
    r5 = c / data.shift(c, 5) - 1
    r60 = c / data.shift(c, 60) - 1
    hh120, ll60 = roll(h, 120, "max", 100), roll(l, 60, "min", 50)
    mcap = amt / (to / 100)
    age = np.cumsum(np.isfinite(c), axis=0)
    sig = (P.U & (age > 242) & (c > o) & (zt5 == 0) & (v5 > 1.6 * v60) & (v5 > 1.3 * v20) & (r5 >= -0.03) & (r5 <= 0.10)
           & (r60 < 0.15) & (c / hh120 - 1 < -0.15) & (c / ll60 - 1 < 0.25) & (mcap < 1.5e10))
    pre = data.shift(roll(amt, 60, "mean", 40), 5)            # 放量前 60 日均额
    big = np.zeros_like(c)
    mx = np.zeros_like(c)
    for k in range(5):
        a = data.shift(amt, k)
        big += np.nan_to_num(a >= 1.5 * pre)
        mx = np.fmax(mx, a)
    sig &= (big >= 3) & (mx <= 0.5 * (v5 * 5))
    bc, _ = P.bench()
    reg = bc > pd.Series(bc).rolling(20).mean().to_numpy()
    p = X2.EXITS["XS 区间低点止损+10天+涨10%后5日线"]
    rows = []
    for j in np.where(sig.any(axis=0))[0]:
        s = P.syms[j]
        O, H_, L, C, V = o[:, j], h[:, j], l[:, j], c[:, j], amt[:, j]
        ok = np.isfinite(C)
        if ok.sum() < 300:
            continue
        idx = np.where(ok)[0]                                  # 只用有交易的日子（停牌跳过），和原回测的逐只序列一致
        O, H_, L, C, V = O[idx], H_[idx], L[idx], C[idx], V[idx]
        cs = np.concatenate([[0.0], np.cumsum(C)])
        ii = np.arange(len(C))
        M4 = np.where(ii >= 4, (cs[ii] - cs[np.maximum(ii - 4, 0)]) / 4, np.nan)
        M5 = np.where(ii >= 4, (cs[ii + 1] - cs[np.maximum(ii - 4, 0)]) / 5, np.nan)
        lim = X.lim_of(s)
        vs5 = pd.Series(V).rolling(5).mean().to_numpy()
        last = -999
        for si in np.where(sig[idx, j])[0]:
            if si - last < X2.GAP or si < 5:
                continue
            last = si
            zl, vs = L[si - 4:si + 1].min(), vs5[si]
            dried, ent = False, None
            for d in range(si + 1, min(si + X2.W, len(C) - 1) + 1):
                if C[d] < zl:
                    break
                if dried and C[d] > M5[d] and C[d] > O[d]:
                    ent = d
                    break
                if V[d] < 0.6 * vs and C[d] < M5[d]:
                    dried = True
            if ent is None or ent + 1 >= len(C) or not reg[idx[ent]]:
                continue
            e = C[ent]
            jt, pt = X2.sim_tp(O, H_, L, C, lim, ent, e, ent + 1, zl, 0.10, p)
            jx, px, _ = X.simulate(O, H_, L, C, M4, M5, lim, ent, e, ent + 1, zl, p)
            ret = np.mean([q * (1 - X.CS) / (e * (1 + X.CB)) - 1 for q in (pt, px)])
            rows.append({"symbol": s, "buy_idx": int(idx[ent]), "sell_idx": int(idx[max(jt, jx)]), "ret": ret})
    return pd.DataFrame(rows)


# ---------------- 比较 ----------------
def compare(name, T, P, sc):
    bc, _ = P.bench()
    if "sell_idx" in T:
        T["ex"] = T.ret - (bc[T.sell_idx.to_numpy()] / bc[T.buy_idx.to_numpy()] - 1)
    else:
        T["ex"] = T.ex_own
    T["date"] = P.dates[T.buy_idx.to_numpy()]
    T["year"] = T.date.str[:4]
    T["区间"] = np.where(T.date <= data.IS_END, "样本内", "样本外")
    col = {s: i for i, s in enumerate(P.syms)}
    jj = T.symbol.map(col).to_numpy()
    dd = T.buy_idx.to_numpy() - 1
    rows, yrs = [], []
    for sn, S in sc.items():
        T[sn] = S[dd, jj]
    for sn in sc:
        for pn in ("样本内", "样本外"):
            if sn.startswith("LightGBM") and pn == "样本内":
                continue
            x = T[(T["区间"] == pn) & np.isfinite(T[sn])]
            if not len(x):
                continue
            for lab, m in (("全部", np.ones(len(x), bool)), ("留下（打分 > 20%）", x[sn] > 0.2), ("过滤掉（最低 20%）", x[sn] <= 0.2),
                           ("最低 10%", x[sn] <= 0.1), ("最高 20%", x[sn] > 0.8)):
                y = x[m]
                rows.append({"账户": name, "打分": sn, "区间": pn, "分组": lab, "笔数": len(y), "占比": len(y) / len(x),
                             "每笔收益": y.ret.mean(), "每笔超额": y.ex.mean(), "胜率": (y.ret > 0).mean(), "中位收益": y.ret.median()})
        x = T[np.isfinite(T[sn])]
        for yv, g in x.groupby("year"):
            if sn.startswith("LightGBM") and yv < "2022":
                continue
            k, r = g[g[sn] > 0.2], g[g[sn] <= 0.2]
            yrs.append({"账户": name, "打分": sn, "年": yv, "全部笔数": len(g), "过滤掉笔数": len(r), "全部每笔超额": g.ex.mean(),
                        "留下每笔超额": k.ex.mean(), "过滤掉每笔超额": r.ex.mean() if len(r) else np.nan})
    return pd.DataFrame(rows), pd.DataFrame(yrs), T


def main():
    names = [a for a in sys.argv[1:] if not a.startswith("-")] or ["双涨停", "底部放量v2", "热点主线"]
    for name in names:
        if name == "热点主线":
            T = trades_hot()                                   # 先算交易再读面板，省内存
            P = data.Panel()
        else:
            P = data.Panel()
            T = trades_dbl() if name == "双涨停" else trades_bvol(P)
        ew, lg = scores(P)
        log(f"{name}：{len(T)} 笔")
        r, y, T = compare(name, T, P, {"等权合成": ew, "LightGBM": lg})
        T.to_csv(OUT / f"flab_acct_{name}_trades.csv.gz", index=False)
        r.to_csv(data.CACHE / f"acct_{name}.csv", index=False)
        y.to_csv(data.CACHE / f"acct_{name}_yearly.csv", index=False)
        pd.set_option("display.width", 250)
        print(r.round(4).to_string(index=False), flush=True)
        del P, T
    done = [n for n in ("双涨停", "底部放量v2", "热点主线") if (data.CACHE / f"acct_{n}.csv").exists()]
    pd.concat([pd.read_csv(data.CACHE / f"acct_{n}.csv") for n in done]).to_csv(OUT / "flab_accounts.csv", index=False, float_format="%.5f")
    pd.concat([pd.read_csv(data.CACHE / f"acct_{n}_yearly.csv") for n in done]).to_csv(OUT / "flab_accounts_yearly.csv", index=False, float_format="%.5f")
    log("完成", done)


if __name__ == "__main__":
    main()
