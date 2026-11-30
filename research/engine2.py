"""双向做T回测引擎（正T 先卖后买 + 反T 先买后卖），日K / 60 分钟 / 120 分钟通用。

规则（与线上信号状态机一致，见 docs/strategy.md 第 3 节、第 8 节）：
- 每个指标一次只做一对。空闲时：分数 ≥ 卖出阈值 → 开正T（卖出）；分数 ≤ 底部阈值 → 开反T（买入）。
- 信号在 K 线收盘时判断，下一根 K 线开盘价成交；开盘涨停不能卖、开盘跌停不能买（成交不了就顺延到再下一根）。
- 正T 平仓（买回）：分数 ≤ 底部阈值 / 收盘 ≤ 基准价 − tp×ATR（止盈）/ 收盘 ≥ 基准价 + sl×ATR（止损）/ 满 max_bars 根（超时）。
- 反T 平仓（卖出）：分数 ≥ 卖出阈值 / 收盘 ≥ 基准价 + tp×ATR（止盈）/ 收盘 ≤ 基准价 − sl×ATR（止损）/ 满 max_bars 根（超时）。
- 平仓信号那根 K 线不开新的一对，从下一根起才能开。开仓成交那根收盘起就检查平仓条件；持有根数从开仓信号那根算。
- 基准价 = 开仓那根的开盘价（止盈止损按它算）；收益按含滑点的成交价算。ATR 取开仓信号那根的值。（与 app/signals.py 一致，tests/test_signals.py 核对）

每对收益（含成本）：
- 正T：(卖出净额 − 买回成本) / 卖出价
- 反T：(卖出净额 − 买入成本) / 买入价
成本：佣金万 2.5（双边）、印花税（卖出，2023-08-28 前 0.1%、之后 0.05%）、滑点单边 0.05%。
组合层面：机动仓占 40%，所以年化贡献 ≈ 0.4 × 每年各对收益之和（不计复利）。
"""
import numpy as np
from numba import njit

COMM = 0.00025
SLIP = 0.0005
REASONS = {1: "分数", 2: "止盈", 3: "止损", 4: "超时"}


@njit(cache=True)
def run_pairs(o, c, atr, score, can_sell, can_buy, stamp, sell_th, bot_th, tp, sl, max_bars,
              allow_short, allow_long, st, en):
    """返回 (kinds, opens, closes, rets, reasons)。kind: -1 正T，+1 反T；opens/closes 为成交 K 线下标。"""
    n = len(c)
    kinds = np.zeros(n, np.int64); opens = np.zeros(n, np.int64); closes = np.zeros(n, np.int64)
    rets = np.zeros(n); reasons = np.zeros(n, np.int64)
    k = 0
    state = 0          # 0 空闲；-1 正T 持有中（已卖出，等买回）；+1 反T 持有中（已买入，等卖出）
    pending = 0        # 待成交：-1 开正T 卖出，+1 开反T 买入，-2 平正T 买回，+2 平反T 卖出
    entry_px = 0.0; base = 0.0; entry_i = 0; sig_i = 0; base_atr = 0.0; reason = 0
    for i in range(st, en):
        # 1) 开盘成交上一根的信号
        if pending != 0:
            if pending == -1 and can_sell[i]:
                entry_px = o[i] * (1 - SLIP); base = o[i]; entry_i = i; state = -1; pending = 0
            elif pending == 1 and can_buy[i]:
                entry_px = o[i] * (1 + SLIP); base = o[i]; entry_i = i; state = 1; pending = 0
            elif pending == -2 and can_buy[i]:
                px = o[i] * (1 + SLIP)
                sell_net = entry_px * (1 - COMM - stamp[entry_i])
                rets[k] = (sell_net - px * (1 + COMM)) / entry_px
                kinds[k] = -1; opens[k] = entry_i; closes[k] = i; reasons[k] = reason; k += 1
                state = 0; pending = 0
            elif pending == 2 and can_sell[i]:
                px = o[i] * (1 - SLIP)
                rets[k] = (px * (1 - COMM - stamp[i]) - entry_px * (1 + COMM)) / entry_px
                kinds[k] = 1; opens[k] = entry_i; closes[k] = i; reasons[k] = reason; k += 1
                state = 0; pending = 0
        if pending != 0 or i == en - 1:
            continue
        # 2) 收盘判断
        s = score[i]
        if state == 0:
            if allow_short and s >= sell_th and atr[i] > 0:
                pending = -1; base_atr = atr[i]; sig_i = i
            elif allow_long and s <= bot_th and atr[i] > 0:
                pending = 1; base_atr = atr[i]; sig_i = i
        elif state == -1:
            held = i - sig_i
            if s <= bot_th:
                reason = 1; pending = -2
            elif c[i] <= base - tp * base_atr:
                reason = 2; pending = -2
            elif c[i] >= base + sl * base_atr:
                reason = 3; pending = -2
            elif held >= max_bars:
                reason = 4; pending = -2
        elif state == 1:
            held = i - sig_i
            if s >= sell_th:
                reason = 1; pending = 2
            elif c[i] >= base + tp * base_atr:
                reason = 2; pending = 2
            elif c[i] <= base - sl * base_atr:
                reason = 3; pending = 2
            elif held >= max_bars:
                reason = 4; pending = 2
    return kinds[:k], opens[:k], closes[:k], rets[:k], reasons[:k]


def summarize(kinds, rets, years, swing=0.4):
    out = {}
    for name, m in (("全部", np.ones(len(kinds), bool)), ("正T", kinds == -1), ("反T", kinds == 1)):
        r = rets[m]
        out[name] = {"对数": int(m.sum()), "每年对数": round(m.sum() / years, 1) if years > 0 else 0,
                     "胜率": round(float((r > 0).mean()), 3) if len(r) else None,
                     "平均每对%": round(float(r.mean()) * 100, 2) if len(r) else None,
                     "年化贡献%": round(float(r.sum()) * swing / years * 100, 2) if years > 0 else 0}
    return out


def random_scores(n, p_hi, p_lo, rng):
    """同频随机分数：以 p_hi 概率给 +999（看顶），p_lo 概率给 −999（看底），其余 0。"""
    u = rng.random(n)
    s = np.zeros(n)
    s[u < p_hi] = 999.0
    s[(u >= p_hi) & (u < p_hi + p_lo)] = -999.0
    return s


@njit(cache=True)
def run_pairs_x(o, c, atr, score, can_sell, can_buy, stamp, sell_th, bot_th, tp, sl, max_bars,
                allow_short, allow_long, st, en, fill_close):
    """run_pairs 的扩展版（研究用）：
    - allow_short / allow_long 为逐根数组：这根 K 线收盘时能否开正T / 反T（趋势过滤用）；
    - fill_close=True：信号当根收盘价成交（近似 14:30 估算后尾盘集合竞价执行），否则下一根开盘成交。
    fill_close=False 且 allow 全为 True 时与 run_pairs 完全一致。"""
    n = len(c)
    kinds = np.zeros(n, np.int64); opens = np.zeros(n, np.int64); closes = np.zeros(n, np.int64)
    rets = np.zeros(n); reasons = np.zeros(n, np.int64)
    k = 0
    state = 0
    pending = 0
    entry_px = 0.0; base = 0.0; entry_i = 0; sig_i = 0; base_atr = 0.0; reason = 0
    for i in range(st, en):
        if pending != 0 and not fill_close:
            if pending == -1 and can_sell[i]:
                entry_px = o[i] * (1 - SLIP); base = o[i]; entry_i = i; state = -1; pending = 0
            elif pending == 1 and can_buy[i]:
                entry_px = o[i] * (1 + SLIP); base = o[i]; entry_i = i; state = 1; pending = 0
            elif pending == -2 and can_buy[i]:
                px = o[i] * (1 + SLIP)
                rets[k] = (entry_px * (1 - COMM - stamp[entry_i]) - px * (1 + COMM)) / entry_px
                kinds[k] = -1; opens[k] = entry_i; closes[k] = i; reasons[k] = reason; k += 1
                state = 0; pending = 0
            elif pending == 2 and can_sell[i]:
                px = o[i] * (1 - SLIP)
                rets[k] = (px * (1 - COMM - stamp[i]) - entry_px * (1 + COMM)) / entry_px
                kinds[k] = 1; opens[k] = entry_i; closes[k] = i; reasons[k] = reason; k += 1
                state = 0; pending = 0
        if pending != 0 or i == en - 1:
            continue
        s = score[i]
        act = 0
        if state == 0:
            if allow_short[i] and s >= sell_th and atr[i] > 0:
                act = -1; base_atr = atr[i]; sig_i = i
            elif allow_long[i] and s <= bot_th and atr[i] > 0:
                act = 1; base_atr = atr[i]; sig_i = i
        elif state == -1 and (fill_close or True):
            if not (fill_close and i == entry_i):
                held = i - sig_i
                if s <= bot_th:
                    reason = 1; act = -2
                elif c[i] <= base - tp * base_atr:
                    reason = 2; act = -2
                elif c[i] >= base + sl * base_atr:
                    reason = 3; act = -2
                elif held >= max_bars:
                    reason = 4; act = -2
        elif state == 1:
            if not (fill_close and i == entry_i):
                held = i - sig_i
                if s >= sell_th:
                    reason = 1; act = 2
                elif c[i] >= base + tp * base_atr:
                    reason = 2; act = 2
                elif c[i] <= base - sl * base_atr:
                    reason = 3; act = 2
                elif held >= max_bars:
                    reason = 4; act = 2
        if act == 0:
            continue
        if not fill_close:
            pending = act
            continue
        # 当根收盘成交
        if act == -1:
            entry_px = c[i] * (1 - SLIP); base = c[i]; entry_i = i; state = -1
        elif act == 1:
            entry_px = c[i] * (1 + SLIP); base = c[i]; entry_i = i; state = 1
        elif act == -2:
            px = c[i] * (1 + SLIP)
            rets[k] = (entry_px * (1 - COMM - stamp[entry_i]) - px * (1 + COMM)) / entry_px
            kinds[k] = -1; opens[k] = entry_i; closes[k] = i; reasons[k] = reason; k += 1
            state = 0
        elif act == 2:
            px = c[i] * (1 - SLIP)
            rets[k] = (px * (1 - COMM - stamp[i]) - entry_px * (1 + COMM)) / entry_px
            kinds[k] = 1; opens[k] = entry_i; closes[k] = i; reasons[k] = reason; k += 1
            state = 0
    return kinds[:k], opens[:k], closes[:k], rets[:k], reasons[:k]


@njit(cache=True)
def run_pairs_exit(o, c, atr, score, can_sell, can_buy, stamp, sell_th, bot_th, tp, sl, max_bars, st, en,
                   exit_short, exit_long, use_score_exit):
    """run_pairs 加额外平仓条件（研究用）：exit_short[i] 为真时平正T（买回），exit_long[i] 为真时平反T（卖出），
    在收盘判断、次日开盘成交。use_score_exit=False 时不再用“分数到另一端”平仓。原因码 5 = 结构平仓。"""
    n = len(c)
    kinds = np.zeros(n, np.int64); opens = np.zeros(n, np.int64); closes = np.zeros(n, np.int64)
    rets = np.zeros(n); reasons = np.zeros(n, np.int64)
    k = 0; state = 0; pending = 0
    entry_px = 0.0; base = 0.0; entry_i = 0; sig_i = 0; base_atr = 0.0; reason = 0
    for i in range(st, en):
        if pending != 0:
            if pending == -1 and can_sell[i]:
                entry_px = o[i] * (1 - SLIP); base = o[i]; entry_i = i; state = -1; pending = 0
            elif pending == 1 and can_buy[i]:
                entry_px = o[i] * (1 + SLIP); base = o[i]; entry_i = i; state = 1; pending = 0
            elif pending == -2 and can_buy[i]:
                px = o[i] * (1 + SLIP)
                rets[k] = (entry_px * (1 - COMM - stamp[entry_i]) - px * (1 + COMM)) / entry_px
                kinds[k] = -1; opens[k] = entry_i; closes[k] = i; reasons[k] = reason; k += 1
                state = 0; pending = 0
            elif pending == 2 and can_sell[i]:
                px = o[i] * (1 - SLIP)
                rets[k] = (px * (1 - COMM - stamp[i]) - entry_px * (1 + COMM)) / entry_px
                kinds[k] = 1; opens[k] = entry_i; closes[k] = i; reasons[k] = reason; k += 1
                state = 0; pending = 0
        if pending != 0 or i == en - 1:
            continue
        s = score[i]
        if state == 0:
            if s >= sell_th and atr[i] > 0:
                pending = -1; base_atr = atr[i]; sig_i = i
            elif s <= bot_th and atr[i] > 0:
                pending = 1; base_atr = atr[i]; sig_i = i
        elif state == -1:
            held = i - sig_i
            if use_score_exit and s <= bot_th:
                reason = 1; pending = -2
            elif exit_short[i] and i > sig_i + 1:
                reason = 5; pending = -2
            elif c[i] <= base - tp * base_atr:
                reason = 2; pending = -2
            elif c[i] >= base + sl * base_atr:
                reason = 3; pending = -2
            elif held >= max_bars:
                reason = 4; pending = -2
        elif state == 1:
            held = i - sig_i
            if use_score_exit and s >= sell_th:
                reason = 1; pending = 2
            elif exit_long[i] and i > sig_i + 1:
                reason = 5; pending = 2
            elif c[i] >= base + tp * base_atr:
                reason = 2; pending = 2
            elif c[i] <= base - sl * base_atr:
                reason = 3; pending = 2
            elif held >= max_bars:
                reason = 4; pending = 2
    return kinds[:k], opens[:k], closes[:k], rets[:k], reasons[:k]
