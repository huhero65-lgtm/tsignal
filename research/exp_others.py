"""其余四个分（回归、形态、背驰、筹码）重新研究（2026-11-30）。

  python research/exp_others.py

每个分先测线上算法，再按成熟做法改：
- 回归：布林带 %B（20, 2）回到带内、Connors RSI(2)、KDJ 的 J 值拐头、BIAS6 乖离，均值回归派常用"极端 + 拐头确认"；
  另试线上算法加拐头确认、只用区间位置。
- 形态：权重不变但用连续的区间位置代替"高位 / 低位"开关；形态必须和分型同时出现；只用量价形态；只用K线形态。
- 背驰：chan.py 的背驰度量（峰值 / 全部面积 / 斜率 / 平均成交额）、比例 0.9、要求先有中枢；位置由"加分"改为"相乘"。
- 筹码：区间位置和获利盘的权重 25/75、75/25；获利盘换成偏离平均成本。

检验同 exp_chip.py / exp_mature.py：自选 10 只三组 + 全市场科创创业、主板各 300 只两段，
3 档相同频率平均 + 各分的线上阈值，都和随机做T比。
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
import indicators.core as C  # noqa: E402
import exp_chip as X  # noqa: E402
import exp_mature as M  # noqa: E402

TH = {"回归": (70, -40), "形态": (45, -20), "背驰": (50, -50), "筹码": (45, -30), "缠论": (40, -40)}


def _hl(pos):
    return np.clip((pos - 0.5) * 2, 0, 1), np.clip((0.5 - pos) * 2, 0, 1)


def build(F):
    g = F["g"]
    o, h, l, c, v = (g[k].to_numpy(np.float64) for k in ("open", "high", "low", "close", "amount"))
    s = pd.Series
    pos = F["pos60"]; hi, lo = _hl(pos)
    V = {("缠论", "缠论 v2（主指标，对照）"): F["chan_v2"]}
    # ---------- 回归 ----------
    V[("回归", "线上：乖离0.5 + RSI0.3 + 区间位置0.2")] = np.nan_to_num(C.score_meanrev(g))
    up_turn = c < np.r_[c[0], c[:-1]]                 # 拐头：收盘比昨天低（看顶）/ 高（看底）
    dn_turn = c > np.r_[c[0], c[:-1]]
    mr = np.nan_to_num(C.score_meanrev(g))
    V[("回归", "线上 + 拐头确认")] = np.where(mr > 0, mr * up_turn, mr * dn_turn)
    V[("回归", "只用区间位置")] = 100 * (pos - 0.5) * 2
    ma = s(c).rolling(20).mean(); sd = s(c).rolling(20).std()
    pb = np.nan_to_num(((c - (ma - 2 * sd)) / (4 * sd)).to_numpy(), nan=0.5)
    pb1 = np.r_[0.5, pb[:-1]]
    t = (pb1 > 1) & (pb <= 1); b = (pb1 < 0) & (pb >= 0)      # 前一天在带外、今天回到带内
    V[("回归", "布林带：出带后回到带内")] = 100 * (X.decay(t.astype(float)) - X.decay(b.astype(float)))
    V[("回归", "布林带 %B 连续")] = np.clip(100 * (pb - 0.5) * 1.6, -100, 100)
    d = s(c).diff(); up = d.clip(lower=0).ewm(alpha=0.5, adjust=False).mean(); dn = (-d).clip(lower=0).ewm(alpha=0.5, adjust=False).mean()
    rsi2 = np.nan_to_num((100 - 100 / (1 + up / dn.replace(0, np.nan))).to_numpy(), nan=50)
    V[("回归", "Connors RSI(2)")] = np.clip((rsi2 - 50) * 2, -100, 100)
    llv, hhv = s(l).rolling(9).min(), s(h).rolling(9).max()
    rsv = ((c - llv) / (hhv - llv).replace(0, np.nan) * 100).fillna(50)
    kk = rsv.ewm(alpha=1 / 3, adjust=False).mean(); dd = kk.ewm(alpha=1 / 3, adjust=False).mean(); j = (3 * kk - 2 * dd).to_numpy()
    j1 = np.r_[50, j[:-1]]
    t = (j1 > 100) & (j < j1); b = (j1 < 0) & (j > j1)
    V[("回归", "KDJ：J 超 100 / 低于 0 后拐头")] = 100 * (X.decay(t.astype(float)) - X.decay(b.astype(float)))
    ma6 = s(c).rolling(6).mean().to_numpy()
    bias6 = np.nan_to_num((c - ma6) / np.where(F["atr"] > 0, F["atr"], np.nan))
    V[("回归", "BIAS6（ATR 倍数）")] = np.clip(bias6 / 2 * 100, -100, 100)
    V[("回归", "BIAS6 × 区间位置")] = np.clip(np.where(bias6 > 0, bias6 * hi, bias6 * lo) / 1.5 * 100, -100, 100)
    # ---------- 形态 ----------
    V[("形态", "线上")] = np.nan_to_num(C.score_pattern(g))
    tsum = sum(g[k].astype(float).to_numpy() * w for k, w in C.PAT_T.items())
    bfree = g.B_limitdown_rev.astype(float).to_numpy() * 30 + g.B_limitup_pullback.astype(float).to_numpy() * 25
    bsum = sum(g[k].astype(float).to_numpy() * w for k, w in C.PAT_B.items()) - bfree
    V[("形态", "连续区间位置代替高低位开关")] = np.clip(tsum * hi - (bsum * lo + bfree), -100, 100)
    fr_t = X.decay(F["T_chan"]); fr_b = X.decay(F["B_chan"])
    V[("形态", "形态 + 分型同时出现")] = np.clip(tsum * hi * (fr_t > 0) - bsum * lo * (fr_b > 0), -100, 100)
    volk_t = ["T_volfall", "T_voldiv", "T_maxvol"]; volk_b = ["B_volrise_q", "B_voldiv", "B_minvol"]
    vt = sum(g[k].astype(float).to_numpy() * C.PAT_T[k] for k in volk_t); vb = sum(g[k].astype(float).to_numpy() * C.PAT_B[k] for k in volk_b)
    V[("形态", "只用量价形态（放量阴线 / 量价背离 / 天量地量）")] = np.clip(vt * hi - vb * lo, -100, 100) * 1.5
    kt_ = sum(g[k].astype(float).to_numpy() * C.PAT_T[k] for k in C.PAT_T if k not in volk_t)
    kb_ = sum(g[k].astype(float).to_numpy() * C.PAT_B[k] for k in C.PAT_B if k not in volk_b and k not in ("B_limitdown_rev", "B_limitup_pullback"))
    V[("形态", "只用K线形态（强分型 / 影线 / 吞没 / MACD背离）")] = np.clip(kt_ * hi - kb_ * lo, -100, 100) * 1.5
    # ---------- 背驰 ----------
    V[("背驰", "线上（MACD 同色面积 0.8，60 + 位置 30）")] = np.nan_to_num(C.score_chan2(g))
    pos_dev_hi = np.nan_to_num(hi * 0.5 + np.clip(g.dev20.to_numpy() / 3, 0, 1) * 0.5)
    pos_dev_lo = np.nan_to_num(lo * 0.5 + np.clip(-g.dev20.to_numpy() / 3, 0, 1) * 0.5)
    for name, mid in (("面积", 0), ("峰值", 1), ("全部面积", 2), ("平均成交额", 6), ("斜率", 4)):
        for ratio in (0.8, 0.9):
            for zs in (False, True):
                a, b = M.chan_ev(h, l, c, v, mid, ratio, zs, 1.0, 4)
                ta, ba = (a == 1).astype(float), (b == 1).astype(float)
                tag = f"{name} {ratio}{' 要中枢' if zs else ''}"
                V[("背驰", f"{tag}：60 + 位置 30")] = np.clip(X.decay(ta * (60 + 30 * pos_dev_hi)) - X.decay(ba * (60 + 30 * pos_dev_lo)), -100, 100)
                V[("背驰", f"{tag}：100 × 区间位置")] = np.clip(100 * (X.decay(ta) * hi - X.decay(ba) * lo), -100, 100)
    # ---------- 筹码 ----------
    w_ = F["win"]
    for wp in (0.25, 0.5, 0.75):
        hh = wp * hi + (1 - wp) * np.clip((w_ - 0.5) * 2, 0, 1); ll = wp * lo + (1 - wp) * np.clip((0.5 - w_) * 2, 0, 1)
        nm = "线上（区间位置 / 获利盘各半）" if wp == 0.5 else f"区间位置 {int(wp * 100)}% / 获利盘 {int((1 - wp) * 100)}%"
        V[("筹码", nm)] = _chan_loc(F, hh, ll)
    cd = F["cdev"]
    V[("筹码", "区间位置 / 偏离平均成本各半")] = _chan_loc(F, 0.5 * hi + 0.5 * np.clip(cd / 3, 0, 1), 0.5 * lo + 0.5 * np.clip(-cd / 3, 0, 1))
    return V


def _chan_loc(F, hh, ll):
    t = X.decay(F["T_chan"]) * hh + X.decay(F["T_chan"] * 0.3 * F["T_k23"])
    b = X.decay(F["B_chan"]) * ll + X.decay(F["B_chan"] * 0.3 * F["B_k23"])
    return np.clip(100 * (t - b), -100, 100)


def main():
    watch = X.watch_data(); mk = X.market_data()
    print("数据就绪", flush=True)
    for d in [watch] + list(mk.values()):
        for A in d.values():
            A["V"] = build(A["F"])
    f5 = {c: A for c, A in watch.items() if A["group"] == "first5"}
    n5 = {c: A for c, A in watch.items() if A["group"] == "new5"}
    rows = []
    for key in next(iter(watch.values()))["V"]:
        fam, name = key
        sw = {c: A["V"][key] for c, A in watch.items()}
        sm = {k: {c: A["V"][key] for c, A in v.items()} for k, v in mk.items()}
        for fq in [(0.05, 0.15), (0.03, 0.10), (0.07, 0.20), "线上阈值"]:
            th = TH[fam] if fq == "线上阈值" else X.thq(sw, f5, "2020-07-01", "2023-12-31", *fq)
            row = {"分": fam, "算法": name, "频率": fq if isinstance(fq, str) else f"{int(fq[0] * 100)}%/{int(fq[1] * 100)}%"}
            rng = np.random.default_rng(8)
            for col, stocks, a, b in (("选参", f5, "2020-07-01", "2023-12-31"), ("验证A", f5, "2024-01-02", "2026-11-26"),
                                      ("验证B", n5, "2000-01-01", "2026-11-26")):
                r, nn = X.evaluate(stocks, a, b, sw, th)
                row[col + "比随机"] = r - X.evaluate_rand(stocks, a, b, sw, th, rng, reps=3)
                if col == "验证A":
                    row["对数/年"] = nn
            mm = []
            for k, stocks in mk.items():
                thm = TH[fam] if fq == "线上阈值" else X.thq(sm[k], stocks, "2019-01-01", "2020-12-31", *fq)
                for a, b in (("2019-01-01", "2020-12-31"), ("2021-01-01", "2023-12-29")):
                    r, _ = X.evaluate(stocks, a, b, sm[k], thm)
                    mm.append(r - X.evaluate_rand(stocks, a, b, sm[k], thm, rng, reps=1))
            row["全市场比随机"] = float(np.mean(mm))
            rows.append({k: (round(v, 2) if isinstance(v, float) else v) for k, v in row.items()})
            print(rows[-1], flush=True)
    pd.DataFrame(rows).to_csv("/home/claude/w10/others_results.csv", index=False)


if __name__ == "__main__":
    main()
