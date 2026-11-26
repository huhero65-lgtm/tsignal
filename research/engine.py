"""底仓+机动仓做T模拟引擎（numba）。
规则：t 日收盘出信号，t+1 开盘成交；开盘跌停不能卖，开盘涨停不能买。
股数守恒记账：卖出一份后，买回同样股数；做T的收益体现为现金差。
最终比较：做T账户权益 vs 一直持有的权益，差值 / 初始市值 = 降低的持仓成本。"""
import numpy as np
import pandas as pd
from numba import njit

CAPITAL = 100_000.0     # 每只股票初始市值
COMM = 0.00025          # 佣金
MIN_COMM = 5.0
TRANSFER = 0.00001
SLIP = 0.0005           # 单边滑点（大中盘股，偏保守）


@njit(cache=True)
def _cost(value, is_sell, stamp, slip):
    c = max(MIN_COMM, value * COMM) + value * TRANSFER + value * slip
    if is_sell:
        c += value * stamp
    return c


@njit(cache=True)
def run_stock(o, c, atr, can_sell, can_buy, stamp, sell_sig, buy_sig,
              swing_frac, n_tr, tp_atr, sl_atr, max_days, cooldown, start, end, slip):
    """返回 (做T权益-持有权益)/初始市值, 交易轮数, 盈利轮数"""
    S0 = CAPITAL / c[start]
    q = S0 * swing_frac / n_tr
    sold = np.zeros(n_tr, np.bool_)
    sp = np.zeros(n_tr); sd = np.zeros(n_tr, np.int64); sa = np.zeros(n_tr)
    cash = 0.0
    shares = S0
    last = -10_000
    rounds = 0; wins = 0
    for t in range(start, end):
        j = t + 1
        if j > end:
            break
        # 1) 买回：信号 / 止盈(跌够了) / 止损(卖飞) / 超时
        for k in range(n_tr):
            if not sold[k] or not can_buy[j]:
                continue
            trig = buy_sig[t]
            if tp_atr > 0 and c[t] <= sp[k] - tp_atr * sa[k]:
                trig = True
            if sl_atr > 0 and c[t] >= sp[k] + sl_atr * sa[k]:
                trig = True
            if max_days > 0 and t - sd[k] >= max_days:
                trig = True
            if trig:
                val = q * o[j]
                cash -= val + _cost(val, False, stamp[j], slip)
                shares += q
                sold[k] = False
                rounds += 1
                if o[j] < sp[k] * (1 - 0.003):
                    wins += 1
                last = t
                break  # 一天最多买回一份
        # 2) 卖出
        if sell_sig[t] and can_sell[j] and t - last >= cooldown:
            for k in range(n_tr):
                if not sold[k]:
                    val = q * o[j]
                    cash += val - _cost(val, True, stamp[j], slip)
                    shares -= q
                    sold[k] = True; sp[k] = o[j]; sd[k] = t; sa[k] = atr[t]
                    last = t
                    break
    eq = shares * c[end] + cash
    hold = S0 * c[end]
    return (eq - hold) / CAPITAL, rounds, wins


class Data:
    """把面板整理成按股票的 numpy 数组。"""
    def __init__(self, f):
        self.f = f
        self.codes = f.code.unique()
        self.idx = {}
        pos = 0
        sizes = f.groupby("code", sort=False).size()
        for cd in self.codes:
            n = sizes[cd]
            self.idx[cd] = (pos, pos + n)
            pos += n
        self.o = f.aopen.to_numpy(np.float64)
        self.c = f.aclose.to_numpy(np.float64)
        self.atr = f.atr.fillna(0).to_numpy(np.float64)
        self.can_sell = (~f.open_at_down).to_numpy()
        self.can_buy = (~f.open_at_up).to_numpy()
        self.stamp = np.where(f.date < "2023-08-28", 0.001, 0.0005)
        self.dates = f.date.to_numpy()
        self.group = f.group.to_numpy()


def backtest(D, sell_sig, buy_sig, start_date, end_date, swing_frac=0.4, n_tr=2,
             tp_atr=0.0, sl_atr=0.0, max_days=0, cooldown=1, slip=SLIP):
    sell_sig = np.asarray(sell_sig, np.bool_); buy_sig = np.asarray(buy_sig, np.bool_)
    s_d, e_d = np.datetime64(start_date), np.datetime64(end_date)
    out = []
    for cd in D.codes:
        a, b = D.idx[cd]
        dts = D.dates[a:b]
        ii = np.flatnonzero((dts >= s_d) & (dts <= e_d))
        if len(ii) < 120:
            continue
        st, en = ii[0], ii[-1]
        if D.atr[a + st] == 0:
            continue
        sl = slice(a, b)
        ex, r, w = run_stock(D.o[sl], D.c[sl], D.atr[sl], D.can_sell[sl], D.can_buy[sl], D.stamp[sl],
                             sell_sig[sl], buy_sig[sl], swing_frac, n_tr, tp_atr, sl_atr, max_days,
                             cooldown, st, en, slip)
        years = len(ii) / 244
        out.append((cd, D.group[a], ex, ex / years, r / years, w / max(r, 1)))
    return pd.DataFrame(out, columns=["code", "group", "excess", "ann_excess", "rounds_py", "winrate"])


def summarize(r, name=""):
    g = {"策略": name}
    for grp, x in [("全部", r), ("大盘", r[r.group == "large"]), ("中盘", r[r.group == "mid"])]:
        g[f"{grp}_年化超额均值%"] = round(x.ann_excess.mean() * 100, 2)
        if grp == "全部":
            g["中位数%"] = round(x.ann_excess.median() * 100, 2)
            g["跑赢持有占比"] = round((x.excess > 0).mean(), 3)
            g["每年轮数"] = round(x.rounds_py.mean(), 1)
            g["单轮胜率"] = round(x.winrate.mean(), 3)
    return g
