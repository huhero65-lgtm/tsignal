"""新筹码分（区间位置 / 偏离平均成本各半）与新回归分（布林带出带后回到带内）的阈值全组合（2026-11-30）。

  python research/exp_th_new.py
只用选参组（最早 5 只 2020-07~2023-12）看整片区域，挑稳的中心，再报验证 A / B 和全市场。
"""
import itertools
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
import exp_chip as X  # noqa: E402
import exp_others as O  # noqa: E402

KEYS = {"筹码": ("筹码", "区间位置 / 偏离平均成本各半"), "回归": ("回归", "布林带：出带后回到带内")}
GRID = {"筹码": (range(20, 75, 5), range(-20, -75, -5)), "回归": ((30, 60, 100), (-30, -60, -100))}


def main():
    watch = X.watch_data(); mk = X.market_data()
    for d in [watch] + list(mk.values()):
        for A in d.values():
            A["V"] = O.build(A["F"])
    f5 = {c: A for c, A in watch.items() if A["group"] == "first5"}
    n5 = {c: A for c, A in watch.items() if A["group"] == "new5"}
    rows = []
    for fam, key in KEYS.items():
        sw = {c: A["V"][key] for c, A in watch.items()}
        sm = {k: {c: A["V"][key] for c, A in v.items()} for k, v in mk.items()}
        for s_th, b_th in itertools.product(*GRID[fam]):
            th = (s_th, b_th); rng = np.random.default_rng(8)
            row = {"分": fam, "卖出阈值": s_th, "底部阈值": b_th}
            for col, st, a, b in (("选参", f5, "2020-07-01", "2023-12-31"), ("验证A", f5, "2024-01-02", "2026-11-26"),
                                  ("验证B", n5, "2000-01-01", "2026-11-26")):
                r, n = X.evaluate(st, a, b, sw, th)
                row[col + "比随机"] = round(r - X.evaluate_rand(st, a, b, sw, th, rng, reps=3), 2); row[col + "对/年"] = round(n, 1)
            mm = []
            for k, st in mk.items():
                for a, b in (("2019-01-01", "2020-12-31"), ("2021-01-01", "2023-12-29")):
                    r, _ = X.evaluate(st, a, b, sm[k], th)
                    mm.append(r - X.evaluate_rand(st, a, b, sm[k], th, rng, reps=1))
            row["全市场比随机"] = round(float(np.mean(mm)), 2)
            rows.append(row); print(row, flush=True)
    pd.DataFrame(rows).to_csv("/home/claude/w10/th_new.csv", index=False)


if __name__ == "__main__":
    main()
