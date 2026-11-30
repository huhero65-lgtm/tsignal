"""缠论分本身的改进试验。

  python research/exp_chanscore.py 自选数据目录（daily.parquet） 大样本 tencent_daily_closed.parquet tencent_features.parquet

现在的缠论分 = 包含处理后的分型 × 位置强度（60 日区间位置、偏离 20 日线），3 天衰减。
这里逐项改动（每次只改一样，再试几种组合），在相同的出信号频率下比较信号质量：
- 事件：分型（现在）/ 只算笔的终点 / 只算强分型（确认 K 线收盘越过第一根的低点或高点）
- 加分：背驰（一类买卖点）、二类 / 三类买卖点、前面一段涨跌幅（10 日涨跌 / ATR）、确认 K 线放量
- 位置：窗口 60/20（现在）、30/10；只用区间位置 / 只用均线偏离
频率：看顶取分数最高 5%、看底取最低 15%（与线上 33/−21 相当），另看 3%/10%、7%/20% 两档。
规则：双向做T，止盈 2、止损 1.5 倍 ATR，一轮最长 15 天，次日开盘成交，机动仓 25%。
检验：自选 9 只三组（选参：最早 5 只 2020-07~2023-12；验证 A：同 5 只 2024-01~2026-11；验证 B：后加的 4 只），
大样本 707 只（2023-04~2023-12、2024-01~2026-11）作旁证。
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
import indicators.core as C  # noqa: E402
from engine2 import run_pairs  # noqa: E402
import exp_watch5 as W  # noqa: E402

FREQS = [(0.05, 0.15), (0.03, 0.10), (0.07, 0.20)]


def features(bars):
    """bars: date, open, high, low, close, amount → 缠论分需要的各项。"""
    g = C.base_features(bars)
    h, l, c, v = g.high.to_numpy(float), g.low.to_numpy(float), g.close.to_numpy(float), g.amount.to_numpy(float)
    _, _, kt, kb = C.chan2_events(h, l, c)
    atr = g.atr.to_numpy(float)
    s = pd.Series
    out = {"atr": atr}
    out["T_frac"], out["B_frac"] = g.T_chan.to_numpy(bool), g.B_chan.to_numpy(bool)
    out["T_stroke"], out["B_stroke"] = kt >= 0, kb >= 0
    out["T_div"], out["B_div"] = kt == 1, kb == 1
    out["T_k23"], out["B_k23"] = (kt == 2) | (kt == 3), (kb == 2) | (kb == 3)
    l2, h2 = s(l).shift(2).to_numpy(), s(h).shift(2).to_numpy()
    out["T_strong"] = out["T_frac"] & (c < l2)
    out["B_strong"] = out["B_frac"] & (c > h2)
    for win, dw in ((60, 20), (30, 10)):
        hh, ll = s(h).rolling(win).max().to_numpy(), s(l).rolling(win).min().to_numpy()
        pos = (c - ll) / np.where(hh - ll > 0, hh - ll, np.nan)
        ma = s(c).rolling(dw).mean().to_numpy()
        dev = (c - ma) / np.where(atr > 0, atr, np.nan)
        out[f"hi_pos{win}"] = np.clip((pos - 0.5) * 2, 0, 1); out[f"lo_pos{win}"] = np.clip((0.5 - pos) * 2, 0, 1)
        out[f"hi_dev{dw}"] = np.clip(dev / 3, 0, 1); out[f"lo_dev{dw}"] = np.clip(-dev / 3, 0, 1)
    run = (c - s(c).shift(10).to_numpy()) / np.where(atr > 0, atr, np.nan)
    out["hi_run"], out["lo_run"] = np.clip(run / 6, 0, 1), np.clip(-run / 6, 0, 1)
    vr = v / s(v).rolling(20).mean().to_numpy()
    out["volup"] = np.clip((vr - 1) / 1.5, 0, 1)
    for k in list(out):
        if out[k].dtype != bool:
            out[k] = np.nan_to_num(out[k])
    return out


def decay(x, days):
    if days <= 1:
        return x
    y = x.copy()
    y[1:] = np.maximum(y[1:], 0.6 * x[:-1])
    if days >= 3:
        y[2:] = np.maximum(y[2:], 0.3 * x[:-2])
    return y


def score(F, ev="frac", pos=60, dev=20, w=(0.5, 0.5), run=0.0, vol=0.0, div=0.0, k23=0.0, days=3):
    """缠论分（0~100 看顶为正、看底为负）。位置强度 = w0×区间位置 + w1×均线偏离 + run×前段涨跌 + vol×放量，再乘事件，
    背驰 / 二三类买卖点额外加分。"""
    out = np.zeros(len(F["atr"]))
    for side, sign in (("T", 1), ("B", -1)):
        hl = "hi" if side == "T" else "lo"
        strength = w[0] * F[f"{hl}_pos{pos}"] + w[1] * F[f"{hl}_dev{dev}"] + run * F[f"{hl}_run"] + vol * F["volup"]
        e = {"frac": F[f"{side}_frac"], "stroke": F[f"{side}_stroke"], "strong": F[f"{side}_strong"],
             "frac|stroke": F[f"{side}_frac"] | F[f"{side}_stroke"]}[ev].astype(float)
        bonus = div * F[f"{side}_div"] + k23 * F[f"{side}_k23"]
        # 与线上一致：事件先衰减，再乘当天的位置强度；加分项随事件一起衰减
        x = decay(e, days) * strength + decay(e * bonus, days)
        out += sign * 100 * x
    out = np.clip(out, -200, 200)
    return out


VARIANTS_ROUND2 = {
    "现在（分型 × 位置60/偏离20，3 天衰减）": {},
    "只用区间位置": {"w": (1.0, 0.0)},
    "笔终点 + 背驰 + 前段涨跌": {"ev": "stroke", "div": 0.5, "run": 0.5},
    "区间位置 + 笔终点": {"ev": "stroke", "w": (1.0, 0.0)},
    "区间位置 + 笔终点 + 背驰": {"ev": "stroke", "w": (1.0, 0.0), "div": 0.5},
    "区间位置 + 笔终点 + 背驰 + 前段涨跌": {"ev": "stroke", "w": (1.0, 0.0), "div": 0.5, "run": 0.5},
    "区间位置 + 前段涨跌": {"w": (1.0, 0.0), "run": 0.5},
    "区间位置 + 背驰": {"w": (1.0, 0.0), "div": 0.5},
    "区间位置 + 二三类买卖点": {"w": (1.0, 0.0), "k23": 0.3},
    "区间位置 + 背驰 + 二三类": {"w": (1.0, 0.0), "div": 0.5, "k23": 0.3},
    "区间位置 + 放量": {"w": (1.0, 0.0), "vol": 0.3},
    "区间位置0.7 + 偏离0.3": {"w": (0.7, 0.3)},
    "区间位置 + 背驰（加分 1.0）": {"w": (1.0, 0.0), "div": 1.0},
}

VARIANTS = {
    "现在（分型 × 位置60/偏离20，3 天衰减）": {},
    "只算笔的终点": {"ev": "stroke"},
    "分型或笔终点": {"ev": "frac|stroke"},
    "只算强分型": {"ev": "strong"},
    "+背驰加分": {"div": 0.5},
    "+二三类买卖点加分": {"k23": 0.3},
    "+前段涨跌幅": {"run": 0.5},
    "+放量": {"vol": 0.3},
    "位置窗口 30/10": {"pos": 30, "dev": 10},
    "只用区间位置": {"w": (1.0, 0.0)},
    "只用均线偏离": {"w": (0.0, 1.0)},
    "不衰减（只看当天）": {"days": 1},
    "笔终点 + 背驰 + 前段涨跌": {"ev": "stroke", "div": 0.5, "run": 0.5},
    "分型 + 背驰 + 前段涨跌": {"div": 0.5, "run": 0.5},
    "分型 + 前段涨跌 + 窗口30/10": {"run": 0.5, "pos": 30, "dev": 10},
}


def load_watch(d):
    daily = W.prep_daily(pd.read_parquet(Path(d) / "daily.parquet"))
    prev = {c: dict(zip(g.date, g.rclose.shift(1))) for c, g in daily.groupby("code")}
    first5 = set(pd.read_csv(ROOT / "research/data/watch5.csv").code)
    out = {}
    for code, g in daily.groupby("code"):
        A = W.arrays(g, prev[code])
        A["F"] = features(g[["date", "open", "high", "low", "close", "amount"]].reset_index(drop=True))
        A["group"] = "first5" if code in first5 else "new4"
        out[code] = A
    return out


def load_large(daily_path, feat_path):
    t = pd.read_parquet(daily_path).sort_values(["code", "date"])
    t["amount"] = t.vol * 100 * (t.open + t.high + t.low + t.close) / 4
    f = pd.read_parquet(feat_path).sort_values(["code", "date"])
    f["day"] = f.date.dt.strftime("%Y-%m-%d")
    out = {}
    for code, g in t.groupby("code", sort=False):
        ff = f[f.code == code]
        if len(ff) != len(g):
            continue
        day = ff.day.to_numpy()
        out[code] = {"o": ff.aopen.to_numpy(float), "c": ff.aclose.to_numpy(float), "atr": ff.atr.fillna(0).to_numpy(float),
                     "can_sell": ~ff.open_at_down.to_numpy(bool), "can_buy": ~ff.open_at_up.to_numpy(bool), "day": day,
                     "stamp": np.where(day < "2023-08-28", 0.001, 0.0005), "first_ok": day[0],
                     "F": features(g[["date", "open", "high", "low", "close", "amount"]].reset_index(drop=True))}
    return out


SETS_W = {"选参": ("first5", "2020-07-01", "2023-12-31"), "验证A": ("first5", "2024-01-02", "2026-11-26"),
          "验证B": ("new4", "2000-01-01", "2026-11-26")}
SETS_L = {"大样本2023": ("2023-04-03", "2023-12-29"), "大样本2024-26": ("2024-01-02", "2026-11-26")}


def evaluate(stocks, a, b, scores, th):
    tot, yrs, n = 0.0, 0.0, 0
    for code, A in stocks.items():
        ii = np.flatnonzero((A["day"] >= max(a, A["first_ok"])) & (A["day"] <= b))
        if len(ii) < 40:
            continue
        st, en = int(ii[0]), int(ii[-1]) + 1
        _, _, _, r, _ = run_pairs(A["o"], A["c"], A["atr"], scores[code], A["can_sell"], A["can_buy"], A["stamp"],
                                  th[0], th[1], 2.0, 1.5, 15, True, True, st, en)
        tot += r.sum(); n += len(r); yrs += (en - st) / 242
    return 0.25 * tot / yrs * 100, n / yrs


def main(wd, ld, lf, round2=False):
    global VARIANTS
    if round2:
        VARIANTS = VARIANTS_ROUND2
    watch = load_watch(wd)
    large = load_large(ld, lf)
    print("数据就绪", len(watch), len(large), flush=True)
    rows = []
    for name, kw in VARIANTS.items():
        sw = {c: score(A["F"], **kw) for c, A in watch.items()}
        sl = {c: score(A["F"], **kw) for c, A in large.items()}
        # 阈值按选参集分数分布定
        a, b = SETS_W["选参"][1:]
        sel = np.concatenate([sw[c][(A["day"] >= max(a, A["first_ok"])) & (A["day"] <= b)] for c, A in watch.items() if A["group"] == "first5"])
        nz = sel[sel != 0]
        for qt, qb in FREQS:
            th = (float(np.quantile(nz, 1 - qt)), float(np.quantile(nz, qb)))
            th = (max(th[0], 1e-6), min(th[1], -1e-6))
            row = {"缠论分算法": name, "频率": f"{int(qt * 100)}%/{int(qb * 100)}%", "阈值": f"{th[0]:.0f}/{th[1]:.0f}"}
            for sname, (grp, a2, b2) in SETS_W.items():
                v, n = evaluate({c: A for c, A in watch.items() if A["group"] == grp}, a2, b2, sw, th)
                row[sname] = round(v, 2); row[sname + "对数"] = round(n, 1)
            # 大样本：用大样本 2023 年自己的分布定同频率阈值（不同股票池分数分布不同）
            a3, b3 = SETS_L["大样本2023"]
            sel3 = np.concatenate([sl[c][(A["day"] >= a3) & (A["day"] <= b3)] for c, A in large.items()])
            nz3 = sel3[sel3 != 0]
            th3 = (max(float(np.quantile(nz3, 1 - qt)), 1e-6), min(float(np.quantile(nz3, qb)), -1e-6))
            for sname, (a4, b4) in SETS_L.items():
                v, n = evaluate(large, a4, b4, sl, th3)
                row[sname] = round(v, 2)
            rows.append(row)
            print(row, flush=True)
    pd.DataFrame(rows).to_csv(Path(wd) / ("chanscore_round2.csv" if round2 else "chanscore_results.csv"), index=False)


if __name__ == "__main__":
    main(*sys.argv[1:4], round2=len(sys.argv) > 4 and sys.argv[4] == "round2")
