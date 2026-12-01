"""严格版缠论：放宽一轮最长持有天数（15 → 30 / 60 天，超出用户的 15 天要求，只用来判断原著买卖点本身是否有效）。

  python research/exp_strict_long.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
import exp_strict as E  # noqa: E402


def main():
    data = E.load_watch()
    rows = []
    for key in [("日K", "bi"), ("日K", "seg"), ("30分钟", "seg"), ("60分钟", "seg")]:
        D = data[key]
        for days in (15, 30, 60):
            for cname in ("全部", "一类", "一类+二类", "三类", "一二三类（不含类一）"):
                cls = E.CLASSES[cname]
                row = {"周期": key[0], "级别": "笔" if key[1] == "bi" else "线段", "最长天数": days, "买卖点": cname}
                for nm, grp, a, b in E.SETS:
                    rng = np.random.default_rng(3)
                    tot, rnd, yrs, n = 0.0, 0.0, 0.0, 0
                    for code, A in D.items():
                        if A["group"] != grp:
                            continue
                        ii = np.flatnonzero((A["day"] >= max(a, A["first_ok"])) & (A["day"] <= b))
                        if len(ii) < 30 * A["bpd"]:
                            continue
                        st, en = int(ii[0]), int(ii[-1]) + 1
                        mb = days * A["bpd"]
                        P = E.sim(A["o"], A["c"], A["ev"], A["can_sell"], A["can_buy"], A["stamp"], st, en, mb, cls)
                        tot += sum(p[3] for p in P); n += len(P)
                        for _ in range(20):
                            Pr = E.sim(A["o"], A["c"], E.rand_ev(A, st, en, rng), A["can_sell"], A["can_buy"], A["stamp"], st, en, mb, cls)
                            rnd += sum(p[3] for p in Pr) / 20
                        yrs += len(np.unique(A["day"][st:en])) / 242
                    row[nm] = round(0.25 * tot / yrs * 100, 2); row[nm + "比随机"] = round(0.25 * (tot - rnd) / yrs * 100, 2)
                    row[nm + "对/年"] = round(n / yrs, 1)
                rows.append(row); print(row, flush=True)
    pd.DataFrame(rows).to_csv("/home/claude/w10/strict_long.csv", index=False)


if __name__ == "__main__":
    main()
