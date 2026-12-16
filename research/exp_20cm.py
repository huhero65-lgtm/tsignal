"""打 20cm 涨停、隔日卖（2026-12-16，用户：打当日第一个 20cm，隔日套利）。第一步：打法本身有没有底子。
样本：创业板（300/301，2020-08-24 起）和科创板（688/689），非 ST，上市满 10 个交易日；当天盘中碰到 20% 涨停、不是一字板。
买入价 = 涨停价（前收 × 1.2，用复权价算比例）。次日卖：开盘 / 收盘 / 均价（(开+高+低+收)/4）/ 最高（做不到，只作参考）。
次日一字跌停卖不出按跌停价记（偏乐观，极少见）。成本 0.2% 来回（佣金 + 印花税 0.05% + 少量滑点）。
成交假设（日线看不到封板时间和排队）：
  乐观  碰到涨停就买到（封住的 + 炸板的都算）
  只封住的  如果总能排进封死的板（做不到，作上限参考）
  悲观  只有炸板的买到（封得死的排不进去）
另按：首板 / 连板、当天全市场 20cm 涨停家数（情绪）、昨天 20cm 封板票今天的开盘溢价（情绪延续）、年份分组。
2024 年以后只有概念成分股的日K（不是全市场）。
  在 research 目录下：python exp_20cm.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exp_hot as H  # noqa: E402

COST = 0.002
OUT = Path("/home/claude/c20"); OUT.mkdir(exist_ok=True)


def main():
    W = H.load_panel("/home/claude/data", "/home/claude/hot_p")
    dates = np.array(W["close"].index)
    syms = np.array(W["close"].columns)
    O, Hh, L, C = (W[k].to_numpy() for k in ("open", "high", "low", "close"))
    ST = W["st"].to_numpy()
    n, m = C.shape
    is20 = np.array([s[:3] in ("300", "301", "688", "689") for s in syms])
    is_cy = np.array([s[:3] in ("300", "301") for s in syms])
    age = np.isfinite(C).cumsum(axis=0)
    pc = np.vstack([np.full((1, m), np.nan), C[:-1]])
    lim = pc * 1.2
    with np.errstate(invalid="ignore", divide="ignore"):
        hit = Hh >= lim * 0.998
        sealed = C >= lim * 0.998
        one = (L >= lim * 0.998)                                  # 一字（全天都在涨停价）
    ok_date = np.array([d >= "2020-08-24" for d in dates])
    valid = is20[None, :] & ~ST & (age >= 10) & np.isfinite(pc)
    valid &= np.where(is_cy[None, :], ok_date[:, None], np.array([d >= "2019-08-01" for d in dates])[:, None])
    ev_mask = valid & hit & ~one
    ev_mask[-1] = False
    t_idx, j_idx = np.where(ev_mask)
    n_sealed_day = (valid & sealed & ~one).sum(axis=1)
    # 昨天封住的 20cm（非一字）今天的平均开盘溢价（情绪延续）
    prem_open = np.full(n, np.nan)
    for t in range(1, n):
        js = np.where(valid[t - 1] & sealed[t - 1] & ~one[t - 1])[0]
        if len(js):
            prem_open[t] = np.nanmean(O[t, js] / C[t - 1, js] - 1)
    rows = []
    for t, j in zip(t_idx, j_idx):
        b = lim[t, j]
        o1, h1, l1, c1 = O[t + 1, j], Hh[t + 1, j], L[t + 1, j], C[t + 1, j]
        if not np.isfinite(o1):
            continue
        dn = C[t, j] * 0.8
        if h1 <= dn * 1.002:                                       # 次日一字跌停
            o1 = h1 = l1 = c1 = dn
        rows.append({"date": dates[t], "symbol": syms[j], "sealed": bool(sealed[t, j]),
                     "first": not (t >= 1 and sealed[t - 1, j] and valid[t - 1, j]),
                     "n_up": int(n_sealed_day[t]), "prem_prev": prem_open[t],
                     "r_open": o1 / b - 1 - COST, "r_close": c1 / b - 1 - COST, "r_avg": (o1 + h1 + l1 + c1) / 4 / b - 1 - COST,
                     "r_high": h1 / b - 1 - COST, "close_day": C[t, j] / b - 1, "gap": O[t, j] / pc[t, j] - 1,
                     "n_up_prev": int(n_sealed_day[t - 1]) if t >= 1 else 0})
    E = pd.DataFrame(rows)
    E.to_csv(OUT / "c20_events.csv", index=False, encoding="utf-8-sig")

    def st(g, name):
        if not len(g):
            return {"分组": name, "笔数": 0}
        y = g.date.str[:4]
        by = g.groupby(y).r_open.mean()
        return {"分组": name, "笔数": len(g), "每年约": round(len(g) / max(y.nunique(), 1)),
                "次日开盘卖": g.r_open.mean(), "开盘卖胜率": (g.r_open > 0).mean(), "次日均价卖": g.r_avg.mean(),
                "次日收盘卖": g.r_close.mean(), "次日最高（做不到）": g.r_high.mean(), "开盘卖最差5%": g.r_open.quantile(0.05),
                "开盘卖年份为正": f"{(by > 0).sum()}/{len(by)}", "2020-22 开盘卖": g[y <= "2022"].r_open.mean(), "2023-26 开盘卖": g[y >= "2023"].r_open.mean()}
    res = [st(E, "乐观：碰到涨停都算买到"), st(E[E.sealed], "只封住的（排得进封死的板，做不到）"), st(E[~E.sealed], "悲观：只买到炸板的")]
    res.append({"分组": "—— 以下都是乐观口径 ——"})
    res += [st(E[E["first"]], "首板"), st(E[~E["first"]], "连板（昨天也封 20cm）")]
    q = E.n_up.quantile([1 / 3, 2 / 3]).values
    res += [st(E[E.n_up <= q[0]], f"当天 20cm 封板 ≤ {q[0]:.0f} 家（冷）"), st(E[(E.n_up > q[0]) & (E.n_up <= q[1])], "当天 20cm 封板居中"),
            st(E[E.n_up > q[1]], f"当天 20cm 封板 > {q[1]:.0f} 家（热）")]
    res += [st(E[E.prem_prev <= 0], "昨天 20cm 封板票今天开盘溢价 ≤ 0"), st(E[(E.prem_prev > 0) & (E.prem_prev <= 0.03)], "溢价 0~3%"),
            st(E[E.prem_prev > 0.03], "溢价 > 3%")]
    res.append({"分组": "—— 开盘就能看到的：当天开盘涨幅（越高越像最早封板的） ——"})
    for lo, hi in ((-1, 0), (0, 0.03), (0.03, 0.07), (0.07, 0.12), (0.12, 0.199)):
        g = E[(E.gap > lo) & (E.gap <= hi)]
        res.append(st(g, f"开盘涨幅 {lo*100:.0f}%~{hi*100:.0f}%（封住比例 {g.sealed.mean():.0%}）"))
    qp = E.n_up_prev.quantile([1 / 3, 2 / 3]).values
    res += [st(E[E.n_up_prev > qp[1]], f"前一天 20cm 封板 > {qp[1]:.0f} 家（买之前就知道的情绪）"),
            st(E[E.n_up_prev <= qp[0]], f"前一天 20cm 封板 ≤ {qp[0]:.0f} 家")]
    g = E[(E.gap > 0.07) & (E.n_up_prev > qp[1])]
    res.append(st(g, f"开盘涨 7% 以上 且 前一天封板 > {qp[1]:.0f} 家（封住比例 {g.sealed.mean():.0%}）"))
    for y, g in E.groupby(E.date.str[:4]):
        res.append(st(g, f"{y} 年"))
    S = pd.DataFrame(res)
    S.to_csv(OUT / "c20_summary.csv", index=False, encoding="utf-8-sig")
    pd.set_option("display.width", 320); pd.set_option("display.max_columns", 20); pd.set_option("display.max_rows", 60)
    print(S.round(4).to_string(index=False))
    print("封住比例", round(E.sealed.mean(), 3), "；封住的当天收盘相对买入价", round(E[E.sealed].close_day.mean(), 4), "；炸板的当天收盘相对买入价", round(E[~E.sealed].close_day.mean(), 4))
    print("炸板的当天浮亏（收盘相对涨停价）分布：", E[~E.sealed].close_day.quantile([0.1, 0.5, 0.9]).round(3).to_dict())


if __name__ == "__main__":
    main()
