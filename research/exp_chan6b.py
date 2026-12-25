"""第六轮补充：“大盘在 60 日线下才做反T”稳不稳（事后稳健性检查，不能当作新的检验）。
换档界、换成信号当天收盘成交（接近用户按 14:30 预信号下单）、自选逐只看。"""
import pickle, sys
from pathlib import Path
import numpy as np
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
from engine2 import run_pairs_x  # noqa: E402

hi, oos, new, watch = pickle.load(open("/tmp/chan6.pkl", "rb"))
SEG = [("2016-19", hi, "2016-01-01", "2019-12-31"), ("2020-23", hi, "2020-01-01", "2023-12-31"), ("707 24-25", oos, "2024-01-02", "2025-12-31"), ("707 2026", oos, "2026-01-01", "2026-11-26"),
       ("新股票 2026", new, "2026-01-01", "2026-12-01"), ("自选 24-26", watch, "2024-01-02", "2026-11-26")]


def go(D, a, b, x, close):
    tot, yrs, mon, per = 0., 0., {}, {}
    for code, A in D.items():
        ii = np.flatnonzero((A["day"] >= max(a, A["first_ok"])) & (A["day"] <= b))
        if len(ii) < 40:
            continue
        st, en = int(ii[0]), int(ii[-1]) + 1; y = (en - st) / 242; yrs += y; n = len(A["c"])
        al = np.ones(n, bool) if x is None else (A["X"][:, 1] <= x)
        out = run_pairs_x(A["o"], A["c"], A["atr"], A["F"]["chan_v2"], A["can_sell"], A["can_buy"], A["stamp"], 40., -40., 2., 1.5, 15, np.ones(n, bool), al, st, en, close)
        I, R = out[IDX_I], out[IDX_R]; tot += R.sum(); per[code] = 25 * R.sum() / y
        for i, r in zip(I, R):
            m = A["day"][int(i)][:7]; mon[m] = mon.get(m, 0) + r
    return 25 * tot / yrs, {k: 25 * v / yrs for k, v in mon.items()}, per


# 返回值位置：按长度和类型认
A = next(iter(watch.values())); n = len(A["c"]); t = run_pairs_x(A["o"], A["c"], A["atr"], A["F"]["chan_v2"], A["can_sell"], A["can_buy"], A["stamp"], 40., -40., 2., 1.5, 15, np.ones(n, bool), np.ones(n, bool), 120, n, False)
IDX_I, IDX_R = 1, 3
assert np.issubdtype(t[1].dtype, np.integer) and np.issubdtype(t[3].dtype, np.floating), [z.dtype for z in t]
for close in (False, True):
    print("\n==", "信号当天收盘成交" if close else "次日开盘成交")
    for nm, D, a, b in SEG:
        r0, m0, p0 = go(D, a, b, None, close); s = f"{nm:10s} 不加 {r0:+.2f} |"
        for x in (-.03, -.02, -.006, 0., .02):
            r, m, p = go(D, a, b, x, close); d = np.array([m.get(k, 0) - m0.get(k, 0) for k in sorted(set(m) | set(m0))]); s += f" ≤{x:+.3f}: {r:+.2f}(t{d.mean() / d.std(ddof=1) * len(d) ** .5:+.2f})"
            if nm.startswith("自选") and x == -.006:
                q = p
        print(s)
    print("自选逐只（不加→加）", {k: f"{p0[k]:+.1f}→{q[k]:+.1f}" for k in p0})
