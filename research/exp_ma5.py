"""“偏离5日线卖出、回落到5日线 / 10日线买回”的正T策略（2026-12-01，用户提的市场做法）。

  python research/exp_ma5.py

规则：股票短期强势时，收盘价偏离 5 日线够远就卖出一部分（正T），等股价回落到 5 日线（或 10 日线）再买回。
- 强势条件：A 均线多头（MA5 > MA10 > MA20 且收盘在 MA20 上方）；B 5 日涨幅 ≥ 10%；C 不要求。
- 偏离：(收盘 − MA5) / ATR ≥ k（k = 1.0 / 1.5 / 2.0），也试按百分比 (收盘 / MA5 − 1) ≥ 5% / 8% / 12%。
- 成交方式两种：
  ① 收盘确认：收盘满足条件 → 次日开盘卖；收盘 ≤ MA5（MA10）→ 次日开盘买回（和系统现在的做法一样）。
  ② 盘中挂单：开盘前就能算出“收盘价到多少时偏离达标”的价位（MA5 含当天价），最高价碰到就按该价卖（高开则按开盘）；
     买回挂在“收盘等于 MA5 / MA10”的价位，最低价碰到就成交（低开则按开盘）。卖出当天不买回（不知道高低点先后）。
- 买回的兜底：最长 15 个交易日（到期按次日开盘买回）；另试“收盘比卖出价高 1.5 倍 ATR 就止损买回”。
- 成本同系统：佣金 0.025%、滑点 0.05%、印花税 0.1%（2023-08-28 后 0.05%）。开盘一字跌停不能卖、一字涨停不能买。
检验：自选 10 只（前 5 只分选参 / 验证A 两段，后 5 只验证B）+ 全市场科创创业、主板各 300 只（2019–2023）；
每个版本都和“同样强势条件下、同样次数随机挑日子卖出、同样方式买回”比，再和缠论 v2 只做正T比。
年降成本 = 机动仓 25% × 每年各轮收益之和（占持仓成本的百分比）。
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from numba import njit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
import exp_chip as X  # noqa: E402
from engine2 import COMM, SLIP, run_pairs  # noqa: E402


@njit(cache=True)
def sim(o, h, l, c, sell_sig, sell_lvl, buy_lvl, buy_close_ok, atr, can_sell, can_buy, stamp,
        intraday, stop_atr, max_days, st, en):
    """正T：返回 (每轮收益数组, 卖出下标, 买回下标, 原因)。原因 1 回到均线，2 止损，3 到期。"""
    n = len(c)
    rets = np.zeros(n); si = np.zeros(n, np.int64); bi = np.zeros(n, np.int64); rs = np.zeros(n, np.int64)
    k = 0
    state = 0; pend_sell = False; pend_buy = False; reason = 0
    sell_px = 0.0; sell_i = 0; base_atr = 0.0
    for i in range(st, en):
        # —— 开盘 / 盘中成交 ——
        if state == 0:
            if pend_sell:
                if can_sell[i]:
                    sell_px = o[i] * (1 - SLIP); sell_i = i; base_atr = atr[i - 1]; state = -1
                pend_sell = False
            elif intraday and sell_sig[i] and can_sell[i] and h[i] >= sell_lvl[i] and atr[i - 1] > 0:
                px = max(o[i], sell_lvl[i])
                sell_px = px * (1 - SLIP); sell_i = i; base_atr = atr[i - 1]; state = -1
                continue                                   # 卖出当天不买回
        elif state == -1:
            filled = False; px = 0.0
            if pend_buy:
                if can_buy[i]:
                    px = o[i]; filled = True
                pend_buy = False
            elif intraday and i > sell_i and l[i] <= buy_lvl[i] and can_buy[i]:
                px = min(o[i], buy_lvl[i]); filled = True; reason = 1
            if filled:
                px = px * (1 + SLIP)
                rets[k] = (sell_px * (1 - COMM - stamp[sell_i]) - px * (1 + COMM)) / sell_px
                si[k] = sell_i; bi[k] = i; rs[k] = reason; k += 1
                state = 0
                continue
        if i == en - 1:
            break
        # —— 收盘判断（次日开盘成交）——
        if state == 0:
            if not intraday and sell_sig[i] and atr[i] > 0:
                pend_sell = True
        elif state == -1:
            held = i - sell_i
            if not intraday and buy_close_ok[i] and i > sell_i:
                pend_buy = True; reason = 1
            elif stop_atr > 0 and c[i] >= sell_px + stop_atr * base_atr:
                pend_buy = True; reason = 2
            elif held >= max_days:
                pend_buy = True; reason = 3
    return rets[:k], si[:k], bi[:k], rs[:k]


def arrays(A):
    g = A["F"]["g"]
    o, h, l, c = (g[k].to_numpy(np.float64) for k in ("open", "high", "low", "close"))
    s = pd.Series(c)
    ma5, ma10, ma20 = (s.rolling(n).mean().to_numpy() for n in (5, 10, 20))
    s4 = s.rolling(4).sum().shift(1).to_numpy()            # 前 4 天收盘之和（算当天挂单价用）
    s9 = s.rolling(9).sum().shift(1).to_numpy()
    ret5 = c / np.r_[np.full(5, np.nan), c[:-5]] - 1
    return dict(o=o, h=h, l=l, c=c, ma5=ma5, ma10=ma10, ma20=ma20, s4=s4, s9=s9, ret5=ret5, atr=A["atr"])


def strong_mask(D, kind):
    if kind == "均线多头":
        return (D["ma5"] > D["ma10"]) & (D["ma10"] > D["ma20"]) & (D["c"] > D["ma20"])
    if kind == "5日涨≥10%":
        return D["ret5"] >= 0.10
    return np.ones(len(D["c"]), bool)


def signals(D, strong, dev_kind, k, ref, intraday):
    """返回 sell_sig, sell_lvl, buy_lvl, buy_close_ok。盘中模式下 sell_sig[i] 用的是前一天收盘时的强势状态。"""
    c, atr, ma5 = D["c"], D["atr"], D["ma5"]
    with np.errstate(invalid="ignore", divide="ignore"):
        if not intraday:
            dev = (c - ma5) / atr if dev_kind == "ATR" else c / ma5 - 1
            sell_sig = strong & (dev >= k)
            sell_lvl = np.zeros(len(c))
        else:
            a1 = np.r_[np.nan, atr[:-1]]
            if dev_kind == "ATR":       # P − (S4 + P)/5 ≥ k·ATR  →  P ≥ (S4 + 5k·ATR) / 4
                sell_lvl = (D["s4"] + 5 * k * a1) / 4
            else:                       # P ≥ (1+d)(S4+P)/5  →  P ≥ (1+d)·S4 / (4 − d)
                sell_lvl = (1 + k) * D["s4"] / (4 - k)
            sell_sig = np.r_[False, strong[:-1]] & np.isfinite(sell_lvl)
        if ref == "MA5":
            buy_lvl = D["s4"] / 4; buy_close_ok = c <= ma5
        else:
            buy_lvl = D["s9"] / 9; buy_close_ok = c <= D["ma10"]
    return np.nan_to_num(sell_sig).astype(np.bool_), np.nan_to_num(sell_lvl, nan=1e18), np.nan_to_num(buy_lvl, nan=-1.0), np.nan_to_num(buy_close_ok).astype(np.bool_)


def run_set(stocks, a, b, cfg, rng=None, reps=0):
    strong_kind, dev_kind, k, ref, intraday, stop = cfg
    tot, yrs, n, wins, rtot, ns = 0.0, 0.0, 0, 0, 0.0, []
    reasons = np.zeros(4)
    for code, A in stocks.items():
        ii = np.flatnonzero((A["day"] >= max(a, A["first_ok"])) & (A["day"] <= b))
        if len(ii) < 40:
            continue
        st, en = int(ii[0]), int(ii[-1]) + 1
        D = A.setdefault("_D", arrays(A))
        strong = strong_mask(D, strong_kind)
        ss, sl, bl, bc = signals(D, strong, dev_kind, k, ref, intraday)
        r, si, bi, rs = sim(D["o"], D["h"], D["l"], D["c"], ss, sl, bl, bc, D["atr"], A["can_sell"], A["can_buy"], A["stamp"],
                            intraday, stop, 15, st, en)
        tot += r.sum(); n += len(r); wins += int((r > 0).sum()); yrs += (en - st) / 242
        for x in rs:
            reasons[x] += 1
        if reps:
            # 随机对照：在同样的强势日里随机挑同样次数的日子卖出（盘中模式按开盘价卖），买回方式相同
            cand = np.flatnonzero(strong[st:en - 1]) + st
            p = len(r) / max(len(cand), 1)
            for _ in range(reps):
                rs_sig = np.zeros(len(D["c"]), np.bool_)
                rs_sig[cand[rng.random(len(cand)) < p * 1.6]] = True     # 持仓期间信号会被跳过，多给一些让实际次数接近
                if intraday:     # 随机日收盘后决定、次日开盘卖（挂单价设 0 = 按开盘价成交），买回同样盘中挂单
                    rr, _, _, _ = sim(D["o"], D["h"], D["l"], D["c"], np.r_[False, rs_sig[:-1]], np.zeros(len(D["c"])), bl, bc,
                                      D["atr"], A["can_sell"], A["can_buy"], A["stamp"], True, stop, 15, st, en)
                else:
                    rr, _, _, _ = sim(D["o"], D["h"], D["l"], D["c"], rs_sig, sl, bl, bc, D["atr"], A["can_sell"], A["can_buy"],
                                      A["stamp"], False, stop, 15, st, en)
                rtot += rr.sum() / reps
                ns.append(len(rr))
    if not yrs:
        return None
    return {"年降成本%": round(0.25 * tot / yrs * 100, 2), "每年对数/只": round(n / yrs, 1),
            "胜率%": round(wins / n * 100) if n else None, "平均每对%": round(tot / n * 100, 2) if n else None,
            "回到均线%": round(reasons[1] / max(n, 1) * 100), "止损%": round(reasons[2] / max(n, 1) * 100),
            "到期%": round(reasons[3] / max(n, 1) * 100),
            "随机%": round(0.25 * rtot / yrs * 100, 2) if reps else None,
            "随机对数/只": round(np.sum(ns) / reps / yrs, 1) if reps else None}


def chan_short(stocks, a, b):
    tot, yrs, n = 0.0, 0.0, 0
    for code, A in stocks.items():
        ii = np.flatnonzero((A["day"] >= max(a, A["first_ok"])) & (A["day"] <= b))
        if len(ii) < 40:
            continue
        st, en = int(ii[0]), int(ii[-1]) + 1
        _, _, _, r, _ = run_pairs(A["o"], A["c"], A["atr"], A["F"]["chan_v2"], A["can_sell"], A["can_buy"], A["stamp"],
                                  40, -40, 2.0, 1.5, 15, True, False, st, en)
        tot += r.sum(); n += len(r); yrs += (en - st) / 242
    return round(0.25 * tot / yrs * 100, 2), round(n / yrs, 1)


def main():
    watch = X.watch_data()
    f5 = {c: A for c, A in watch.items() if A["group"] == "first5"}
    n5 = {c: A for c, A in watch.items() if A["group"] == "new5"}
    sets = [("自选前5·选参", f5, "2020-07-01", "2023-12-31"), ("自选前5·验证A", f5, "2024-01-01", "2026-11-26"),
            ("自选后5·验证B", n5, "2020-07-01", "2026-11-26")]
    if "--market" in sys.argv:
        mk = X.market_data()
        sets += [("科创创业300", mk["科创创业"], "2019-01-01", "2023-12-31"), ("主板300", mk["主板"], "2019-01-01", "2023-12-31")]
    cfgs = []
    for strong in ("均线多头", "5日涨≥10%", "不限"):
        for dev_kind, ks in (("ATR", (1.0, 1.5, 2.0)), ("%", (0.05, 0.08, 0.12))):
            for k in ks:
                for ref in ("MA5", "MA10"):
                    for intraday in (False, True):
                        for stop in (0.0, 1.5):
                            cfgs.append((strong, dev_kind, k, ref, intraday, stop))
    rng = np.random.default_rng(7)
    rows = []
    for nm, S, a, b in sets:
        cs = chan_short(S, a, b)
        rows.append({"样本": nm, "版本": "缠论v2 只做正T（对照）", "年降成本%": cs[0], "每年对数/只": cs[1]})
        for cfg in cfgs:
            res = run_set(S, a, b, cfg, rng, reps=3)
            if res:
                strong, dev_kind, k, ref, intraday, stop = cfg
                lab = (f"{strong}｜偏离≥{k:g}{'ATR' if dev_kind == 'ATR' else ''}".replace("≥0.", "≥0.") if dev_kind == "ATR"
                       else f"{strong}｜偏离≥{k * 100:.0f}%")
                lab += f"｜回{ref}｜{'盘中挂单' if intraday else '收盘确认'}｜{'止损1.5ATR' if stop else '无止损'}"
                rows.append({"样本": nm, "版本": lab, **res})
        print(nm, "完成", flush=True)
    df = pd.DataFrame(rows)
    out = ROOT / "research/results/ma5_dev.csv"
    df.to_csv(out, index=False)
    print(out)


if __name__ == "__main__":
    main()
