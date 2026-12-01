"""严格版缠论画图核对：K线、笔、线段、中枢、买卖点（出现的那天标在端点上）。

  python research/chan_strict_plot.py 代码 级别(bi/seg) 起始日期 输出.png [周期: day/30]
"""
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import chan_strict as CS  # noqa: E402

plt.rcParams["font.sans-serif"] = ["Noto Sans CJK SC"]; plt.rcParams["axes.unicode_minus"] = False


def load(code, tf="day"):
    if tf == "day":
        d = pd.read_parquet("/home/claude/w10/bao_daily.parquet")
        d = d[(d.code == code) & (d.tradestatus == "1") & (d.volume > 0) & (d.date < "2026-11-27")].sort_values("date")
        return d.reset_index(drop=True)[["date", "open", "high", "low", "close"]]
    m = pd.read_parquet("/home/claude/w10/min5.parquet")
    m = m[(m.code == code) & (m.volume > 0) & (m.date < "2026-11-27")].copy()
    t = m.time.astype(int); hm = (t // 100) * 60 + t % 100
    m["b"] = np.ceil(np.where(t <= 1130, hm - 570, 120 + hm - 780) / int(tf)).astype(int)
    g = m.groupby(["date", "b"], sort=True).agg(time=("time", "last"), open=("open", "first"), high=("high", "max"),
                                                low=("low", "min"), close=("close", "last")).reset_index()
    g["date"] = g.date + " " + g.time
    return g[["date", "open", "high", "low", "close"]]


def main(code, level, start, out, tf="day"):
    g = load(code, tf)
    h, l, c = (g[x].to_numpy(float) for x in ("high", "low", "close"))
    ev, S = CS.replay(h, l, c, level)
    pts = S.pts
    i0 = int(np.searchsorted(g.date.to_numpy(), start))
    fig, ax = plt.subplots(figsize=(18, 7))
    x = np.arange(len(g))
    sel = x >= i0
    o = g.open.to_numpy()
    for i in x[sel]:
        col = "#d33" if c[i] >= o[i] else "#2a2"
        ax.plot([i, i], [l[i], h[i]], color=col, lw=0.6)
        ax.plot([i, i], [min(o[i], c[i]), max(o[i], c[i])], color=col, lw=2.2)
    P = [(p[2], p[1]) for p in pts if p[2] >= i0]
    if P:
        ax.plot([p[0] for p in P], [p[1] for p in P], color="#888", lw=0.8, label="笔")
    segs = CS.segments(pts)
    for a, b, d, cf in segs:
        if pts[b][2] >= i0:
            ax.plot([pts[a][2], pts[b][2]], [pts[a][1], pts[b][1]], color="#06c" if cf else "#9cf", lw=2, alpha=0.8)
    units = CS.stroke_units(pts) if level == "bi" else CS.segment_units(pts, segs)
    for hb in CS.hubs(units):
        xa, xb = units[hb["k0"]]["i0"], units[hb["k1"]]["i1"]
        if xb >= i0:
            ax.add_patch(plt.Rectangle((xa, hb["zd"]), xb - xa, hb["zg"] - hb["zd"], fill=False, ec="#f90", lw=1.5))
    for i, code_, stop, name, mok, pi in ev:
        if pi >= i0:
            y = l[pi] * 0.97 if code_ > 0 else h[pi] * 1.03
            ax.annotate(f"{name}\n{g.date[i][5:]}", (pi, y), color="#c00" if code_ > 0 else "#080", fontsize=8, ha="center",
                        va="top" if code_ > 0 else "bottom")
    ax.set_xlim(i0 - 2, len(g) + 2)
    lab = list(range(i0, len(g), max(1, (len(g) - i0) // 12)))
    ax.set_xticks(lab); ax.set_xticklabels([g.date[i][:10] for i in lab], fontsize=8)
    ax.set_title(f"{code} 严格版缠论（{'笔' if level == 'bi' else '线段'}级别，{tf}）：灰 = 笔，蓝 = 线段，橙框 = 中枢，标注 = 买卖点（第二行是信号出现日）")
    ax.legend(loc="upper left")
    plt.tight_layout(); plt.savefig(out, dpi=110)
    print(pd.DataFrame(ev, columns=["i", "code", "stop", "name", "macd", "pt_i"]).name.value_counts().to_dict())


if __name__ == "__main__":
    main(*sys.argv[1:])
