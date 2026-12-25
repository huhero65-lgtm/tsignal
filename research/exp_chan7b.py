"""第七轮中选方案（岭回归 分档仓位）的核对，事后做，不改方案：
仓位是否变大、各档每轮收益、逐年、信号当天收盘成交、大盘特征换成另一批股票算的、自选逐只、最大回撤。"""
import pickle, sys
from pathlib import Path
import numpy as np, pandas as pd
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
import exp_chan7 as S7  # noqa: E402
from engine2 import run_pairs_x  # noqa: E402

_, oos, new, watch = pickle.load(open("/tmp/chan6.pkl", "rb")); hi = pickle.load(open("/tmp/chan7h.pkl", "rb"))
for D in (hi, oos, new, watch):
    S7.feats(D)
d, k, y, Z = S7.samples(hi); M = S7.fit(S7.Ridge_, d, k, y, Z, np.ones(len(y), bool))
pickle.dump({s: dict(lo=m.lo, hi=m.hi, mu=m.mu, sd=m.sd, b=m.b, b0=m.b0, cut=c) for s, (m, c) in M.items()}, open("/tmp/chan7_model.pkl", "wb"))
MC = [0, 1, 2, 3, 4, 12, 13]                                           # 只和大盘有关的列


def mk(D):
    out = {}
    for A in D.values():
        for q, x in zip(A["day"], A["Z"][:, MC]):
            if q not in out or np.isfinite(x).sum() > np.isfinite(out[q]).sum():
                out[q] = x
    return out


def rounds(D, a, b, close, swap=None):
    out, yrs = [], 0.
    for code, A in D.items():
        ii = np.flatnonzero((A["day"] >= max(a, A["first_ok"])) & (A["day"] <= b))
        if len(ii) < 40:
            continue
        st, en = int(ii[0]), int(ii[-1]) + 1; yrs += (en - st) / 242; n = len(A["c"]); z = A["F"]["chan_v2"]; X = A["Z"]
        if swap:
            X = X.copy(); r20 = X[:, 5].copy(); X[:, MC] = np.array([swap.get(q, [np.nan] * 7) for q in A["day"]]); X[:, 7] = r20 - X[:, 3]
        r = run_pairs_x(A["o"], A["c"], A["atr"], z, A["can_sell"], A["can_buy"], A["stamp"], 40., -40., 2., 1.5, 15, np.ones(n, bool), np.ones(n, bool), st, en, close); K, I, J, R = r[:4]
        for kk, i, j, x in zip(K, I, J, R):
            g = i if close else i - 1; p = M[int(kk)][0].predict(X[g:g + 1])[0]; out.append((code, A["day"][i], A["day"][j], kk, x, int(np.searchsorted(M[int(kk)][1], p))))
    return pd.DataFrame(out, columns=["code", "d", "d2", "k", "r", "g"]), yrs


SZ = np.array([.5, 1., 1.5])
def line(nm, t, y):
    w = SZ[t.g]; m = t.d.str[:7]; a, b = t.r.groupby(m).sum(), (t.r * w).groupby(m).sum(); q = b - w.mean() * a
    eq = (t.r * w).sum() / w.mean() * 25 / y
    lay = " ".join(f"{lab}[" + " ".join(f"{t.r[(t.k == kk) & (t.g == g)].mean() * 100:+.2f}×{((t.k == kk) & (t.g == g)).sum()}" for g in range(3)) + "]" for kk, lab in ((-1, "正T"), (1, "反T")))
    dd = lambda s: (s.cumsum() - s.cumsum().cummax()).min() * 25 / y
    print(f"{nm:14s} {25 * t.r.sum() / y:+.2f}→{25 * (t.r * w).sum() / y:+.2f}；平均仓位 {w.mean():.2f}，同样总仓位 {eq:+.2f}（t{q.mean() / q.std() * len(q) ** .5:+.1f}）；月累计回撤 {dd(a):.1f}→{dd(b):.1f} | 弱中强 {lay}")


SEG = [("707 24-25", oos, "2024-01-02", "2025-12-31"), ("707 2026", oos, "2026-01-01", "2026-11-26"), ("新股票 2026", new, "2026-01-01", "2026-12-01"), ("自选 24-26", watch, "2024-01-02", "2026-11-26")]
mo, mn = mk(oos), mk(new)
for close in (False, True):
    print("\n==", "信号当天收盘成交" if close else "次日开盘成交")
    for nm, D, a, b in SEG:
        t, y = rounds(D, a, b, close); line(nm, t, y)
        if D is watch:
            t["w"] = SZ[t.g]; t["rw"] = t.r * t.w; ny = {c: ((watch[c]["day"] >= max(a, watch[c]["first_ok"])) & (watch[c]["day"] <= b)).sum() / 242 for c in t.code.unique()}
            print("  逐只", " ".join(f"{c[:6]} {25 * g.r.sum() / ny[c]:+.1f}→{25 * g.rw.sum() / ny[c]:+.1f}" for c, g in t.groupby("code"))); print("  逐年", " ".join(f"{q} {2.5 * g.r.sum():+.1f}→{2.5 * g.rw.sum():+.1f}" for q, g in t.groupby(t.d.str[:4])))
print("\n== 大盘特征换成另一批股票算（次日开盘）")
line("707 2026", *rounds(oos, "2026-01-01", "2026-11-26", False, mn)); line("新股票 2026", *rounds(new, "2026-01-01", "2026-11-26", False, mo))
