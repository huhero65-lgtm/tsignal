"""严格版缠论（按《教你炒股票》原文定义实现，2026-12-01）。

结构：K线包含处理 → 分型 → 笔（老笔：两分型之间至少隔开，合并后K线序号差 ≥ 4）
     → 线段（特征序列，第一种情况 / 第二种情况，教你炒股票 67、71；线段标准化，78）
     → 中枢（三个连续次级别单元的重叠区，ZG = min(g1, g3)，ZD = max(d1, d3)，教你炒股票 20）
     → 走势类型（相邻同向中枢不重叠：后 GG < 前 DD 为下跌趋势，后 DD > 前 GG 为上涨趋势，否则盘整）
     → 背驰与买卖点：
        一类：趋势中（≥ 2 个同向中枢），离开最后中枢的 c 段创新低（高），且力度（MACD 同色柱面积）小于
              连接两中枢的 b 段（a+A+b+B+c 中 c < b）。
        类一（盘整背驰）：只有一个中枢时，c 段力度小于进入中枢的 a 段。
        二类：一类（或类一）买点之后，次级别上涨结束、再次下跌的那个单元的结束点，且不破一类买点。
        三类：次级别单元向上离开中枢，第一次回试的低点不跌破 ZG。卖点镜像。

"次级别单元"可以是笔（笔级别：日K上一轮通常几天到两周）或线段（线段级别）。
没有未来函数：逐根K线回放，每当笔的端点有变化，就只用当时的数据重算结构，记录"最后一个端点"是否构成买卖点；
同一个端点同一类只记第一次出现的那一天。
"""
import numpy as np
import pandas as pd


# ---------------------------------------------------------------- 笔（逐根增量）
class Strokes:
    """增量计算笔端点。pts: [类型(+1 顶 / -1 底), 价格, 原始K线序号, 合并K线序号]。"""

    def __init__(self, gap=4):
        self.gap = gap
        self.mh, self.ml, self.mend = [], [], []
        self.pts = []

    def add(self, i, h, l):
        """加入第 i 根K线，返回端点是否变化。"""
        mh, ml, mend = self.mh, self.ml, self.mend
        if not mh:
            mh.append(h); ml.append(l); mend.append(i)
            return False
        ph, pl = mh[-1], ml[-1]
        if (h <= ph and l >= pl) or (h >= ph and l <= pl):           # 包含
            up = True if len(mh) < 2 else mh[-1] > mh[-2]
            if up:
                if h >= ph:
                    mend[-1] = i
                mh[-1], ml[-1] = max(ph, h), max(pl, l)
            else:
                if l <= pl:
                    mend[-1] = i
                mh[-1], ml[-1] = min(ph, h), min(pl, l)
            return False
        mh.append(h); ml.append(l); mend.append(i)
        m = len(mh)
        if m < 3:
            return False
        a, b, c = m - 3, m - 2, m - 1
        if mh[b] > mh[a] and mh[b] > mh[c]:
            typ, price = 1, mh[b]
        elif ml[b] < ml[a] and ml[b] < ml[c]:
            typ, price = -1, ml[b]
        else:
            return False
        pts = self.pts
        if not pts:
            pts.append([typ, price, mend[b], b]); return True
        if pts[-1][0] == typ:
            if (typ == 1 and price > pts[-1][1]) or (typ == -1 and price < pts[-1][1]):
                pts[-1] = [typ, price, mend[b], b]; return True
            return False
        if b - pts[-1][3] < self.gap:
            return False
        if (typ == 1 and price <= pts[-1][1]) or (typ == -1 and price >= pts[-1][1]):
            return False
        pts.append([typ, price, mend[b], b])
        return True


# ---------------------------------------------------------------- 单元与线段
def stroke_units(pts):
    """笔 → 单元列表：dict(dir, hi, lo, i0, i1, p0, p1, k0, k1)。k0/k1 为端点在 pts 里的序号。"""
    out = []
    for k in range(len(pts) - 1):
        p0, p1 = pts[k], pts[k + 1]
        out.append({"dir": 1 if p1[0] == 1 else -1, "hi": max(p0[1], p1[1]), "lo": min(p0[1], p1[1]),
                    "i0": p0[2], "i1": p1[2], "p0": p0[1], "p1": p1[1], "k0": k, "k1": k + 1})
    return out


def _push(els, el, dirn):
    """特征序列元素按包含关系加入：只有"前一个元素包含新元素"时才合并（新元素更大时不合并，作为独立元素），
    dirn=+1 向上合并取高高，−1 向下合并取低低。元素 (lo, hi, k, last_lo, last_hi)：k 为该元素最极端那一笔的起点，
    last_lo/last_hi 为元素里最后一笔的高低点（判断第三元素是否真正突破用）。返回是否作为新元素加入。"""
    lo, hi, k = el
    if els:
        plo, phi, pk, _, _ = els[-1]
        if plo <= lo and phi >= hi:
            if dirn == 1:
                els[-1] = (max(lo, plo), max(hi, phi), k if hi > phi else pk, lo, hi)
            else:
                els[-1] = (min(lo, plo), min(hi, phi), k if lo < plo else pk, lo, hi)
            return False
    els.append((lo, hi, k, lo, hi))
    return True


def _is_fx(a, b, c, dirn):
    if dirn == 1:      # 顶分型
        return a[1] < b[1] and c[1] < b[1] and c[0] < b[0]
    return a[0] > b[0] and c[0] > b[0] and c[1] > b[1]


def _real_break(pts, n, e2, e3, j3, dirn):
    """第三元素是否真正突破第二元素最后一笔（上升线段：第三元素低点低于第二元素最后一笔低点；否则看再下一笔是否创新低）。
    返回 True / False / None（数据不够，暂不确定）。"""
    if dirn == 1:
        if e3[0] < e2[3]:
            return True
        if j3 + 3 < n:
            return min(pts[j3 + 2][1], pts[j3 + 3][1]) < e3[0]
    else:
        if e3[1] > e2[4]:
            return True
        if j3 + 3 < n:
            return max(pts[j3 + 2][1], pts[j3 + 3][1]) > e3[1]
    return None


def _seg_end(pts, n, s, d, min_pk):
    """从端点 s 开始、方向 d 的线段，返回 (终点 k 或 None, 是否因起点被反向突破而无效)。"""
    els = []
    j = s + 1
    while j + 1 < n:
        p0, p1 = pts[j][1], pts[j + 1][1]
        new = _push(els, (min(p0, p1), max(p0, p1), j), d)
        if new and len(els) >= 3 and _is_fx(els[-3], els[-2], els[-1], d):
            e1, e2, e3 = els[-3], els[-2], els[-1]
            pk = e2[2]
            seg_ext = max(pts[x][1] for x in range(s, pk + 1)) if d == 1 else min(pts[x][1] for x in range(s, pk + 1))
            rb = _real_break(pts, n, e2, e3, j, d)
            if pk - s >= 3 and pk > min_pk and pts[pk][1] == seg_ext and rb:
                # 起点必须是本段另一端的极值（标准化），否则说明上一段其实没结束
                seg_start_ext = min(pts[x][1] for x in range(s, pk + 1)) if d == 1 else max(pts[x][1] for x in range(s, pk + 1))
                if pts[s][1] != seg_start_ext:
                    return None, True
                gap = (e1[1] < e2[0]) if d == 1 else (e1[0] > e2[1])
                if not gap:
                    return pk, False
                # 第二种情况：从峰值开始的反向线段，其特征序列（与原线段同向的笔）出现反向分型才确认；期间创新高（低）则原线段延续
                els2 = []
                q = pk + 1
                while q + 1 < n:
                    a0, a1 = pts[q][1], pts[q + 1][1]
                    if (d == 1 and max(a0, a1) > pts[pk][1]) or (d == -1 and min(a0, a1) < pts[pk][1]):
                        break
                    new2 = _push(els2, (min(a0, a1), max(a0, a1), q), -d)
                    if new2 and len(els2) >= 3 and _is_fx(els2[-3], els2[-2], els2[-1], -d):
                        return pk, False
                    q += 2
            elif rb is None and pk - s >= 3 and pts[pk][1] == seg_ext:
                return None, False                # 是否真正突破还看不出来：暂不确认
        j += 2
    return None, False


def segments(pts):
    """笔端点 → 线段（教你炒股票 67 / 71 的两种情况；特征序列分型须"真正突破"）。
    返回 [(k_start, k_end, dir, confirmed)]，最后一段可能未确认。线段按 78 课标准化：上升线段从最低点到最高点。"""
    n = len(pts)
    segs = []
    if n < 4:
        return segs
    s = 0
    d = 1 if pts[1][0] == 1 else -1
    min_pk = -1
    guard = 0
    while s < n - 3 and guard < 100000:
        guard += 1
        end_k, invalid = _seg_end(pts, n, s, d, min_pk)
        if invalid:
            if segs:                               # 上一段其实没结束：退回上一段，要求新的终点在原终点之后
                ps, pe, pd_, _ = segs.pop()
                s, d, min_pk = ps, pd_, pe
            else:
                s, d, min_pk = s + 1, -d, -1
            continue
        if end_k is None and not segs and s < n - 4:
            s, d, min_pk = s + 1, -d, -1          # 还没有确认过线段：起点或方向可能不对，顺延一个端点重试
            continue
        if end_k is None and segs:
            # 暂定的最后一段，起点已被反向突破（例如上升段还没走成，价格就跌破了它的起点）：上一段其实还在延续
            beyond = any(pts[x][1] < pts[s][1] for x in range(s + 1, n)) if d == 1 else any(pts[x][1] > pts[s][1] for x in range(s + 1, n))
            if beyond:
                ps, pe, pd_, _ = segs.pop()
                s, d, min_pk = ps, pd_, pe
                continue
        if end_k is None:
            ks = range(s, n)
            ext = max(ks, key=lambda x: pts[x][1]) if d == 1 else min(ks, key=lambda x: pts[x][1])
            if ext - s >= 1:
                segs.append((s, ext, d, False))
            break
        segs.append((s, end_k, d, True))
        s, d, min_pk = end_k, -d, -1
    return segs


def segment_units(pts, segs):
    out = []
    for k0, k1, d, conf in segs:
        p0, p1 = pts[k0], pts[k1]
        out.append({"dir": d, "hi": max(p0[1], p1[1]), "lo": min(p0[1], p1[1]), "i0": p0[2], "i1": p1[2],
                    "p0": p0[1], "p1": p1[1], "k0": k0, "k1": k1, "conf": conf})
    return out


# ---------------------------------------------------------------- 中枢
def hubs(units):
    """三个连续单元重叠成中枢；后续单元与 [ZD, ZG] 有重叠则延伸；出现一个完全在中枢外的单元时，中枢在它前两个单元处结束，
    前一个单元为离开段，它本身为第一次回试（三类买卖点候选）。返回 dict 列表。"""
    out = []
    n = len(units)
    k = 1
    while k + 2 < n:
        A, C = units[k], units[k + 2]
        zg, zd = min(A["hi"], C["hi"]), max(A["lo"], C["lo"])
        if zg <= zd:
            k += 1
            continue
        mem = [k, k + 1, k + 2]
        m = k + 3
        leave = None
        while m < n:
            u = units[m]
            if u["lo"] <= zg and u["hi"] >= zd:
                mem.append(m); m += 1; continue
            leave = m - 1                                  # 离开段（与中枢有重叠，从中枢内出发）
            if mem[-1] == leave:
                mem.pop()
            break
        gg = max(units[x]["hi"] for x in mem); dd = min(units[x]["lo"] for x in mem)
        out.append({"k0": mem[0], "k1": mem[-1], "zg": zg, "zd": zd, "gg": gg, "dd": dd,
                    "enter": mem[0] - 1, "leave": leave, "pull": (leave + 1) if leave is not None else None,
                    "dir": -units[mem[0]]["dir"]})       # 中枢所在走势方向 = 进入段方向
        if leave is None:
            break
        k = leave + 1
    return out


def area(hist, i0, i1, d):
    a, b = (i0, i1) if i0 <= i1 else (i1, i0)
    x = hist[a:b + 1]
    return float(x[x > 0].sum()) if d == 1 else float(-x[x < 0].sum())


def peak(hist, i0, i1, d):
    a, b = (i0, i1) if i0 <= i1 else (i1, i0)
    x = hist[a:b + 1]
    return float(x.max()) if d == 1 and len(x) else (float(-x.min()) if len(x) else 0.0)


# ---------------------------------------------------------------- 买卖点（只看最后一个端点）
def bsp_last(units, H, hist, dif, last_k, prev_b1, prev_s1, pts=None, level="bi"):
    """返回最后一个端点（pts 序号 last_k）构成的买卖点列表 [(代码, 止损价, 说明)]。
    代码：+1 一买 +4 类一买（盘整背驰） +2 二买 +3 三买；负数为对应卖点。prev_b1/prev_s1：最近的一买/一卖端点 (k, 价格)。"""
    out = []
    if not units or units[-1]["k1"] != last_k:
        return out
    u = units[-1]
    d = u["dir"]                     # 最后单元方向：向下结束 → 看买点；向上结束 → 看卖点
    # 三类：最后单元是某中枢离开后的第一次回试
    for h in H[::-1]:
        if h["pull"] is not None and h["pull"] == len(units) - 1:
            lv = units[h["leave"]]
            if d == -1 and lv["dir"] == 1 and u["lo"] > h["zg"]:
                out.append((3, h["zg"], "三买"))
            if d == 1 and lv["dir"] == -1 and u["hi"] < h["zd"]:
                out.append((-3, h["zd"], "三卖"))
            break
    # 一类 / 类一：B = 最后一个中枢；c 段 = B 的离开段起点 → 当前端点，创新低（高）且力度小
    n = len(units)
    if H and H[-1]["dir"] == d:
        B = dict(H[-1])
        if B["k1"] == n - 1:                       # 最后单元暂时被算进中枢（从中枢内出发）：把它当作离开段 c
            mem = list(range(B["k0"], n - 1))
            if len(mem) >= 3:
                B["k1"] = n - 2
                B["gg"] = max(units[x]["hi"] for x in mem); B["dd"] = min(units[x]["lo"] for x in mem)
            else:
                B = None
        if B is not None:
            c0 = units[B["k1"] + 1]["i0"]; c1 = u["i1"]
            ext = u["p1"]
            new_ext = (ext < B["dd"]) if d == -1 else (ext > B["gg"])
            if new_ext:
                ac = area(hist, c0, c1, d)
                A_ = None
                for h in H[:-1][::-1]:
                    if h["dir"] == d:
                        A_ = h; break
                trend = A_ is not None and ((B["gg"] < A_["dd"]) if d == -1 else (B["dd"] > A_["gg"]))
                macd_ok = (dif[c1] < 0) if d == -1 else (dif[c1] > 0)
                # 原著背驰辅助条件：B 中枢期间 MACD 黄白线回拉 0 轴附近；c 段红绿柱最高（低）点低于比较段（次级别背驰）；
                # 线段级别再看 c 段内部最后一笔是否比前一同向笔弱（次级别笔背驰）
                zb0, zb1 = units[B["k0"]]["i0"], units[B["k1"]]["i1"]

                def _flags(cmp0, cmp1):
                    seg = dif[min(cmp0, c1):c1 + 1]
                    rng_ = float(np.max(np.abs(seg))) if len(seg) else 0.0
                    zz = dif[zb0:zb1 + 1]
                    zero_pull = bool(len(zz) and ((zz.min() < 0 < zz.max()) or (rng_ > 0 and np.min(np.abs(zz)) <= 0.15 * rng_)))
                    pk_c = peak(hist, c0, c1, d); pk_cmp = peak(hist, cmp0, cmp1, d)
                    sub = None
                    if level == "seg" and pts is not None:
                        ke = u["k1"]; ks = units[B["k1"] + 1]["k0"]
                        if ke - 3 >= ks:
                            a_last = area(hist, pts[ke - 1][2], pts[ke][2], d); a_prev = area(hist, pts[ke - 3][2], pts[ke - 2][2], d)
                            beyond = (pts[ke][1] < pts[ke - 2][1]) if d == -1 else (pts[ke][1] > pts[ke - 2][1])
                            sub = bool(beyond and a_last < a_prev)
                        else:
                            sub = False
                    return {"below0": bool(macd_ok), "zero_pull": zero_pull, "bar_peak": bool(pk_c < pk_cmp), "sub_div": sub,
                            "c0": int(c0), "c1": int(c1)}
                if trend:
                    b0 = units[A_["k1"] + 1]["i0"]; b1 = units[B["k0"]]["i0"]
                    ab = area(hist, b0, b1, d)
                    if ab > 0 and ac < ab:
                        out.append((-d, ext, "一买" if d == -1 else "一卖", _flags(b0, b1)))
                else:
                    a0 = units[B["enter"]]["i0"] if B["enter"] >= 0 else units[B["k0"]]["i0"]
                    a1 = units[B["k0"]]["i0"]
                    aa = area(hist, a0, a1, d)
                    if aa > 0 and ac < aa:
                        out.append((-4 * d, ext, "类一买" if d == -1 else "类一卖", _flags(a0, a1)))
    # 二类：一类（类一）端点之后：次级别上涨（下跌）结束、再次下跌（上涨）的那个单元的结束点，且不破一类端点
    def _unit_ending_at(k):
        for x in range(n - 1, -1, -1):
            if units[x]["k1"] == k:
                return x
        return None
    if d == -1 and prev_b1 is not None:
        x = _unit_ending_at(prev_b1[0])
        if x is not None and x + 2 == n - 1 and u["p1"] > prev_b1[1]:
            out.append((2, prev_b1[1], "二买"))
    if d == 1 and prev_s1 is not None:
        x = _unit_ending_at(prev_s1[0])
        if x is not None and x + 2 == n - 1 and u["p1"] < prev_s1[1]:
            out.append((-2, prev_s1[1], "二卖"))
    return [x if len(x) == 4 else (*x, {}) for x in out]


def macd(c):
    s = pd.Series(c)
    dif = (s.ewm(span=12, adjust=False).mean() - s.ewm(span=26, adjust=False).mean()).to_numpy()
    dea = pd.Series(dif).ewm(span=9, adjust=False).mean().to_numpy()
    return dif, 2 * (dif - dea)


def replay(h, l, c, level="bi", window=400, gap=4):
    """逐根回放。返回事件列表 [(K线序号, 代码, 止损价, 说明, 背驰辅助条件 dict, 端点K线序号)]。level: "bi" 笔级别 / "seg" 线段级别。"""
    S = Strokes(gap)
    dif, hist = macd(c)
    events = []
    seen = set()
    last_b1 = last_s1 = None            # (pts 全局序号, 价格)
    for i in range(len(c)):
        if not S.add(i, h[i], l[i]):
            continue
        pts_all = S.pts
        base = max(0, len(pts_all) - window)
        pts = pts_all[base:]
        if level == "bi":
            units = stroke_units(pts)
        else:
            units = segment_units(pts, segments(pts))
        if len(units) < 4:
            continue
        H = hubs(units)
        lk = len(pts) - 1
        pb = (last_b1[0] - base, last_b1[1]) if last_b1 and last_b1[0] >= base else None
        ps = (last_s1[0] - base, last_s1[1]) if last_s1 and last_s1[0] >= base else None
        for code, stop, name, flags in bsp_last(units, H, hist, dif, lk, pb, ps, pts, level):
            key = (base + lk, code, round(pts[lk][1], 6))
            if key in seen:
                continue
            seen.add(key)
            events.append((i, code, stop, name, flags, pts[lk][2]))
            if code in (1, 4):
                last_b1 = (base + lk, pts[lk][1])
            if code in (-1, -4):
                last_s1 = (base + lk, pts[lk][1])
    return events, S
