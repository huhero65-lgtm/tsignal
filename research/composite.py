"""合并指标：用样本内(2016-2020)数据拟合线性模型，预测未来10日收益，输出顶底分(-100~100)。
分数高 = 预期未来收益低 = 短期顶；分数低 = 短期底。"""
import json
import numpy as np
import pandas as pd

f = pd.read_parquet("features.parquet")

BIN = ["T_frac", "T_chan", "T_upshadow", "T_volfall", "T_engulf", "T_voldiv", "T_rsi", "T_macddiv", "T_maxvol",
       "B_frac", "B_chan", "B_dnshadow", "B_volrise", "B_engulf", "B_voldiv", "B_rsi", "B_macddiv", "B_minvol"]


def make_X(df):
    X = pd.DataFrame(index=df.index)
    X["dev20"] = df.dev20.clip(-4, 4)
    X["pos60"] = df.pos60 - 0.5
    X["rsi"] = (df.rsi - 50) / 50
    X["slope"] = df.ma60_slope.clip(-3, 3)
    X["ret5"] = ((df.aclose / df.groupby("code").aclose.shift(5) - 1) / (df.atr / df.aclose)).clip(-6, 6)
    X["volr"] = np.log((df.amount / df.groupby("code").amount.transform(lambda s: s.rolling(20).mean())).clip(0.1, 10))
    for b in BIN:
        X[b] = df[b].astype(float)
    return X


X = make_X(f)
ok = X.notna().all(axis=1) & f.f10.notna()
IS = ok & (f.date >= "2016-01-01") & (f.date <= "2020-12-31")
OOS = ok & (f.date >= "2021-01-01")

res = {}
for tgt in ("f10", "x10"):
    y = f[tgt].clip(-0.3, 0.3)
    Xi = X[IS]; yi = y[IS] - y[IS].mean()
    mu, sd = Xi.mean(), Xi.std()
    Z = (Xi - mu) / sd
    lam = 1000.0  # 岭回归，防过拟合
    A = Z.T.values @ Z.values + lam * np.eye(Z.shape[1])
    w = np.linalg.solve(A, Z.T.values @ yi.values)
    pred_all = ((X - mu) / sd).values @ w
    f[f"pred_{tgt}"] = np.where(ok, pred_all, np.nan)
    # 分层检验：按预测值五分位看未来收益
    for nm, m in (("IS", IS), ("OOS", OOS)):
        d = f.loc[m, ["date", "pred_" + tgt, "f10", "x10"]].copy()
        d["q"] = pd.qcut(d["pred_" + tgt], 10, labels=False)
        ic = d.groupby("date").apply(lambda g: g["pred_" + tgt].corr(g["x10"], method="spearman")).mean()
        print(f"[{tgt}] {nm} 截面RankIC={ic:.4f}  十分位未来10日收益(bp):")
        print((d.groupby("q")[["f10", "x10"]].mean() * 1e4).round(0).T.to_string())
    res[tgt] = {"w": dict(zip(X.columns, np.round(w * 1e4, 2))), "mu": mu.to_dict(), "sd": sd.to_dict(),
                "coef": w.tolist()}
    print("权重(bp/1σ):", res[tgt]["w"])

# 顶底分：用样本内预测值的分布把预测值映射到 -100~100（预期收益越低分越高）
for tgt in ("f10", "x10"):
    p = f[f"pred_{tgt}"]
    qs = np.nanquantile(p[IS], np.linspace(0, 1, 201))
    res[tgt]["quantiles"] = qs.tolist()
    f[f"score_{tgt}"] = -(np.interp(p, qs, np.linspace(-100, 100, 201)))
    f.loc[p.isna(), f"score_{tgt}"] = np.nan
f[["code", "date", "pred_f10", "pred_x10", "score_f10", "score_x10"]].to_parquet("scores.parquet")
json.dump(res, open("model.json", "w"), ensure_ascii=False, indent=1)
