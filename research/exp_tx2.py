"""自选做T补充规则（2026-12-08，依据 12-02~12-08 自选股复盘）。都是正T（先卖后买回），只在缠论空闲时开：
  X15  收盘高于 10 日线 15% 以上（涨太远）→ 次日开盘卖出
  X20  同上，20%
  GD   高开低走：开盘高于昨收 1% 以上、收阴、收在当天振幅最低 15% 以内 → 次日开盘卖出
买回：回到 10 日线 × 1.01（每天按前一天收盘的 10 日线更新，盘中碰到按限价，开盘低于按开盘）；
止损：收盘 ≥ 卖出价 + 1.5×ATR 次日开盘买回；超时 15 天。成本 / 年降成本口径同 exp_sr（机动仓 25%）。
对照：缠论（线上参数）。合计 = 缠论 + 补充规则（补充只在缠论没有进行中的做T时开）。
  python research/exp_tx.py [watch|hot|panel] [股票数]
"""
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import indicators as ind                                       # noqa: E402
from indicators.core import THRESHOLDS, TRACK_PARAMS           # noqa: E402
from research.engine2 import COMM, SLIP, run_pairs             # noqa: E402
import exp_sr as SR                                            # noqa: E402

WATCH = ("301201.SZ 603613.SH 601020.SH 688228.SH 688230.SH 688622.SH 301577.SZ 301611.SZ 300666.SZ 688629.SH "
         "301209.SZ 301095.SZ 301285.SZ 688135.SH 688596.SH 688652.SH 301392.SZ 688757.SH 688502.SH 301307.SZ").split()
SWING, SL_ATR, MAX_DAYS = 0.25, TRACK_PARAMS["sl_atr"], TRACK_PARAMS["max_days"]
RULES = ["X15", "X20", "GD", "X15|GD"]


def sim(g, trig, busy, st, en, close_mode=False, score=None, bot=-40):
    o, h, l, c = (g[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    atr = g["atr"].to_numpy(float)
    m10 = pd.Series(c).rolling(10).mean().to_numpy()
    stamp = np.where(g["date"].astype(str).to_numpy() < "2023-08-28", 0.001, 0.0005)
    pc = np.r_[np.nan, c[:-1]]
    lim = g.attrs["lim"]
    can_sell = ~(o <= pc * (1 - lim)); can_buy = ~(o >= pc * (1 + lim))
    rows, state, pend, E, ei, satr = [], 0, 0, 0.0, 0, 0.0
    for j in range(st, en):
        y = j - 1
        if state == 0:
            if pend == -1 and can_sell[j]:
                E, ei, satr, state, pend = o[j] * (1 - SLIP), j, atr[y], -1, 0
            else:
                pend = 0
                if trig[j] and not busy[j] and atr[j] > 0 and j < en - 1:
                    pend = -1
                continue
        # 持有正T
        if pend in (2, 3, 4):
            if can_buy[j]:
                px = o[j] * (1 + SLIP)
                rows.append((ei, j, (E * (1 - COMM - stamp[ei]) - px * (1 + COMM)) / E, pend)); state = pend = 0
            continue
        if close_mode:
            if j < en - 1 and j >= ei and ((np.isfinite(m10[j]) and c[j] <= m10[j] * 1.01) or (score is not None and score[j] <= bot)):
                pend = 2 if c[j] < E + SL_ATR * satr else 3
                continue
        elif j > ei and np.isfinite(m10[y]):
            t = m10[y] * 1.01
            fill = o[j] if o[j] <= t else (t if l[j] < t else None)
            if fill is not None and (fill != o[j] or can_buy[j]):
                px = fill * (1 + SLIP) if fill == o[j] else fill
                rows.append((ei, j, (E * (1 - COMM - stamp[ei]) - px * (1 + COMM)) / E, 2)); state = pend = 0
                continue
        if j < en - 1:
            if c[j] >= E + SL_ATR * satr:
                pend = 3
            elif j - ei + 1 >= MAX_DAYS:
                pend = 4
    return rows


def run(stocks, tag):
    t0, recs = time.time(), []
    for sym, df in stocks.items():
        if len(df) < 200:
            continue
        g = ind.compute_all(df)
        code = sym.split(".")[0]
        g.attrs["lim"] = 0.195 if code.startswith(("300", "301", "688", "689")) else 0.095
        atr = g["atr"].fillna(0).to_numpy(float)
        st = int(np.argmax(atr > 0)) + 61
        en = len(g)
        if en - st < 120:
            continue
        years = (en - st) / 244
        o, h, l, c = (g[k].to_numpy(float) for k in ("open", "high", "low", "close"))
        pc = np.r_[np.nan, c[:-1]]
        m10 = pd.Series(c).rolling(10).mean().to_numpy()
        lim = g.attrs["lim"]
        can_sell = ~(o <= pc * (1 - lim)); can_buy = ~(o >= pc * (1 + lim))
        stamp = np.where(g["date"].astype(str).to_numpy() < "2023-08-28", 0.001, 0.0005)
        s_th, b_th = THRESHOLDS["chan"]
        sc = np.nan_to_num(g["score_chan"].to_numpy(float), nan=0.0)
        kinds, opens, closes, rets, _ = run_pairs(o, c, atr, sc, can_sell, can_buy, stamp, float(s_th), float(b_th),
                                                  float(TRACK_PARAMS["tp_atr"]), float(SL_ATR), int(MAX_DAYS), True, True, st, en)
        busy = np.zeros(en, bool)
        for oi, ci in zip(opens, closes):
            busy[max(oi - 1, 0):ci + 1] = True          # 信号日到平仓日
        recs.append((tag, sym, "缠论", years, len(rets), float(rets.sum()), float((rets > 0).sum())))
        ext = lambda x: np.nan_to_num(c >= m10 * (1 + x), nan=False)       # noqa: E731
        gd = (o >= pc * 1.01) & (c < o) & (h > l) & ((c - l) <= 0.15 * (h - l))
        trig = {"X15": ext(0.15), "X20": ext(0.20), "GD": np.nan_to_num(gd, nan=False)}
        trig["X15|GD"] = trig["X15"] | trig["GD"]
        nobusy = np.zeros(en, bool)
        for cm in (False, True):
          for k in (["X15"] if cm else RULES):
            for nm, b in ((k + ("·收盘判断" if cm else "") + "（单独）", nobusy), (k + ("·收盘判断" if cm else "") + "（缠论空闲时）", busy)):
                rows = sim(g, trig[k], b, st, en, cm, sc, float(b_th))
                r = np.array([x[2] for x in rows])
                recs.append((tag, sym, nm, years, len(r), float(r.sum()), float((r > 0).sum())))
    R = pd.DataFrame(recs, columns=["sample", "symbol", "rule", "years", "n", "sumret", "wins"])
    print(f"{tag}: {R.symbol.nunique()} 只，{time.time() - t0:.0f} 秒", flush=True)
    return R


def report(R):
    out = []
    ch = R[R.rule == "缠论"].set_index("symbol")
    for rule, r in R.groupby("rule", sort=False):
        yrs = r.years.sum()
        row = {"规则": rule, "股票·年": round(yrs, 1), "每年对数": round(r.n.sum() / yrs, 1),
               "胜率%": round(r.wins.sum() / max(r.n.sum(), 1) * 100, 1),
               "每对平均%": round(r.sumret.sum() / max(r.n.sum(), 1) * 100, 2),
               "年降成本%": round(SWING * r.sumret.sum() / yrs * 100, 2)}
        if "空闲" in rule:
            tot = SWING * (r.set_index("symbol").sumret + ch.sumret) / ch.years * 100
            row["缠论+补充 年降成本%"] = round(SWING * (r.sumret.sum() + ch.sumret.sum()) / yrs * 100, 2)
            row["加了更好的股票"] = f"{int((r.set_index('symbol').sumret > 0).sum())}/{len(r)}"
        out.append(row)
    return pd.DataFrame(out)


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "watch"
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 300
    stocks = SR.load_hot(WATCH) if which == "watch" else SR.load_hot(n=n, seed=7) if which == "hot" else SR.load_panel(n, seed=7)
    R = run(stocks, which)
    rep = report(R)
    out = Path(__file__).resolve().parent / "results"
    rep.to_csv(out / f"tx_summary_{which}.csv", index=False)
    pd.set_option("display.width", 250); pd.set_option("display.max_columns", 20)
    print(rep.to_string(index=False))
