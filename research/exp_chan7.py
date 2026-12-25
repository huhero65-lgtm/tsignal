"""缠论第七轮（2026-12-25）：给缠论信号加一层“这次值不值得做”的判断，以及按把握 / 波动调仓位。

跑之前写定：
- 缠论规则不动。样本 = 2016–2023 随机 1500 只票里每个缠论信号日，单独模拟这一笔（次日开盘进，2 / 1.5 ATR、15 天、反向信号出），标签 = 扣费后每轮收益（截到 ±15%）。
- 特征（信号日收盘已知，18 个）：第六轮的 12 个（去掉量价分：它在这段时间训练过），加大盘 20 日波动、大盘离 60 日高点、个股离 10 日线、离 60 日高点、60 日区间位置、近 5 日涨跌。
- 模型：岭回归、浅层 LightGBM，正T / 反T 各训一个。
- 用法：①只做预测 > 0 的；②只做预测 > 0.5% 的；③按预测分三档 0.5 / 1 / 1.5 倍仓；另加不用模型的 ④按波动反比调仓（0.5～1.5 倍）。
- 挑：2016–2023 留一年轮流预测（被留年份前后各空 30 天），按月比缠论的差，取 t 最大的一个。只有它参加采用判断，其余列出供参考。
- 检验：707 只 2024–25、2026；其他 4552 只 2026；自选 10 只 2024 起。采用标准：四组都不比缠论差，且 2024 年以后全市场合并（707 只 2024–25 接新股票 2026）按月 t ≥ 2。
  注意：2024 年以后的数据前两轮已经看过好几遍，过关也要先纸面跟踪。
  python research/exp_chan7.py
"""
import pickle
import sys
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd
from numba import njit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
import exp_chan5 as H  # noqa: E402
import exp_chan6 as G  # noqa: E402

COMM, SLIP = 0.00025, 0.0005
NAMES = G.FEATS[:12] + ["mkt_vol", "mkt_dd", "ma10", "dd60", "pos60", "r5"]


@njit(cache=False)
def single(o, c, atr, z, cs, cb, stamp, st, en):
    """每个信号日单独做一笔的净收益；做不成的为 nan。"""
    out = np.full(len(c), np.nan)
    for s in range(st, en - 1):
        k = -1 if z[s] >= 40 else (1 if z[s] <= -40 else 0)
        if k == 0 or atr[s] <= 0:
            continue
        i = s + 1
        while i < en and not (cs[i] if k == -1 else cb[i]):
            i += 1
        if i >= en:
            continue
        e = i; b = o[e]; j = e
        while j < en and not ((k * (c[j] - b) >= 2. * atr[s]) or (k * (c[j] - b) <= -1.5 * atr[s]) or j - s >= 15 or (z[j] >= 40 if k == 1 else z[j] <= -40)):
            j += 1
        j += 1
        while j < en and not (cb[j] if k == -1 else cs[j]):
            j += 1
        if j >= en:
            continue
        if k == -1:
            p = b * (1 - SLIP); out[s] = (p * (1 - COMM - stamp[e]) - o[j] * (1 + SLIP) * (1 + COMM)) / p
        else:
            p = b * (1 + SLIP); out[s] = (o[j] * (1 - SLIP) * (1 - COMM - stamp[j]) - p * (1 + COMM)) / p
    return out


def feats(D):
    for A in D.values():
        c = pd.Series(A["c"]); m = pd.Series(A["mret"]); hi, lo = c.rolling(60).max(), c.rolling(60).min()
        A["Z"] = np.column_stack([A["X"][:, :12], m.pct_change(fill_method=None).rolling(20).std(), m / m.rolling(60).max() - 1, c / c.rolling(10).mean() - 1, c / hi - 1, (c - lo) / (hi - lo), c.pct_change(5)]).astype(np.float32)
    return D


class Ridge_:
    def fit(self, X, y, w):
        self.lo, self.hi = np.nanquantile(X, [.01, .99], axis=0); Z = self._c(X, True); self.b0 = np.average(y, weights=w)
        self.b = np.linalg.solve((Z * w[:, None]).T @ Z + .05 * w.sum() * np.eye(Z.shape[1]), (Z * w[:, None]).T @ (y - self.b0)); return self

    def _c(self, X, fit=False):
        X = np.clip(X, self.lo, self.hi)
        if fit:
            self.mu, self.sd = np.nanmean(X, 0), np.nanstd(X, 0) + 1e-9
        return np.nan_to_num((X - self.mu) / self.sd)

    def predict(self, X):
        return self.b0 + self._c(X) @ self.b


class Lgb_:
    def fit(self, X, y, w):
        self.m = lgb.train(dict(objective="regression", learning_rate=.03, num_leaves=8, max_depth=3, min_data_in_leaf=2000, feature_fraction=.6, bagging_fraction=.7, bagging_freq=1, lambda_l2=50, verbose=-1, seed=7, num_threads=2), lgb.Dataset(X, y, weight=w), 150); return self

    def predict(self, X):
        return self.m.predict(X)


def samples(D):
    P = []
    for code, A in D.items():
        ii = np.flatnonzero((A["day"] >= max("2016-01-01", A["first_ok"])) & (A["day"] <= "2023-12-31"))
        if len(ii) < 60:
            continue
        z = A["F"]["chan_v2"]; r = single(A["o"], A["c"], A["atr"], z, A["can_sell"], A["can_buy"], A["stamp"], int(ii[0]), int(ii[-1]) + 1); q = np.flatnonzero(np.isfinite(r))
        P.append((A["day"][q].astype("datetime64[D]").astype(int), np.where(z[q] >= 40, -1, 1), np.clip(r[q], -.15, .15), A["Z"][q]))
    return [np.concatenate([p[i] for p in P]) for i in range(4)]


def fit(kind, d, k, y, Z, mask):
    out = {}
    for s in (-1, 1):
        q = mask & (k == s); _, inv, cnt = np.unique(d[q], return_inverse=True, return_counts=True); w = 1 / np.sqrt(cnt[inv]); w /= w.mean()   # 同一天信号扎堆时降权
        m = kind().fit(Z[q], y[q], w); p = m.predict(Z[q]); out[s] = (m, np.quantile(p, [1 / 3, 2 / 3]))
    return out


def play(D, a, b, mode, models):
    """models(year) → {-1: (模型, 三分位), 1: …}。返回 (年降成本, 逐月, 对/年)。"""
    tot, yrs, n, mon = 0., 0., 0, {}
    for A in D.values():
        ii = np.flatnonzero((A["day"] >= max(a, A["first_ok"])) & (A["day"] <= b))
        if len(ii) < 40:
            continue
        st, en = int(ii[0]), int(ii[-1]) + 1; yrs += (en - st) / 242; z = A["F"]["chan_v2"]; S, B = z >= 40, z <= -40; size = np.ones(len(z)); s, bb = S, B
        if mode == "vol":
            size = np.clip(.035 / np.maximum(A["atr"] / A["c"], 1e-4), .5, 1.5)
        elif mode != "base":
            s, bb = S.copy(), B.copy(); yy = np.array([int(x[:4]) for x in A["day"]])
            for y in np.unique(yy[st:en]):
                M = models(y)
                for side, arr in ((-1, s), (1, bb)):
                    q = np.flatnonzero((yy == y) & arr)
                    if len(q):
                        p = M[side][0].predict(A["Z"][q])
                        if mode == "size":
                            size[q] = np.array([.5, 1., 1.5])[np.searchsorted(M[side][1], p)]
                        else:
                            arr[q] = p > (0 if mode == "gate0" else .005)
        K, I, J, R = H.run(A["o"], A["c"], A["atr"], s, bb, B, S, A["can_sell"], A["can_buy"], A["stamp"], 2., 1.5, 15, st, en); R = R * size[I - 1]; tot += R.sum(); n += len(R)
        for i, r in zip(I, R):
            m = A["day"][i][:7]; mon[m] = mon.get(m, 0) + r
    return 25 * tot / yrs, {k: 25 * v / yrs for k, v in mon.items()}, n / yrs


def tt(m, m0):
    d = np.array([m.get(k, 0) - m0.get(k, 0) for k in sorted(set(m) | set(m0))]); return d.mean() / d.std(ddof=1) * len(d) ** .5


def main():
    _, oos, new, watch = pickle.load(open("/tmp/chan6.pkl", "rb")); f = Path("/tmp/chan7h.pkl")
    if f.exists():
        hi = pickle.load(open(f, "rb"))
    else:
        hi = G.attach(G.hist(1500, 77)); pickle.dump(hi, open(f, "wb"))
    for D in (hi, oos, new, watch):
        feats(D)
    d, k, y, Z = samples(hi); yr = d.astype("datetime64[D]").astype("datetime64[Y]").astype(int) + 1970; print("信号样本", len(y), "正T", (k == -1).sum(), "反T", (k == 1).sum(), flush=True)
    CV, FULL = {}, {}
    for nm, kind in (("岭回归", Ridge_), ("LightGBM", Lgb_)):
        for Y in range(2016, 2024):
            a, b = (np.datetime64(f"{Y}-01-01").astype("datetime64[D]").astype(int) - 30, np.datetime64(f"{Y + 1}-01-01").astype("datetime64[D]").astype(int) + 30); CV[nm, Y] = fit(kind, d, k, y, Z, (d < a) | (d > b))
        FULL[nm] = fit(kind, d, k, y, Z, np.ones(len(y), bool))
    for s, lab in ((-1, "正T"), (1, "反T")):
        q = np.argsort(-np.abs(FULL["岭回归"][s][0].b)); print(lab, "岭回归系数(%)", " ".join(f"{NAMES[i]}{FULL['岭回归'][s][0].b[i] * 100:+.2f}" for i in q[:8]))
        g = FULL["LightGBM"][s][0].m.feature_importance("gain"); print(lab, "LGB 重要性", " ".join(f"{NAMES[i]}{g[i] / g.sum() * 100:.0f}" for i in np.argsort(-g)[:8]))
    modes = [("按波动调仓", "vol", None)] + [(f"{nm} {lab}", m, nm) for nm in ("岭回归", "LightGBM") for lab, m in (("预测>0", "gate0"), ("预测>0.5%", "gate5"), ("分档仓位", "size"))]
    SEG = [("训练期留一年", hi, "2016-01-01", "2023-12-31"), ("707 24-25", oos, "2024-01-02", "2025-12-31"), ("707 2026", oos, "2026-01-01", "2026-11-26"), ("新股票 2026", new, "2026-01-01", "2026-12-01"), ("自选 24-26", watch, "2024-01-02", "2026-11-26")]
    base = {s[0]: play(*s[1:], "base", None) for s in SEG}; print("\n缠论（线上）", " | ".join(f"{n} {v[0]:+.2f}（{v[2]:.1f} 对/年）" for n, v in base.items()), flush=True)
    res = {}
    for lab, m, nm in modes:
        r = {s[0]: play(*s[1:], m, (lambda Y, nm=nm, cv=(i == 0): CV[nm, int(Y)] if cv else FULL[nm])) for i, s in enumerate(SEG)}
        t = {n: tt(r[n][1], base[n][1]) for n in r}
        J, J0 = {**r["707 24-25"][1], **r["新股票 2026"][1]}, {**base["707 24-25"][1], **base["新股票 2026"][1]}; res[lab] = t["训练期留一年"]
        print(f"{lab:14s}", " | ".join(f"{n} {v[0]:+.2f}(t{t[n]:+.1f}, {v[2]:.1f})" for n, v in r.items()), f"| 2024后合并 t{tt(J, J0):+.2f}", flush=True)
    print("\n按训练期挑中：", max(res, key=res.get))


if __name__ == "__main__":
    main()
