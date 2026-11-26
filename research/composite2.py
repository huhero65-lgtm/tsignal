"""合并指标 v2：个股特征 + 大盘环境特征；比较 线性岭回归 vs 梯度提升树。样本内拟合，样本外检验。"""
import json, pickle
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from composite import make_X  # 复用个股特征（会重新运行 composite 的拟合，速度可接受）

f = pd.read_parquet("features.parquet")
X = make_X(f)
# ---- 大盘环境：股票池等权 ----
mk = pd.DataFrame({"date": f.date, "below20": (f.aclose < f.ma20).astype(float), "dev": f.dev20.clip(-4, 4),
                   "r1": f.groupby("code").aclose.pct_change()})
m = mk.groupby("date").agg(breadth=("below20", "mean"), mdev=("dev", "mean"), r1=("r1", "mean"))
m["idx"] = (1 + m.r1.fillna(0)).cumprod()
m["m_ret5"] = m.idx / m.idx.shift(5) - 1
m["m_ret20"] = m.idx / m.idx.shift(20) - 1
m["m_vol20"] = m.r1.rolling(20).std()
m.to_parquet("market.parquet")
X = X.join(f[["date"]].merge(m[["breadth", "mdev", "m_ret5", "m_ret20", "m_vol20"]], left_on="date",
                                right_index=True, how="left").drop(columns="date"))
X["rel_dev"] = X.dev20 - X.mdev  # 个股相对大盘的偏离

y = f.f10.clip(-0.3, 0.3)
ok = X.notna().all(axis=1) & y.notna()
IS = ok & (f.date >= "2016-01-01") & (f.date <= "2020-12-31")
OOS = ok & (f.date >= "2021-01-01")
VAL = ok & (f.date >= "2019-07-01") & (f.date <= "2020-12-31")


def report(pred, name):
    out = {}
    for nm, msk in (("IS", IS), ("OOS", OOS)):
        d = pd.DataFrame({"p": pred[msk], "f10": f.f10[msk]})
        d["q"] = pd.qcut(d.p, 10, labels=False, duplicates="drop")
        t = d.groupby("q").f10.mean() * 1e4
        out[nm] = t.round(0).tolist()
        print(f"{name} {nm} 十分位f10(bp): {out[nm]}  spread={t.iloc[-1]-t.iloc[0]:.0f}")
    return out


# 线性
Xi = X[IS]; mu, sd = Xi.mean(), Xi.std()
Z = ((X - mu) / sd).fillna(0)
A = Z[IS].T.values @ Z[IS].values + 1000 * np.eye(Z.shape[1])
w = np.linalg.solve(A, Z[IS].T.values @ (y[IS] - y[IS].mean()).values)
p_lin = Z.values @ w
report(p_lin, "线性+大盘")
print("线性权重(bp/σ):", dict(zip(X.columns, np.round(w * 1e4, 1))))

# 梯度提升树（浅树、强正则）；先在 2016-2019H1 训练，用 2019H2-2020 做早停验证
tr = IS & ~VAL
hgb = HistGradientBoostingRegressor(max_depth=3, learning_rate=0.05, max_iter=300, min_samples_leaf=2000,
                                    l2_regularization=1.0, random_state=0)
hgb.fit(X[tr], y[tr])
best, best_it = -1e9, 0
for i, pv in enumerate(hgb.staged_predict(X[VAL])):
    c = np.corrcoef(pv, y[VAL])[0, 1]
    if c > best:
        best, best_it = c, i + 1
print("早停迭代:", best_it, "验证相关:", round(best, 4))
hgb = HistGradientBoostingRegressor(max_depth=3, learning_rate=0.05, max_iter=best_it, min_samples_leaf=2000,
                                    l2_regularization=1.0, random_state=0).fit(X[IS], y[IS])
p_hgb = np.full(len(f), np.nan); p_hgb[ok.values] = hgb.predict(X[ok])
report(p_hgb, "GBM+大盘")

for nm, p in (("lin2", p_lin), ("gbm", p_hgb)):
    p = np.where(ok, p, np.nan)
    qs = np.nanquantile(p[IS.values], np.linspace(0, 1, 201))
    s = -np.interp(p, qs, np.linspace(-100, 100, 201)); s[np.isnan(p)] = np.nan
    f[f"score_{nm}"] = s
f[["code", "date", "score_lin2", "score_gbm"]].to_parquet("scores2.parquet")
json.dump({"cols": list(X.columns), "mu": mu.tolist(), "sd": sd.tolist(), "w": w.tolist(),
           "ymean": float(y[IS].mean()),
           "quantiles": np.nanquantile(np.where(ok, p_lin, np.nan)[IS.values], np.linspace(0, 1, 201)).tolist()},
          open("model_lin2.json", "w"))
