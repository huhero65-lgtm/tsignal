"""放量见顶第二轮（2026-12-31 用户截图）：价格一路走高、量一路缩小，新高处突然放量收绿。只读，在服务器上跑。
跑之前写定：底子同第一轮（新高 + 绿柱 + ≥ 前 6 根均量 2 倍 + 剔涨停，10:00–14:30，每种每天第一次）。
- 上涨缩量：前 6 根均量 ≤ 今天更早那些K线均量的 70%，同时前 6 根均价高于更早的均价（价升量缩）。更早的至少 3 根。对照 = 不满足的。
- 量回到开盘水平：这根的量 ≥ 今天之前最大一根的 80%。
- 涨幅 3% 和 5% 两档都报；两段（2020–24、2025 起）都比不加条件的好才算有用。
- 为了分清是缩量有用还是放量绿柱有用，另报“只有价升量缩、没有放量绿柱”的新高。
"""
import numpy as np
from app import bsdata
from app.tresearch10 import SLOT, stat
from app.tresearch12 import prep
from app.tresearch15 import cube
E = SLOT["14:50"]; ev = {}
for s in bsdata.symbols("b5h"):
    x = prep(bsdata.load(s, "b5h"))
    if x["nd"] < 30:
        continue
    P = cube(x); o, h, l, c, v = (P[:, :, i] for i in range(5)); pc = x["pc"][:, None]; n = len(v); z = np.zeros((n, 1)); ix = np.arange(48)
    lim = .2 if s[:3] in ("300", "301", "688", "689") else .1
    ok = np.isfinite(pc) & np.isfinite(o) & (np.array([d >= "2020-08-24" for d in x["names"]])[:, None] | (s[:3] not in ("300", "301"))); ok &= (ix >= SLOT["10:00"]) & (ix <= SLOT["14:30"]) & (ix >= 9)
    def split(a):
        cs = np.c_[z, np.cumsum(np.nan_to_num(a), 1)]; r = np.full_like(a, np.nan); e = r.copy()
        r[:, 6:] = (cs[:, 6:48] - cs[:, 0:42]) / 6; e[:, 7:] = cs[:, 1:42] / np.arange(1, 42); return r, e
    vr, ve = split(v); pr, pe = split(c); mx = np.c_[z, np.maximum.accumulate(np.nan_to_num(v), 1)[:, :-1]]
    big = v >= 2 * vr; big3 = v >= 3 * vr; green = c < o; new = h >= np.maximum.accumulate(np.nan_to_num(h), 1); up = h / pc - 1
    shr = (vr <= .7 * ve) & (pr > pe); full = v >= .8 * mx
    nxt = np.c_[np.maximum.accumulate(np.nan_to_num(h)[:, ::-1], 1)[:, ::-1][:, 1:], z]; ok &= new & (up < lim - .003)
    for u in (.03, .05):
        b = ok & (up >= u); g = b & green & big; k = f"涨{u * 100:.0f}% "
        for nm, m in ((k + "新高（全部）", b), (k + "只有价升量缩，没放量绿柱", b & shr & ~(green & big)), (k + "放量绿柱", g), (k + "放量绿柱+价升量缩", g & shr), (k + "放量绿柱、不缩量", g & ~shr),
                      (k + "放量绿柱+价升量缩+量回开盘水平", g & shr & full), (k + "3倍量绿柱", g & big3), (k + "3倍量绿柱+价升量缩", g & big3 & shr)):
            d = np.flatnonzero(m.any(1)); i = m[d].argmax(1); w = h[d, i + 1] > l[d, i + 1]; d, i = d[w], i[w]
            ev.setdefault(nm, []).extend(zip([x["names"][a] for a in d], 1 - c[d, E] / o[d, i + 1], nxt[d, i] <= h[d, i]))
days = sorted({e[0] for q in ev.values() for e in q}); ix = {d: i for i, d in enumerate(days)}
for k, q in ev.items():
    D = np.array([ix[e[0]] for e in q]); R = np.array([e[1] for e in q]); T = np.array([e[2] for e in q]); y = np.array([e[0] for e in q]); out = []
    for lab, w in (("20-24", y < "2025"), ("25起", y >= "2025")):
        b = stat(D[w], R[w], np.zeros(w.sum()), days); out.append(f"{lab} n={w.sum()} 是顶{T[w].mean() * 100:.0f}% 净{b['net'] * 100:+.2f} t{b['t_net']:+.1f} 月{b['months_pos']}/{b['months']}" if "net" in b else f"{lab} n={w.sum()} 是顶{T[w].mean() * 100:.0f}%")
    print("结果", k, "|", " | ".join(out))
