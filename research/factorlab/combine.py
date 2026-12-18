"""合成与组合回测（每周一次：只在存下来的那些天——2016 年起每 5 个交易日——算）。

合成：
- 等权：入选因子按样本内方向，排名 − 0.5 相加
- LightGBM（复刻 Qlib 的 Alpha158 + LightGBM 基线）：特征 = 截面排名，标签 = 未来 5 日收益的截面排名；
  2016–2020 训练、2021 验证（提前停止）、2022 起样本外。另做两版：全部因子、入选因子
评估：5 日 RankIC、10 组、两种用法（扣费用）：
- 选股：每周买分数最高的 50 只（剔掉成交额最低 30%；也看不剔的），下一个开盘买、下一次调仓开盘卖，留在前 75 名的不换
- 避雷：股票池等权，只剔掉分数最低 20%
费用：买 佣金万 2.5 + 冲击 0.1%；卖 佣金 + 印花税（2023-08-28 前 0.1%、后 0.05%）+ 冲击 0.1%
"""
import numpy as np
import pandas as pd

from .data import IS_END, OOS_START, START

COST_BUY, SELL0, SELL1, SLIP = 0.00025, 0.00125, 0.00075, 0.001


def sell_cost(d):
    return SELL0 if d < "2023-08-28" else SELL1


class Book:
    """存下来的那些天（rows）的数据视图。"""

    def __init__(self, P, E, rows):
        self.P, self.E, self.rows = P, E, rows
        self.dates = P.dates[rows]
        self.M = E.M[rows]
        self.y5 = P.y(5)[rows]
        self.yr5 = E.yr[5][rows]
        self.ye5 = E.ye5[rows]
        amt20 = pd.DataFrame(P.amt).rolling(20, min_periods=10).mean().to_numpy()[rows]
        lim = np.nanquantile(np.where(self.M, amt20, np.nan), 0.3, axis=1)
        self.liquid = self.M & (amt20 >= lim[:, None])
        mc = np.exp(P.size[rows])
        self.mcap = np.where(np.isfinite(mc), mc, np.nan)
        self.is_ = (self.dates >= START) & (self.dates <= IS_END)
        self.oos = self.dates >= OOS_START

    def ic(self, score):
        fr = self.rank(score)
        ic = self.E.row_corr(fr, self.yr5)
        out = {}
        for pn, m in (("样本内", self.is_), ("样本外", self.oos)):
            x = ic[m & np.isfinite(ic)]
            out[f"IC5_{pn}"] = x.mean()
            out[f"t5_{pn}"] = x.mean() / x.std(ddof=1) * np.sqrt(len(x))
        g = np.minimum(np.floor(np.nan_to_num(fr) * 10), 9)
        for pn, m in (("样本内", self.is_), ("样本外", self.oos)):
            for i in range(10):
                sel = (g == i) & np.isfinite(fr) & np.isfinite(self.ye5)
                v = np.where(sel, self.ye5, 0).sum(axis=1) / np.maximum(sel.sum(axis=1), 1)
                out[f"组{i + 1}_{pn}"] = np.nanmean(np.where(sel.sum(axis=1) >= 10, v, np.nan)[m])
        return out

    def rank(self, score):
        s = np.where(self.M & np.isfinite(score), score, np.nan)
        return pd.DataFrame(s).rank(axis=1, pct=True).to_numpy()

    def portfolios(self, score, N=50):
        """返回每期记录：选股（剔流动性最差 30% / 不剔）、避雷、对照。"""
        P, rows = self.P, self.rows
        o = P.open
        o_b = pd.DataFrame(o).bfill().to_numpy()
        upo = P.upo
        recs = []
        held = {"liq": np.array([], int), "all": np.array([], int)}
        prev_w = None
        for i in range(len(rows) - 1):
            t, t2 = rows[i], rows[i + 1]
            ti, to_ = t + 1, t2 + 1
            if to_ >= P.T:
                break
            base = self.M[i] & np.isfinite(o[ti]) & ~upo[ti]
            rb = np.clip(o_b[to_] / o[ti] - 1, -0.8, 3.0)
            ok = base & np.isfinite(rb)
            ew = np.nanmean(np.where(ok, rb, np.nan))
            rec = {"date": P.dates[ti], "ew": ew}
            w = np.where(ok & np.isfinite(self.mcap[i]), self.mcap[i], 0)
            rec["cw"] = (np.where(w > 0, rb, 0) * w).sum() / max(w.sum(), 1)
            sc = score[i]
            sc_ok = ok & np.isfinite(sc)
            sc_cost = sell_cost(P.dates[ti])
            for key, uni in (("liq", self.liquid[i]), ("all", self.M[i])):
                idx = np.where(sc_ok & uni)[0]
                if len(idx) < 2 * N:
                    rec[f"top_{key}"] = np.nan
                    continue
                order = idx[np.argsort(-sc[idx])]
                keep = np.intersect1d(held[key], order[:int(N * 1.5)])
                new = np.concatenate([keep, np.setdiff1d(order[:N], keep)])[:N]
                turn = 1.0 if not len(held[key]) else len(np.setdiff1d(new, held[key])) / N
                held[key] = new
                rec[f"top_{key}"] = np.nanmean(rb[new]) - turn * (COST_BUY + SLIP + sc_cost + SLIP)
                rec[f"turn_{key}"] = turn
            idx = np.where(sc_ok)[0]
            if len(idx) > 500:
                cut = np.quantile(sc[idx], 0.2)
                inc = idx[sc[idx] > cut]
                wv = np.zeros(P.N)
                wv[inc] = 1 / len(inc)
                turn = 0.5 * np.abs(wv - prev_w).sum() if prev_w is not None else 0.0
                prev_w = wv
                rec["avoid"] = rb[inc].mean() - turn * (COST_BUY + SLIP + sc_cost + SLIP)
                rec["avoid_turn"] = turn
                bot = idx[sc[idx] <= np.quantile(sc[idx], 0.1)]
                rec["bottom10"] = rb[bot].mean()
            recs.append(rec)
        return pd.DataFrame(recs)


def summarize(df):
    per = 242 / 5
    out = {}
    for pn, lo, hi in (("样本内", START, IS_END), ("样本外", OOS_START, "2099")):
        x = df[(df.date >= lo) & (df.date <= hi)]
        if not len(x):
            continue
        yrs = len(x) / per

        def ann(s):
            s = s.dropna()
            return (1 + s).prod() ** (per / max(len(s), 1)) - 1
        out[f"等权_{pn}"] = ann(x.ew)
        out[f"市值加权_{pn}"] = ann(x.cw)
        for k, name in (("top_liq", "选股50(剔流动性差)"), ("top_all", "选股50(全部)"), ("avoid", "避雷(剔最低20%)"), ("bottom10", "最低10%")):
            if k in x:
                a = ann(x[k])
                out[f"{name}_{pn}"] = a
                out[f"{name}超额_{pn}"] = a - out[f"等权_{pn}"]
                ex = (x[k] - x.ew).dropna()
                if k != "bottom10":
                    out[f"{name}信息比_{pn}"] = ex.mean() / ex.std() * np.sqrt(per) if ex.std() > 0 else np.nan
                    nav = (1 + x[k].fillna(0)).cumprod()
                    out[f"{name}回撤_{pn}"] = (nav / nav.cummax() - 1).min()
        out[f"年数_{pn}"] = yrs
    return out


def yearly(df):
    d = df.copy()
    d["year"] = d.date.str[:4]
    g = d.groupby("year")
    f = lambda s: (1 + s.dropna()).prod() - 1  # noqa: E731
    return pd.DataFrame({"股票池等权": g.ew.apply(f), "市值加权": g.cw.apply(f), "选股50(剔流动性差)": g.top_liq.apply(f),
                         "避雷(剔最低20%)": g.avoid.apply(f), "最低10%": g.bottom10.apply(f)})


def equal_weight(load, names, signs):
    s, n = None, None
    for k in names:
        x = (load(k).astype(np.float64) - 0.5) * signs[k]
        if s is None:
            s, n = np.zeros_like(x), np.zeros_like(x)
        m = np.isfinite(x)
        s += np.where(m, x, 0)
        n += m
    s[n < len(names) / 2] = np.nan
    return s


def lgbm(load, names, B, log=print):
    """训练 2016–2020、验证 2021、预测全部（样本内的预测是拟合过的，只看样本外）。"""
    import lightgbm as lgb
    d = B.dates
    tr = (d >= START) & (d <= "2020-12-31")
    va = (d >= "2021-01-01") & (d <= IS_END)
    y = B.yr5
    mask = B.M & np.isfinite(y)

    def mat(sel):
        m = mask & sel[:, None]
        X = np.empty((int(m.sum()), len(names)), dtype=np.float32)
        for j, k in enumerate(names):
            X[:, j] = load(k)[m]
        return X, y[m].astype(np.float32)
    Xtr, ytr = mat(tr)
    Xva, yva = mat(va)
    log(f"    训练 {Xtr.shape}，验证 {Xva.shape}")
    params = {"objective": "regression", "learning_rate": 0.05, "num_leaves": 210, "max_depth": 8, "min_data_in_leaf": 500,
              "colsample_bytree": 0.8879, "subsample": 0.8789, "subsample_freq": 1, "lambda_l1": 205.7, "lambda_l2": 580.98,
              "num_threads": 2, "verbose": -1, "seed": 7}
    dtr = lgb.Dataset(Xtr, ytr, free_raw_data=True)
    dva = lgb.Dataset(Xva, yva, reference=dtr, free_raw_data=True)
    m = lgb.train(params, dtr, num_boost_round=1000, valid_sets=[dva], callbacks=[lgb.early_stopping(50, verbose=False)])
    del Xtr, Xva, dtr, dva
    log(f"    最佳轮数 {m.best_iteration}")
    score = np.full(y.shape, np.nan)
    for yr in sorted(set(x[:4] for x in d)):
        sel = np.array([x[:4] == yr for x in d])
        mm = B.M & sel[:, None]
        X = np.empty((int(mm.sum()), len(names)), dtype=np.float32)
        for j, k in enumerate(names):
            X[:, j] = load(k)[mm]
        score[mm] = m.predict(X, num_iteration=m.best_iteration)
    imp = pd.Series(m.feature_importance("gain"), index=names).sort_values(ascending=False)
    return score, imp
