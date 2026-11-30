"""威科夫 / VPA 量价规则单独做信号（不叠在缠论上），看本身有没有信息。阈值 40/−40。

  python research/exp_vpa.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
import exp_chip as X  # noqa: E402
import exp_mature as M  # noqa: E402


def build(F):
    V = {"缠论 v2": F["chan_v2"]}
    hi = np.clip((F["pos60"] - 0.5) * 2, 0, 1); lo = np.clip((0.5 - F["pos60"]) * 2, 0, 1)
    for name, (t, b) in M.vpa(F).items():
        V[f"单独 {name}"] = np.clip(100 * (t * (0.5 + 0.5 * hi) - b * (0.5 + 0.5 * lo)), -100, 100)
        V[f"分型确认 {name}"] = np.clip(100 * (X.decay(F["T_chan"]) * t - X.decay(F["B_chan"]) * b), -100, 100)
    return V


def main():
    watch = X.watch_data(); mk = X.market_data()
    for d in [watch] + list(mk.values()):
        for A in d.values():
            A["V"] = build(A["F"])
    f5 = {c: A for c, A in watch.items() if A["group"] == "first5"}
    n5 = {c: A for c, A in watch.items() if A["group"] == "new5"}
    rows, th = [], (40, -40)
    for name in next(iter(watch.values()))["V"]:
        sw = {c: A["V"][name] for c, A in watch.items()}
        sm = {k: {c: A["V"][name] for c, A in v.items()} for k, v in mk.items()}
        rng = np.random.default_rng(8); row = {"算法": name}
        for col, st, a, b in (("选参", f5, "2020-07-01", "2023-12-31"), ("验证A", f5, "2024-01-02", "2026-11-26"),
                              ("验证B", n5, "2000-01-01", "2026-11-26")):
            r, nn = X.evaluate(st, a, b, sw, th)
            row[col + "比随机"] = r - X.evaluate_rand(st, a, b, sw, th, rng, reps=3); row[col + "对/年"] = nn
        mm = []
        for k, st in mk.items():
            for a, b in (("2019-01-01", "2020-12-31"), ("2021-01-01", "2023-12-29")):
                r, _ = X.evaluate(st, a, b, sm[k], th)
                mm.append(r - X.evaluate_rand(st, a, b, sm[k], th, rng, reps=1))
        row["全市场比随机"] = float(np.mean(mm)); rows.append(row)
    r = pd.DataFrame(rows).set_index("算法")
    r["自选均"] = r[["选参比随机", "验证A比随机", "验证B比随机"]].mean(axis=1)
    pd.set_option("display.width", 250)
    print(r.round(2).sort_values("自选均", ascending=False))
    r.to_csv("/home/claude/w10/vpa_alone.csv")


if __name__ == "__main__":
    main()
