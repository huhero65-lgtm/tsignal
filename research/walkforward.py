"""滚动前推检验：每段只用之前的数据训练，测试下一段。比较 线性(个股特征) vs GBM(个股+大盘)。"""
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from engine import Data, backtest, summarize

f = pd.read_parquet("features.parquet")
import composite  # noqa: 复用 make_X（会重跑一次 v1 拟合）
X = composite.make_X(f)
m = pd.read_parquet("market.parquet")
X = X.join(f[["date"]].merge(m[["breadth", "mdev", "m_ret5", "m_ret20", "m_vol20"]], left_on="date",
                                right_index=True, how="left").drop(columns="date"))
X["rel_dev"] = X.dev20 - X.mdev
STOCK_COLS = [c for c in X.columns if c not in ("breadth", "mdev", "m_ret5", "m_ret20", "m_vol20", "rel_dev")]
y = f.f10.clip(-0.3, 0.3)
ok = (X.notna().all(axis=1) & y.notna()).to_numpy()
D = Data(f)
dates = f.date

folds = [("2016-01-01", "2017-12-31", "2018-01-02", "2018-12-28"),
         ("2016-01-01", "2018-12-31", "2019-01-02", "2019-12-31"),
         ("2016-01-01", "2019-12-31", "2020-01-02", "2020-12-31"),
         ("2016-01-01", "2020-12-31", "2021-01-04", "2023-12-29")]


def to_score(p, train_mask):
    qs = np.nanquantile(p[train_mask], np.linspace(0, 1, 201))
    s = -np.interp(p, qs, np.linspace(-100, 100, 201))
    s[np.isnan(p)] = 0
    return s


rows = []
for a, b, c, d in folds:
    # 训练标签用到 t+10，训练集末尾留 10 个交易日空档，避免标签泄露到测试期
    tr = ok & (dates >= a).to_numpy() & (dates <= pd.Timestamp(b) - pd.Timedelta(days=15)).to_numpy()
    preds = {}
    Xs = X[STOCK_COLS]
    mu, sd = Xs[tr].mean(), Xs[tr].std()
    Z = ((Xs - mu) / sd).fillna(0).to_numpy()
    w = np.linalg.solve(Z[tr].T @ Z[tr] + 1000 * np.eye(Z.shape[1]), Z[tr].T @ (y[tr] - y[tr].mean()).to_numpy())
    p = Z @ w; p[~ok] = np.nan
    preds["线性"] = to_score(p, tr)
    g = HistGradientBoostingRegressor(max_depth=3, learning_rate=0.05, max_iter=300, min_samples_leaf=2000,
                                      l2_regularization=1.0, random_state=0).fit(X[tr], y[tr])
    p = np.full(len(f), np.nan); p[ok] = g.predict(X[ok])
    preds["GBM"] = to_score(p, tr)
    for nm, sc in preds.items():
        for S, B in ((90, -20), (90, -60), (80, -60)):
            r = summarize(backtest(D, sc >= S, sc <= B, c, d, n_tr=1, tp_atr=2, max_days=40))
            rows.append({"测试期": f"{c[:4]}" + ("-23" if d[:4] == "2023" else ""), "模型": nm, "S/B": f"{S}/{B}",
                         "年化超额均值%": r["全部_年化超额均值%"], "中位%": r["中位数%"],
                         "大盘%": r["大盘_年化超额均值%"], "轮/年": r["每年轮数"]})
    print(pd.DataFrame(rows[-6:]).to_string(index=False), flush=True)

res = pd.DataFrame(rows)
res.to_csv("walkforward.csv", index=False)
print(res.pivot_table(index=["模型", "S/B"], columns="测试期", values="年化超额均值%"))
