"""量价 v2 第二步（2026-12-22）：exp_others2 的模型只用到 2020 年上半年训练，2020 下半年验证期秩相关是负的（行情阶段变了）。
这里把训练延长到 2022 年底（2023 年早停），让模型见过更多种行情，只看完全没见过的 2024-01 ~ 2026-11：
真样本外 707 只 + 自选两组的 2024 年以后。

  python research/exp_others3.py

模型：
- A：LightGBM，标签 = 正T 收益 − 反T 收益（同 exp_others2）
- B：同 A，标签按日期去掉全市场平均（只学个股相对的部分）
- C：岭回归，标签同 A
- 形态 v2：同 exp_others2，训练期延长
- 组合：线上量价分和 A 的分数平均
"""
import pickle
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
import exp_others2 as E  # noqa: E402
import exp_chip as X  # noqa: E402

log = E.log
OUT = E.OUT


def panel(exclude, n=1400, seed=12):
    d = pd.concat([pd.read_parquet(f"/home/claude/data/daily_{y}.parquet") for y in range(2015, 2024)], ignore_index=True)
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
        gg = E.C.base_features(bars)
        Fm = E.ml_features(gg).astype(np.float32)
        rs, rb = E.t_labels(bars.open.to_numpy(float), bars.close.to_numpy(float), gg.atr.fillna(0).to_numpy(float), 2.0, 1.5, 15)
        Fm["y"] = rs - rb; Fm["date"] = g.date.to_numpy(); Fm["code"] = code
        Fm = Fm.iloc[120:]
        rows.append(Fm[Fm.y.notna()])
    P = pd.concat(rows, ignore_index=True)
    P["y_dm"] = P.y - P.groupby("date").y.transform("mean")
    return P


def fit(P, target):
    import lightgbm as lgb
    from scipy.stats import spearmanr
    feats = [c for c in P.columns if c not in ("y", "y_dm", "date", "code")]
    tr = P[(P.date >= "2016-01-01") & (P.date <= "2022-12-01")].iloc[::2]
    va = P[(P.date >= "2023-01-01") & (P.date <= "2023-12-31")]
    params = dict(objective="huber", alpha=0.05, learning_rate=0.03, num_leaves=31, min_data_in_leaf=800, feature_fraction=0.7,
                  bagging_fraction=0.7, bagging_freq=1, lambda_l2=10.0, verbose=-1, num_threads=2, seed=3)
    bst = lgb.train(params, lgb.Dataset(tr[feats], tr[target].clip(-0.3, 0.3)), 3000,
                    valid_sets=[lgb.Dataset(va[feats], va[target].clip(-0.3, 0.3))], callbacks=[lgb.early_stopping(150, verbose=False)])
    pv = bst.predict(va[feats], num_iteration=bst.best_iteration)
    log(f"LightGBM（{target}）：{bst.best_iteration} 棵树，2023 年秩相关 {spearmanr(pv, va.y).correlation:.4f}（对原始标签）")
    q = np.quantile(bst.predict(tr[feats], num_iteration=bst.best_iteration), np.linspace(0, 1, 201))
    imp = sorted(zip(bst.feature_importance("gain"), feats), reverse=True)[:12]
    log("  最重要：", ", ".join(n for _, n in imp))
    return bst, feats, q


def fit_ridge(P):
    from scipy.stats import spearmanr
    feats = [c for c in P.columns if c not in ("y", "y_dm", "date", "code")]
    tr = P[(P.date >= "2016-01-01") & (P.date <= "2022-12-01")].iloc[::2]
    va = P[(P.date >= "2023-01-01") & (P.date <= "2023-12-31")]
    Xt = tr[feats].to_numpy(np.float64)
    mu = np.nanmean(Xt, 0); sd = np.nanstd(Xt, 0); sd[sd == 0] = 1
    Z = np.nan_to_num((Xt - mu) / sd)
    y = tr.y.clip(-0.3, 0.3).to_numpy()
    w = np.linalg.solve(Z.T @ Z + 0.05 * len(Z) * np.eye(Z.shape[1]), Z.T @ y)
    Zv = np.nan_to_num((va[feats].to_numpy(np.float64) - mu) / sd)
    log(f"岭回归：2023 年秩相关 {spearmanr(Zv @ w, va.y).correlation:.4f}")
    return {"cols": feats, "mu": mu, "sd": sd, "w": w, "q": np.quantile(Z @ w, np.linspace(0, 1, 201))}


def pat_fit(P):
    from scipy.stats import spearmanr
    tr = P[(P.date >= "2016-01-01") & (P.date <= "2022-12-01")].iloc[::2]
    va = P[(P.date >= "2023-01-01") & (P.date <= "2023-12-31")]
    design = lambda D: pd.DataFrame({f"{k}_{s}": D[k].to_numpy() * (np.clip((D.pos60.fillna(0.5).to_numpy() - 0.5) * 2, 0, 1) if s == "hi"   # noqa: E731
                                                                       else np.clip((0.5 - D.pos60.fillna(0.5).to_numpy()) * 2, 0, 1))
                                     for k in E.PAT for s in ("hi", "lo")})
    A = design(tr).to_numpy(); y = tr.y.clip(-0.3, 0.3).to_numpy()
    w = np.linalg.solve(A.T @ A + 200.0 * np.eye(A.shape[1]), A.T @ y)
    log(f"形态 v2：2023 年秩相关 {spearmanr(design(va).to_numpy() @ w, va.y).correlation:.4f}")
    pt = A @ w
    return {"w": w, "design": design, "q": np.quantile(pt[pt != 0], np.linspace(0, 1, 201)), "cols": list(design(tr.iloc[:2]).columns)}


def main():
    watch = X.watch_data()
    mk = X.market_data()
    oos = E.oos_data()
    log("数据就绪")
    exclude = set(watch) | {c for v in mk.values() for c in v}
    P = panel(exclude)
    log("训练集", len(P), "行", P.code.nunique(), "只")
    mA = fit(P, "y"); mB = fit(P, "y_dm"); rC = fit_ridge(P); pm = pat_fit(P)
    mA[0].save_model(str(OUT / "others3_gbmA.txt"))
    pickle.dump({"featsA": mA[1], "qA": mA[2], "ridge": rC, "pat_w": pm["w"], "pat_q": pm["q"], "pat_cols": pm["cols"]}, open(OUT / "others3_models.pkl", "wb"))
    del P
    for dd in [watch, oos]:
        for A in dd.values():
            Fm = E.ml_features(A["F"]["g"])
            V = {("缠论", "缠论 v2（对照）"): A["F"]["chan_v2"], ("量价", "线上"): A["composite"]}
            for tag, (bst, feats, q) in (("A：LightGBM", mA), ("B：LightGBM 去掉全市场", mB)):
                V[("量价", tag)] = E.to_score(bst.predict(Fm[feats], num_iteration=bst.best_iteration), q)
            Z = np.nan_to_num((Fm[rC["cols"]].to_numpy(np.float64) - rC["mu"]) / rC["sd"])
            V[("量价", "C：岭回归")] = E.to_score(Z @ rC["w"], rC["q"])
            V[("量价", "组合：线上 + A 平均")] = 0.5 * A["composite"] + 0.5 * V[("量价", "A：LightGBM")]
            pp = pm["design"](Fm).to_numpy() @ pm["w"]
            V[("形态", "v2（训练到 2022）")] = np.where(pp == 0, 0.0, E.to_score(pp, pm["q"]))
            V[("形态", "线上")] = np.nan_to_num(E.C.score_pattern(A["F"]["g"]))
            for k in V:
                if k[1] not in ("线上", "缠论 v2（对照）"):
                    V[k] = np.nan_to_num(V[k]); V[k][:120] = 0.0
            A["V"] = V
    log("分数就绪")
    f5 = {c: A for c, A in watch.items() if A["group"] == "first5"}
    n5 = {c: A for c, A in watch.items() if A["group"] == "new5"}
    rows = []
    for key in watch[next(iter(watch))]["V"]:
        sw = {c: A["V"][key] for c, A in watch.items()}
        so = {c: A["V"][key] for c, A in oos.items()}
        for fq in E.FREQS:
            rng = np.random.default_rng(9)
            th = X.thq(sw, f5, "2020-07-01", "2023-12-31", *fq)
            tho = X.thq(so, oos, "2022-06-01", "2023-12-29", *fq)
            row = {"分": key[0], "算法": key[1], "频率": f"{int(fq[0] * 100)}%/{int(fq[1] * 100)}%"}
            row["自选前5只 24-26"], row["对数/年"], _ = E.ev(f5, "2024-01-02", "2026-11-26", sw, th, rng, 5)
            row["后5只 24-26"], _, _ = E.ev(n5, "2024-01-02", "2026-11-26", sw, th, rng, 5)
            row["真样本外 24-26"], row["样本外对数/年"], row["样本外原始"] = E.ev(oos, "2024-01-02", "2026-11-26", so, tho, rng, 2)
            for y0, y1 in (("2024-01-02", "2024-12-31"), ("2025-01-02", "2025-12-31"), ("2026-01-05", "2026-11-26")):
                row[f"样本外 {y0[:4]}"] = E.ev(oos, y0, y1, so, tho, rng, 1)[0]
            rows.append({k: (round(v, 2) if isinstance(v, float) else v) for k, v in row.items()})
            log(rows[-1])
    df = pd.DataFrame(rows)
    df.to_csv(OUT / "others3_results.csv", index=False)
    s = df.groupby(["分", "算法"], sort=False).mean(numeric_only=True).round(2)
    s.to_csv(OUT / "others3_summary.csv")
    log("\n" + s.to_string())


if __name__ == "__main__":
    main()
