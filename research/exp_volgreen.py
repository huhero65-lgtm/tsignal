"""5 分钟放量绿柱是不是日内的顶（2026-12-31 用户截图：菲沃泰冲到 22.00 那根放量绿柱）。只读，在服务器上跑。
跑之前写定（b5h 约 125 只，2020 起）：
- 放量 = 这根的量 ≥ 前 6 根（同一天）平均的 2 倍；绿柱 = 收 < 开；新高 = 这根的最高价是当天到现在最高；涨幅 = 最高价比昨收。
- 时间 10:00～14:30。每只每天每种只取第一次。下一根开盘卖，30 分钟后 / 14:50 买回（扣 0.13%）。
- 是不是顶：之后到收盘最高价没再超过这根的最高价。对照：同样位置但不是“放量 + 绿柱”的。
- 逐条报 2020–2024、2025 起两段，不挑最好的当结论。达标 = 2025 起扣成本为正、按天 t ≥ 2、六成月份为正。
补充（看过第一遍结果后加的，只作核对）：剔掉最高价碰到涨停的；涨 5% / 8% 与 2 倍 / 3 倍量的组合。
"""
import numpy as np
from app import bsdata
from app.tresearch10 import SLOT, stat
from app.tresearch12 import prep
from app.tresearch15 import cube
E = SLOT["14:50"]
V = ["放量绿柱（不管位置）", "放量绿柱，不在新高", "新高+放量绿柱", "涨3%+新高+放量绿柱", "涨5%+新高+放量绿柱", "涨3%+新高+放量绿柱+长上影", "涨3%+新高+3倍量绿柱",
     "对照 涨3%+新高+放量红柱", "对照 涨3%+新高+不放量绿柱", "对照 涨3%+新高（全部）",
     "核对 涨5%+新高+2倍量绿柱，剔涨停", "核对 涨5%+新高+3倍量绿柱，剔涨停", "核对 涨8%+新高+2倍量绿柱，剔涨停", "核对 涨5%+新高（全部），剔涨停"]
ev = {v: [] for v in V}; cur = []
for s in bsdata.symbols("b5h"):
    x = prep(bsdata.load(s, "b5h"))
    if x["nd"] < 30:
        continue
    P = cube(x); o, h, l, c, v = (P[:, :, i] for i in range(5)); pc = x["pc"][:, None]; ok = np.isfinite(pc) & np.isfinite(o)
    cs = np.cumsum(np.nan_to_num(v), 1); ma = np.full_like(v, np.nan); ma[:, 6:] = (cs[:, 5:-1] - np.c_[np.zeros(len(v)), cs[:, :-7]]) / 6
    big = v >= 2 * ma; big3 = v >= 3 * ma; green = c < o; red = c > o; hh = np.maximum.accumulate(np.nan_to_num(h), 1); new = h >= hh; up = h / pc - 1
    later = np.maximum.accumulate(np.nan_to_num(h)[:, ::-1], 1)[:, ::-1]; nxt = np.c_[later[:, 1:], np.zeros(len(h))]; top = nxt <= h
    wick = (h - np.maximum(o, c)) >= .5 * (h - l)
    lim = .2 if s[:3] in ("300", "301", "688", "689") else .1; nl = up < lim - .003
    t = np.zeros_like(ok); t[:, SLOT["10:00"]:SLOT["14:30"] + 1] = True; ok = ok & t & (np.array([d >= "2020-08-24" for d in x["names"]])[:, None] | (s[:3] not in ("300", "301")))
    g = big & green; C = {V[0]: g, V[1]: g & ~new, V[2]: g & new, V[3]: g & new & (up >= .03), V[4]: g & new & (up >= .05), V[5]: g & new & (up >= .03) & wick, V[6]: big3 & green & new & (up >= .03),
                      V[7]: big & red & new & (up >= .03), V[8]: ~big & green & new & (up >= .03), V[9]: new & (up >= .03),
                      V[10]: g & new & (up >= .05) & nl, V[11]: big3 & green & new & (up >= .05) & nl, V[12]: g & new & (up >= .08) & nl, V[13]: new & (up >= .05) & nl}
    for k, m in C.items():
        m = m & ok; d = np.flatnonzero(m.any(1)); i = m[d].argmax(1); e = o[d, i + 1]; fl = h[d, i + 1] > l[d, i + 1]; d, i, e = d[fl], i[fl], e[fl]
        for a, b, r30, re, tp, mx in zip(d, i, 1 - c[d, np.minimum(i + 6, 47)] / e, 1 - c[d, E] / e, top[d, i], nxt[d, i] / h[d, i] - 1):
            ev[k].append((x["names"][a], r30, re, tp, mx))
days = sorted({e[0] for z in ev.values() for e in z}); ix = {d: i for i, d in enumerate(days)}
print("结果 数据", days[0], days[-1])
for k in V:
    D = np.array([ix[e[0]] for e in ev[k]]); M = np.array([e[1:] for e in ev[k]], float); yr = np.array([e[0] for e in ev[k]])
    for lab, w in (("20-24", yr < "2025"), ("25起", yr >= "2025")):
        a = stat(D[w], M[w, 0], np.zeros(w.sum()), days); b = stat(D[w], M[w, 1], np.zeros(w.sum()), days)
        if "net" not in b:
            print("结果", k, lab, b); continue
        up_ = M[w, 3][M[w, 2] < .5]
        print(f"结果 {k} | {lab} n={b['n']} 是顶{M[w, 2].mean() * 100:.0f}% 不是时再涨中位{np.median(up_) * 100:.2f}% | 30分 毛{a['gross'] * 100:+.3f} 净{a['net'] * 100:+.3f} t{a['t_net']:+.1f} | 14:50 毛{b['gross'] * 100:+.3f} 净{b['net'] * 100:+.3f} t{b['t_net']:+.1f} 胜{b['win'] * 100:.0f}% 月{b['months_pos']}/{b['months']}")
