"""缠论分深入试验（第二轮）：以“区间位置 + 二三类买卖点”为基准，逐项改动。

  python research/exp_chanscore2.py 自选数据目录 大样本 daily 大样本 features [阶段: single|surface]

方向：中枢位置、二类 / 三类分开及加分大小、笔的最小间隔（3/4/5）、力度背驰、位置窗口、衰减天数、周线笔方向过滤。
比较方法同 exp_chanscore.py：相同出信号频率（3 档）下比较，自选三组 + 大样本两段；
单项阶段之后，对最好的几个做阈值全组合（64 组）看整片区域。
"""
import itertools
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
import exp_chanscore as X  # noqa: E402
from chan_struct import chan_struct  # noqa: E402

GAPS = (3, 4, 5)
_BASE_FEATURES = X.features          # 原特征函数（main 里会把 X.features 换成扩展版）


def weekly_dir(bars):
    """周线笔方向，映射回日线。只用已经走完的周（当周用上一周的结果），避免看未来。"""
    b = bars.copy()
    b["d"] = pd.to_datetime(b.date)
    b["wk"] = b.d.dt.to_period("W-FRI")
    w = b.groupby("wk").agg(high=("high", "max"), low=("low", "min"), close=("close", "last"))
    if len(w) < 10:
        return np.zeros(len(b), np.int64)
    _, _, _, _, _, _, sd = chan_struct(w.high.to_numpy(float), w.low.to_numpy(float), w.close.to_numpy(float), 4)
    wd = pd.Series(sd, index=w.index).shift(1)           # 上一周走完后的方向
    return b.wk.map(wd).fillna(0).astype(int).to_numpy()


def features2(bars):
    F = _BASE_FEATURES(bars)
    h, l, c = (bars[k].to_numpy(float) for k in ("high", "low", "close"))
    atr = F["atr"]
    a = np.where(atr > 0, atr, np.nan)
    for gap in GAPS:
        tk, bk, ar, sr, zg, zd, sd = chan_struct(h, l, c, gap)
        F[f"tk{gap}"], F[f"bk{gap}"] = tk, bk
        F[f"sr{gap}"], F[f"ar{gap}"] = sr, ar
        if gap == 4:
            F["hi_zs"] = np.nan_to_num(np.clip((c - zg) / a / 3, 0, 1))     # 高出中枢上沿几倍 ATR
            F["lo_zs"] = np.nan_to_num(np.clip((zd - c) / a / 3, 0, 1))     # 低于中枢下沿几倍 ATR
    s = pd.Series
    for win in (40, 90, 120):
        hh, ll = s(h).rolling(win).max().to_numpy(), s(l).rolling(win).min().to_numpy()
        pos = (c - ll) / np.where(hh - ll > 0, hh - ll, np.nan)
        F[f"hi_pos{win}"] = np.nan_to_num(np.clip((pos - 0.5) * 2, 0, 1)); F[f"lo_pos{win}"] = np.nan_to_num(np.clip((0.5 - pos) * 2, 0, 1))
    F["wdir"] = weekly_dir(bars)
    return F


DECAYS = {1: [1.0], 2: [1.0, 0.5], 3: [1.0, 0.6, 0.3], 5: [1.0, 0.8, 0.6, 0.4, 0.2]}


def decay(x, days):
    y = x.copy()
    for j, wgt in enumerate(DECAYS[days][1:], start=1):
        y[j:] = np.maximum(y[j:], wgt * x[:-j])
    return y


def score2(F, loc="pos60", zs_w=0.0, k1=0.0, k2=0.3, k3=0.3, gap=4, spd=0.0, ev="frac", days=3, weekly=False):
    out = np.zeros(len(F["atr"]))
    for side, sign in (("T", 1), ("B", -1)):
        hl = "hi" if side == "T" else "lo"
        kind = F[("tk" if side == "T" else "bk") + str(gap)]
        strength = (1 - zs_w) * F[f"{hl}_{loc}"] + zs_w * F[f"{hl}_zs"]
        if ev == "frac":
            e = F[f"{side}_frac"].astype(float)
        else:                                            # 只算该间隔下的笔终点
            e = (kind >= 0).astype(float)
        bonus = k1 * (kind == 1) + k2 * (kind == 2) + k3 * (kind == 3)
        if spd:
            sr = F[f"sr{gap}"]
            bonus = bonus + spd * ((kind >= 0) & np.isfinite(sr) & (sr < 0.8))
        if weekly:                                       # 周线笔向上不做正T（不看顶），向下不做反T（不看底）
            e = e * ((F["wdir"] != 1) if side == "T" else (F["wdir"] != -1))
        x = decay(e, days) * strength + decay(e * bonus, days)
        out += sign * 100 * x
    return np.clip(out, -200, 200)


BASE = {"loc": "pos60", "k2": 0.3, "k3": 0.3}
SINGLE = {
    "基准：区间位置60 + 二三类各 0.3": {},
    "原线上算法（参照）": None,
    "位置窗口 40": {"loc": "pos40"},
    "位置窗口 90": {"loc": "pos90"},
    "位置窗口 120": {"loc": "pos120"},
    "中枢位置代替区间位置": {"zs_w": 1.0},
    "中枢位置 0.5 + 区间位置 0.5": {"zs_w": 0.5},
    "只加二类（0.3）": {"k3": 0.0},
    "只加三类（0.3）": {"k2": 0.0},
    "二三类各 0.15": {"k2": 0.15, "k3": 0.15},
    "二三类各 0.5": {"k2": 0.5, "k3": 0.5},
    "二三类各 0.8": {"k2": 0.8, "k3": 0.8},
    "再加一类（背驰）0.3": {"k1": 0.3},
    "再加力度背驰 0.3": {"spd": 0.3},
    "笔间隔 3（新笔）": {"gap": 3},
    "笔间隔 5": {"gap": 5},
    "只算笔终点（间隔 4）": {"ev": "stroke"},
    "只算笔终点（间隔 3）": {"ev": "stroke", "gap": 3},
    "衰减 2 天": {"days": 2},
    "衰减 5 天": {"days": 5},
    "不衰减": {"days": 1},
    "周线笔方向过滤": {"weekly": True},
}


def main(wd, ld, lf, stage="single"):
    X.features = features2                        # load_* 里用的特征函数换成扩展版
    watch = X.load_watch(wd)
    large = X.load_large(ld, lf)
    print("数据就绪", flush=True)
    rows = []
    if stage == "single":
        for name, kw in SINGLE.items():
            if kw is None:
                fn = lambda F: X.score(F)
            else:
                p = {**BASE, **kw}
                fn = lambda F, p=p: score2(F, **p)
            sw = {c: fn(A["F"]) for c, A in watch.items()}
            sl = {c: fn(A["F"]) for c, A in large.items()}
            a, b = X.SETS_W["选参"][1:]
            sel = np.concatenate([sw[c][(A["day"] >= max(a, A["first_ok"])) & (A["day"] <= b)] for c, A in watch.items() if A["group"] == "first5"])
            nz = sel[sel != 0]
            a3, b3 = X.SETS_L["大样本2023"]
            sel3 = np.concatenate([sl[c][(A["day"] >= a3) & (A["day"] <= b3)] for c, A in large.items()])
            nz3 = sel3[sel3 != 0]
            for qt, qb in X.FREQS:
                th = (max(float(np.quantile(nz, 1 - qt)), 1e-6), min(float(np.quantile(nz, qb)), -1e-6))
                th3 = (max(float(np.quantile(nz3, 1 - qt)), 1e-6), min(float(np.quantile(nz3, qb)), -1e-6))
                row = {"缠论分算法": name, "频率": f"{int(qt * 100)}%/{int(qb * 100)}%"}
                for sname, (grp, a2, b2) in X.SETS_W.items():
                    v, n = X.evaluate({c: A for c, A in watch.items() if A["group"] == grp}, a2, b2, sw, th)
                    row[sname] = round(v, 2); row[sname + "对数"] = round(n, 1)
                for sname, (a4, b4) in X.SETS_L.items():
                    row[sname] = round(X.evaluate(large, a4, b4, sl, th3)[0], 2)
                rows.append(row)
            print(name, "完成", flush=True)
        pd.DataFrame(rows).to_csv(Path(wd) / "chanscore2_single.csv", index=False)
    else:
        cands = {"原线上算法": None, "基准：区间位置60 + 二三类各 0.3": {}}
        for extra in sys.argv[5:]:
            name, js = extra.split("=", 1)
            cands[name] = eval(js)
        for name, kw in cands.items():
            fn = (lambda F: X.score(F)) if kw is None else (lambda F, p={**BASE, **kw}: score2(F, **p))
            sw = {c: fn(A["F"]) for c, A in watch.items()}
            sl = {c: fn(A["F"]) for c, A in large.items()}
            for s_th, b_th in itertools.product([25, 30, 35, 40, 45, 50, 55, 60], [-15, -20, -25, -30, -35, -40, -45, -50]):
                row = {"算法": name, "卖出": s_th, "底部": b_th}
                for sname, (grp, a, b) in X.SETS_W.items():
                    v, n = X.evaluate({c: A for c, A in watch.items() if A["group"] == grp}, a, b, sw, (float(s_th), float(b_th)))
                    row[sname] = v; row[sname + "对数"] = n
                for sname, (a, b) in X.SETS_L.items():
                    row[sname] = X.evaluate(large, a, b, sl, (float(s_th), float(b_th)))[0]
                rows.append(row)
            print(name, "完成", flush=True)
        pd.DataFrame(rows).to_csv(Path(wd) / "chanscore2_surface.csv", index=False)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) > 4 else "single")
