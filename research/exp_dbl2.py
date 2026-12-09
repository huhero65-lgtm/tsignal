"""双涨停：大唐电信式（板上换手小、主力没出货，之后放巨量洗盘，第二天低开/跌停开盘集合竞价买）。
事件同 exp_dbl（两连板，可多板）；条件：板上最大换手 ≤ 6%，连板结束那天（放量日）换手 ≥ 10% 且 ≥ 板上最大换手 2 倍。
买点：放量日的次日开盘（A 不管开多少；B 只在低开 ≥ 5% 时；C 只在开盘跌停时）。卖点同推荐方案 S7-C2-T10，另看固定拿 5/10 天。
对照：同样两连板、不要求换手条件。
  python research/exp_dbl2.py 本地数据目录 拉取数据目录 输出目录
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exp_hot as H  # noqa: E402
import exp_dbl as D  # noqa: E402


def main(local, fetched, out):
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    W = H.load_panel(local, fetched)
    mret = H.market_ew(W)
    bull = D.regime(list(W["close"].index))
    E = D.find_events(W, bull)
    TO = W["to"].to_numpy()
    E["to_bmax"] = [np.nanmax(TO[r.d1:r.e, r.j]) for r in E.itertuples()]
    E["dt"] = (E.to_bmax <= 6) & (E.to_e >= 10) & (E.to_e >= 2 * E.to_bmax)
    S = D.Sim(W, mret)
    O, C, DO = S.O, S.C, S.DO
    res = []
    for setname, mask in (("全部两连板", E.index == E.index), ("大唐式（板上缩量+放量洗盘）", E.dt), ("大唐式+低位", E.dt & E.low)):
        for bm, cond in (("次日开盘买", lambda o, pc, dn: True), ("次日低开≥5%才买", lambda o, pc, dn: o <= pc * 0.95),
                         ("次日跌停开盘才买", lambda o, pc, dn: dn)):
            for kwn, kw in (("推荐卖法", dict(stop=0.07, tgt="C2", tmax=10)), ("固定5天", dict(hold=5)), ("固定10天", dict(hold=10))):
                rs = []
                for ev in E[mask].itertuples():
                    k = ev.e + 1
                    if k >= S.n - 1 or not np.isfinite(O[k, ev.j]):
                        continue
                    if not cond(O[k, ev.j], C[k - 1, ev.j], DO[k, ev.j]):
                        continue
                    px = O[k, ev.j]
                    xs = S.exit(ev, k, px, **kw)
                    if not xs:
                        continue
                    ret = sum(w * (p / px - 1) for _, p, w in xs) - D.COST
                    last = max(d for d, _, _ in xs)
                    rs.append({"date": ev.date, "ret": ret, "ex": ret - (S.mk[last] / S.mk[k - 1] - 1), "days": last - k + 1, "bull": ev.bull})
                R = pd.DataFrame(rs)
                st = D.stats(R, f"{setname}｜{bm}｜{kwn}")
                st["事件数"] = int(mask.sum())
                res.append(st)
    Sm = pd.DataFrame(res)
    Sm.to_csv(out / "dbl2_summary.csv", index=False, encoding="utf-8-sig")
    pd.set_option("display.width", 320); pd.set_option("display.max_columns", 20)
    print(Sm.round(4).to_string(index=False))


if __name__ == "__main__":
    main(*sys.argv[1:4])
