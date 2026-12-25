"""缠论第五轮（2026-12-25 用户：缠论再研究，看能不能继续优化）。

前四轮把分数本身、阈值、出场、过滤都试遍了，都没有更好；没试过的是和 2026-12-22 才做出来的量价 v2（LightGBM）配合
（4.8 试的是旧的线性量价分）。跑之前写定：
- 缠论 ±40、量价 v2 88/−60、止盈 2 / 止损 1.5 倍 ATR、15 天都不动。只改怎么配合：
  过滤 a：缠论卖要量价 ≥ a、缠论买要量价 ≤ −a（a = −30 / 0 / 30 / 60；−30 = 只否决明显相反的）；
  只过滤买 / 只过滤卖（a = 0、30）；
  平仓：缠论开仓，量价到另一端（≥ 88 / ≤ −60，或 ≥ 60 / ≤ −60、≥ 30 / ≤ −30）也平；
  合并：两个里有一个出信号就做；加权：缠论 × w + 量价 × (1−w)，w = 0.3 / 0.5 / 0.7，阈值按 2022-06~2023-12 取和缠论同样多的比例。
- 挑：707 只，2024-01 ~ 2025-12。检验：同 707 只 2026 年；全市场其他股票（没进过任何训练后的挑选）2026 年；自选 10 只 2024 年以后。
- 指标：每只每年降成本（机动仓 25%，含佣金万 2.5、印花税、滑点单边 0.05%）、每轮平均、胜率；和缠论比的差按月算 t。
- 采用标准：挑选期比缠论好；2026 年两组都比缠论好，且新股票那组按月 t ≥ 2；自选不变差。
  python research/exp_chan5.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from numba import njit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
import exp_chip as X  # noqa: E402
import exp_others2 as E  # noqa: E402
from engine2 import run_pairs  # noqa: E402

COMM, SLIP = 0.00025, 0.0005


@njit(cache=False)
def run(o, c, atr, os_, ob_, xs_, xb_, can_sell, can_buy, stamp, tp, sl, maxd, st, en):
    """engine2.run_pairs 的开平仓分开版：os_/ob_ 开正T / 反T，xs_/xb_ 平正T / 反T（分数类理由）。"""
    n = len(c); K = np.zeros(n, np.int64); I = np.zeros(n, np.int64); J = np.zeros(n, np.int64); R = np.zeros(n); k = 0
    state = pend = 0; px0 = base = a0 = 0.0; ei = si = 0
    for i in range(st, en):
        if pend == -1 and can_sell[i]:
            px0 = o[i] * (1 - SLIP); base = o[i]; ei = i; state = -1; pend = 0
        elif pend == 1 and can_buy[i]:
            px0 = o[i] * (1 + SLIP); base = o[i]; ei = i; state = 1; pend = 0
        elif pend == -2 and can_buy[i]:
            R[k] = (px0 * (1 - COMM - stamp[ei]) - o[i] * (1 + SLIP) * (1 + COMM)) / px0; K[k] = -1; I[k] = ei; J[k] = i; k += 1; state = pend = 0
        elif pend == 2 and can_sell[i]:
            R[k] = (o[i] * (1 - SLIP) * (1 - COMM - stamp[i]) - px0 * (1 + COMM)) / px0; K[k] = 1; I[k] = ei; J[k] = i; k += 1; state = pend = 0
        if pend != 0 or i == en - 1:
            continue
        if state == 0:
            if os_[i] and atr[i] > 0:
                pend = -1; a0 = atr[i]; si = i
            elif ob_[i] and atr[i] > 0:
                pend = 1; a0 = atr[i]; si = i
        elif state == -1:
            if xs_[i] or c[i] <= base - tp * a0 or c[i] >= base + sl * a0 or i - si >= maxd:
                pend = -2
        elif xb_[i] or c[i] >= base + tp * a0 or c[i] <= base - sl * a0 or i - si >= maxd:
            pend = 2
    return K[:k], I[:k], J[:k], R[:k]


def variants(ch, vp, th):
    S, B, vs, vb = ch >= 40, ch <= -40, vp >= 88, vp <= -60
    V = {"缠论（线上）": (S, B, B, S), "量价 v2 单独": (vs, vb, vb, vs)}
    for a in (-30, 0, 30, 60):
        s, b = S & (vp >= a), B & (vp <= -a); V[f"过滤 {a}"] = (s, b, B, S)
    for a in (0, 30):
        V[f"只过滤买 {a}"] = (S, B & (vp <= -a), B, S); V[f"只过滤卖 {a}"] = (S & (vp >= a), B, B, S)
    for u, d in ((88, 60), (60, 60), (30, 30)):
        V[f"量价平仓 {u}/{d}"] = (S, B, B | (vp <= -d), S | (vp >= u))
        V[f"过滤 0 + 量价平仓 {u}/{d}"] = (S & (vp >= 0), B & (vp <= 0), B | (vp <= -d), S | (vp >= u))
    V["合并"] = (S | vs, B | vb, B | vb, S | vs)
    for w in (.3, .5, .7):
        z = w * ch + (1 - w) * vp; hi, lo = th[w]; V[f"加权 {w}"] = (z >= hi, z <= lo, z <= lo, z >= hi)
    return V


def fresh(exclude):
    """全市场其他股票，2025-07 ~ 2026-12-01（前复权，前 120 天当预热）。"""
    b = pd.read_parquet("/tmp/fxp/fx/bars.parquet"); b["code"] = b.symbol.str[:6]; b = b[~b.symbol.str.endswith(".BJ") & ~b.code.isin(exclude)]
    try:
        nm = pd.read_parquet("/tmp/fxp/fx/names.parquet")
        b = b[~b.symbol.isin(set(nm[nm.name.str.contains("ST|退")].symbol))]
    except Exception:      # noqa: BLE001
        pass
    out = {}
    for code, g in b.sort_values(["symbol", "date"]).groupby("code"):
        g = g[(g.vol > 0) & (g.close > 0)].reset_index(drop=True)
        if len(g) < 250 or g.amt.tail(200).mean() < 5e7:
            continue
        bars = g[["date", "open", "high", "low", "close"]].astype({k: float for k in ("open", "high", "low", "close")}); bars["amount"] = g.amt.astype(float)
        f = E.C.base_features(bars); pct = .2 if code[:3] in ("688", "300", "301") else .1; ro = g.open / g.close.shift(1) - 1; day = g.date.astype(str).to_numpy()
        out[code] = {"o": bars.open.to_numpy(), "c": bars.close.to_numpy(), "atr": f.atr.fillna(0).to_numpy(float), "can_sell": ~(ro <= -pct + .003).to_numpy(), "can_buy": ~(ro >= pct - .003).to_numpy(),
                     "stamp": np.full(len(g), .0005), "day": day, "first_ok": day[120], "F": {"chan_v2": pd.Series(E.C.score_chan(f)).fillna(0).to_numpy()},
                     "composite": pd.Series(E.C.score_composite(f)).fillna(0).to_numpy()}
    return out


def evaluate(D, a, b, th):
    acc, yrs = {}, 0.0
    for code, A in D.items():
        ii = np.flatnonzero((A["day"] >= max(a, A["first_ok"])) & (A["day"] <= b))
        if len(ii) < 40:
            continue
        st, en = int(ii[0]), int(ii[-1]) + 1; yrs += (en - st) / 242
        for nm, (s, bb, xs, xb) in variants(A["F"]["chan_v2"], A["composite"], th).items():
            K, I, J, R = run(A["o"], A["c"], A["atr"], s, bb, xs, xb, A["can_sell"], A["can_buy"], A["stamp"], 2., 1.5, 15, st, en)
            acc.setdefault(nm, []).append((np.array([d[:7] for d in A["day"][I]]), K, R))
    out = {}; mon = {}
    for nm, v in acc.items():
        m, K, R = (np.concatenate([x[i] for x in v]) for i in range(3)); mon[nm] = pd.Series(R).groupby(m).sum() * 25 / yrs
        out[nm] = {"年降成本": .25 * R.sum() / yrs * 100, "对/年": len(R) / yrs, "每轮%": R.mean() * 100, "胜率": (R > 0).mean() * 100, "正T每轮": R[K == -1].mean() * 100, "反T每轮": R[K == 1].mean() * 100}
    base = mon["缠论（线上）"]
    for nm in out:
        d = mon[nm].reindex(base.index.union(mon[nm].index)).fillna(0) - base.reindex(base.index.union(mon[nm].index)).fillna(0)
        out[nm]["差t"] = d.mean() / (d.std() / len(d) ** .5) if d.std() > 0 else 0.0; out[nm]["差>0月"] = f"{int((d > 0).sum())}/{len(d)}"
    return pd.DataFrame(out).T, yrs


def main():
    pd.set_option("display.width", 220, "display.unicode.east_asian_width", True, "display.float_format", lambda x: f"{x:.2f}")
    oos, watch = E.oos_data(), X.watch_data()
    A = next(iter(oos.values())); z = A["F"]["chan_v2"]; n = len(z)      # 核对引擎和线上研究引擎一致
    r1 = run(A["o"], A["c"], A["atr"], z >= 40, z <= -40, z <= -40, z >= 40, A["can_sell"], A["can_buy"], A["stamp"], 2., 1.5, 15, 120, n)
    r2 = run_pairs(A["o"], A["c"], A["atr"], z, A["can_sell"], A["can_buy"], A["stamp"], 40., -40., 2., 1.5, 15, True, True, 120, n)
    assert len(r1[3]) == len(r2[3]) and np.allclose(r1[3], r2[3]); print("引擎核对一致", len(r1[3]))
    ch = np.concatenate([x["F"]["chan_v2"][(x["day"] >= x["first_ok"]) & (x["day"] <= "2023-12-29")] for x in oos.values()])
    vp = np.concatenate([x["composite"][(x["day"] >= x["first_ok"]) & (x["day"] <= "2023-12-29")] for x in oos.values()])
    th = {w: (np.quantile(w * ch + (1 - w) * vp, 1 - (ch >= 40).mean()), np.quantile(w * ch + (1 - w) * vp, (ch <= -40).mean())) for w in (.3, .5, .7)}; print("加权阈值", th)
    new = fresh(set(oos) | set(watch)); print("新股票", len(new), next(iter(new.values()))["day"][[0, 120, -1]])
    for nm, D, a, b in (("挑选 707只 2024-25", oos, "2024-01-02", "2025-12-31"), ("707只 2026", oos, "2026-01-01", "2026-11-26"), ("新股票 2026", new, "2026-01-01", "2026-12-01"),
                        ("自选10只 2024-26", watch, "2024-01-02", "2026-11-26")):
        t, y = evaluate(D, a, b, th); t.to_csv(ROOT / f"research/results/chan5_{nm.split()[0]}_{nm.split()[-1]}.csv"); print(f"\n== {nm}（{y:.0f} 只·年）\n", t.to_string())


if __name__ == "__main__":
    main()
