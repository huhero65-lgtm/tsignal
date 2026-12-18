"""一条命令跑完：python -m factorlab.run [--only-new]

1. 逐个算因子、体检，排名存到 /home/claude/flab/ranks（每 5 个交易日一天，float16），体检结果存 flab/reports.csv（可续跑）
2. 筛选漏斗 → results/flab_factors.csv
3. 合成 + 组合回测 → results/flab_combos.csv、flab_yearly.csv、flab_importance.csv
"""
import sys
import time
import traceback
from pathlib import Path

import numpy as np
import pandas as pd

from . import combine, data, evaluate, library, screen

OUT = Path(__file__).resolve().parents[1] / "results"
RANKS = data.CACHE / "ranks"
REP = data.CACHE / "reports.csv"
T0 = time.time()


def log(*a):
    print(f"[{time.time() - T0:6.0f}s]", *a, flush=True)


def stored_rows(P):
    i0 = int(np.searchsorted(P.dates, data.START))
    return np.arange(i0, P.T - 1, 5)


def phase1(P, E, rows):
    RANKS.mkdir(exist_ok=True)
    done = pd.read_csv(REP) if REP.exists() else pd.DataFrame()
    have = set(done["因子"]) if len(done) else set()
    recs = done.to_dict("records") if len(done) else []
    facs = library.all_factors()
    log(f"因子库 {len(facs)} 个，已做 {len(have)} 个")
    for i, (name, src, desc, fn) in enumerate(facs):
        if name in have:
            continue
        t = time.time()
        try:
            x = fn(P)
            rep, fr = E.report(x)
            if fr is not None:
                np.save(RANKS / f"{name}.npy", fr[rows].astype(np.float16))
        except Exception as e:      # noqa: BLE001
            rep = {"错误": f"{type(e).__name__}: {e}"[:200]}
            traceback.print_exc()
        recs.append({"因子": name, "来源": src, "说明": desc, **rep})
        log(f"{i + 1}/{len(facs)} {name}  IC5 内 {rep.get('IC5_样本内', np.nan):+.4f} t {rep.get('t5_样本内', np.nan):+.1f}"
            f"  外 {rep.get('IC5_样本外', np.nan):+.4f}  ({time.time() - t:.1f}s)")
        if len(recs) % 10 == 0:
            pd.DataFrame(recs).to_csv(REP, index=False)
    pd.DataFrame(recs).to_csv(REP, index=False)
    return pd.DataFrame(recs)


def main():
    P = data.Panel()
    E = evaluate.Evaluator(P)
    rows = stored_rows(P)
    np.save(data.CACHE / "rows.npy", rows)
    rep = phase1(P, E, rows)
    if "--phase1" in sys.argv:
        return
    import gc
    library._CTX.clear()
    library.Ctx._seq.clear()
    P.drop(*list(P._c))
    gc.collect()
    # ---------- 2. 筛选 ----------
    r = screen.gates_1_4(rep[rep.get("覆盖", pd.Series(0, index=rep.index)).fillna(0) >= 0.5].copy())
    loaded = {}

    def load(k):
        if k not in loaded:
            loaded[k] = np.load(RANKS / f"{k}.npy")
            if len(loaded) > 60:
                loaded.pop(next(iter(loaded)))
        return loaded[k]
    B = combine.Book(P, E, rows)
    is_rows = np.where(B.is_)[0][::4]
    r, kept = screen.gate_5(r, load, is_rows)
    loaded.clear()
    cols = ["因子", "来源", "说明", "覆盖", "IC1_样本内", "IC5_样本内", "t5_样本内", "ICIR5_样本内", "IC20_样本内", "逐年同向", "逐年IC",
            "中性IC5_样本内", "中性t5_样本内", "好组5_样本内", "差组5_样本内", "单调_样本内", "好组5日换手", "选股净",
            "关1显著", "关2稳定", "关3独立", "可选股", "可避雷", "关4落地", "过1-4关", "关5入选", "被谁挡掉",
            "IC5_样本外", "t5_样本外", "中性IC5_样本外", "好组5_样本外", "差组5_样本外"]
    r = r.sort_values(["关5入选", "过1-4关", "ICIR5_样本内"], ascending=[False, False, True], key=lambda s: s.abs() if s.name == "ICIR5_样本内" else s)
    r[cols].to_csv(OUT / "flab_factors.csv", index=False, float_format="%.5f")
    funnel = {"因子库": len(rep), "能算（覆盖 ≥ 50%）": len(r), "过第 1 关": int(r["关1显著"].sum()),
              "过第 1–2 关": int((r["关1显著"] & r["关2稳定"]).sum()), "过第 1–3 关": int((r["关1显著"] & r["关2稳定"] & r["关3独立"]).sum()),
              "过第 1–4 关": int(r["过1-4关"].sum()), "过第 5 关（入选）": len(kept)}
    log("漏斗", funnel)
    pd.Series(funnel).to_csv(OUT / "flab_funnel.csv", header=["只数"])
    signs = {k: float(np.sign(v)) for k, v in zip(r["因子"], r["IC5_样本内"])}
    # ---------- 3. 合成 ----------
    combos, yearly, imps = [], {}, []
    scores = {"等权合成（入选因子）": combine.equal_weight(load, kept, signs)}
    a158 = [k for k in r["因子"] if k.startswith("a158_")]
    allf = list(r["因子"])
    for name, feats in (("LightGBM：Alpha158（复刻 Qlib 基线）", a158), ("LightGBM：全部因子", allf), ("LightGBM：入选因子", kept)):
        log(f"训练 {name}，{len(feats)} 个特征")
        s, imp = combine.lgbm(load, feats, B, log)
        scores[name] = s
        imps.append(imp.head(30).rename(name))
        loaded.clear()
    for name, s in scores.items():
        ic = B.ic(s)
        df = B.portfolios(s)
        sm = combine.summarize(df)
        combos.append({"版本": name, **ic, **sm})
        yearly[name] = combine.yearly(df)
        log(f"{name}: IC5 内 {ic['IC5_样本内']:+.4f} 外 {ic['IC5_样本外']:+.4f}（t {ic['t5_样本外']:.1f}）｜"
            f"外：选股 {sm.get('选股50(剔流动性差)超额_样本外', np.nan):+.1%} 避雷 {sm.get('避雷(剔最低20%)超额_样本外', np.nan):+.1%} 最低10% {sm.get('最低10%超额_样本外', np.nan):+.1%}")
    pd.DataFrame(combos).to_csv(OUT / "flab_combos.csv", index=False, float_format="%.5f")
    pd.concat(yearly, names=["版本"]).to_csv(OUT / "flab_yearly.csv", float_format="%.5f")
    pd.concat(imps, axis=1).to_csv(OUT / "flab_importance.csv", float_format="%.1f")
    log("完成")


if __name__ == "__main__":
    main()
