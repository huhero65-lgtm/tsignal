"""量价 v2 稳健性检查（2026-12-22）：exp_others3 的 LightGBM 在 2024–26 真样本外明显好于线上。这里检查是不是碰巧：
1. 训练集再排除真样本外那 707 只（股票也完全分开），换两个随机种子各训练一次；
2. 正T / 反T 分开看，按年看；
3. 每只股票的分布（多少只为正）。

  python research/exp_others4.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
import exp_others2 as E  # noqa: E402
import exp_others3 as E3  # noqa: E402
import exp_chip as X  # noqa: E402
from engine2 import run_pairs, random_scores  # noqa: E402

log = E.log


def detail(stocks, a, b, sc, th, rng, reps=3):
    """返回 {正T: (年降成本, 对数/年), 反T: ..., 合计: ...} 和随机对照，及逐只（合计）。"""
    acc = {"正T": 0.0, "反T": 0.0}; nn = {"正T": 0, "反T": 0}; ra = {"正T": 0.0, "反T": 0.0}; yrs = 0.0; per = []
    for code, A in stocks.items():
        ii = np.flatnonzero((A["day"] >= max(a, A["first_ok"])) & (A["day"] <= b))
        if len(ii) < 40:
            continue
        st, en = int(ii[0]), int(ii[-1]) + 1
        k, _, _, r, _ = run_pairs(A["o"], A["c"], A["atr"], sc[code], A["can_sell"], A["can_buy"], A["stamp"],
                                  th[0], th[1], 2.0, 1.5, 15, True, True, st, en)
        y = (en - st) / 242
        for nm, kv in (("正T", -1), ("反T", 1)):
            acc[nm] += r[k == kv].sum(); nn[nm] += int((k == kv).sum())
        s = sc[code]; ph, pl = float((s >= th[0]).mean()), float((s <= th[1]).mean())
        rr_tot = 0.0
        for _ in range(reps):
            k2, _, _, r2, _ = run_pairs(A["o"], A["c"], A["atr"], random_scores(len(s), ph, pl, rng), A["can_sell"], A["can_buy"],
                                        A["stamp"], th[0], th[1], 2.0, 1.5, 15, True, True, st, en)
            for nm, kv in (("正T", -1), ("反T", 1)):
                ra[nm] += r2[k2 == kv].sum() / reps
            rr_tot += r2.sum() / reps
        per.append(0.25 * (r.sum() - rr_tot) / y * 100)
        yrs += y
    out = {nm: (round(0.25 * acc[nm] / yrs * 100, 2), round(0.25 * (acc[nm] - ra[nm]) / yrs * 100, 2), round(nn[nm] / yrs, 1)) for nm in acc}
    per = np.array(per)
    out["逐只比随机为正"] = f"{(per > 0).mean():.0%}（{len(per)} 只，中位数 {np.median(per):.2f}）"
    return out


def main():
    watch = X.watch_data()
    oos = E.oos_data()
    mk_codes = set()
    for k in ("科创创业", "主板"):
        pass
    import pickle  # noqa: F401
    # 全市场检验样本的代码（和 exp_others3 一样排除）
    d = pd.concat([pd.read_parquet(f"/home/claude/data/daily_{y}.parquet", columns=["code", "date"]) for y in range(2018, 2024)])
    cnt = d.groupby("code").date.count()
    codes = [c for c in cnt[cnt >= 900].index if c not in X.FLOAT]
    rng0 = np.random.default_rng(4)
    gem = [c for c in codes if c[:3] in ("688", "300", "301")]; main_ = [c for c in codes if c[:3] not in ("688", "300", "301")]
    mk_codes = set(rng0.choice(gem, min(300, len(gem)), replace=False)) | set(rng0.choice(main_, min(300, len(main_)), replace=False))
    del d
    exclude = set(watch) | mk_codes | set(oos)
    log("排除", len(exclude), "只（自选 + 全市场检验样本 + 真样本外 707 只）")
    f5 = {c: A for c, A in watch.items() if A["group"] == "first5"}
    n5 = {c: A for c, A in watch.items() if A["group"] == "new5"}
    for dd in (watch, oos):
        for A in dd.values():
            A["Fm"] = E.ml_features(A["F"]["g"])
    res = []
    for seed in (21, 22):
        P = E3.panel(exclude, n=1400, seed=seed)
        log(f"种子 {seed}：训练集 {len(P)} 行 {P.code.nunique()} 只")
        bst, feats, q = E3.fit(P, "y")
        del P
        for dd in (watch, oos):
            for A in dd.values():
                s = np.nan_to_num(E.to_score(bst.predict(A["Fm"][feats], num_iteration=bst.best_iteration), q)); s[:120] = 0
                A[f"s{seed}"] = s
        for nm, key in ((f"LightGBM 种子 {seed}", f"s{seed}"), ("线上量价", None), ("缠论 v2", "chan")):
            if key is None:
                so = {c: A["composite"] for c, A in oos.items()}; sw = {c: A["composite"] for c, A in watch.items()}
            elif key == "chan":
                so = {c: A["F"]["chan_v2"] for c, A in oos.items()}; sw = {c: A["F"]["chan_v2"] for c, A in watch.items()}
            else:
                so = {c: A[key] for c, A in oos.items()}; sw = {c: A[key] for c, A in watch.items()}
            if seed == 22 and key in (None, "chan"):
                continue
            for fq in E.FREQS:
                rng = np.random.default_rng(5)
                tho = X.thq(so, oos, "2022-06-01", "2023-12-29", *fq); th = X.thq(sw, f5, "2020-07-01", "2023-12-31", *fq)
                row = {"算法": nm, "频率": f"{int(fq[0] * 100)}%/{int(fq[1] * 100)}%"}
                for per, (a, b) in (("样本外24-26", ("2024-01-02", "2026-11-26")), ("2024", ("2024-01-02", "2024-12-31")),
                                    ("2025", ("2025-01-02", "2025-12-31")), ("2026", ("2026-01-05", "2026-11-26"))):
                    dt = detail(oos, a, b, so, tho, rng, reps=2 if per == "样本外24-26" else 1)
                    row[per + " 正T(原始/比随机/对数)"] = dt["正T"]; row[per + " 反T"] = dt["反T"]
                    if per == "样本外24-26":
                        row["逐只"] = dt["逐只比随机为正"]
                dt = detail(f5, "2024-01-02", "2026-11-26", sw, th, rng, 5)
                row["自选前5只 正T"] = dt["正T"]; row["自选前5只 反T"] = dt["反T"]
                dt = detail(n5, "2024-01-02", "2026-11-26", sw, th, rng, 5)
                row["后5只 正T"] = dt["正T"]; row["后5只 反T"] = dt["反T"]
                res.append(row)
                log(row)
    pd.DataFrame(res).to_csv(E.OUT / "others4_results.csv", index=False)


if __name__ == "__main__":
    main()
