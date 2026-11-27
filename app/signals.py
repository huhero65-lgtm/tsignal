"""买卖信号状态机（规则见 docs/strategy.md 第 3 节）。

每只股票 × 每个指标一份状态，只有“等待卖出 / 等待买入”两种，卖买严格交替。
纯函数：输入一只股票的日K、ATR、该指标分数，输出全部信号和最后的状态。
"""
import math
from dataclasses import asdict, dataclass, field

REASON_NAMES = {"bottom": "底部", "tp": "止盈", "sl": "止损", "timeout": "超时"}


@dataclass
class Event:
    idx: int
    date: str
    side: str            # sell | buy
    pair_no: int
    score: float
    close: float
    reason: str = ""     # 买入原因 bottom / tp / sl / timeout
    atr: float = None    # 卖出信号：当天 ATR
    base: float = None   # 卖出后次日开盘价（基准价）
    tp_price: float = None
    sl_price: float = None
    next_open: float = None
    params: dict = field(default_factory=dict)

    def as_dict(self):
        return asdict(self)


@dataclass
class State:
    state: str = "wait_sell"
    pair_no: int = 0
    sell: Event = None
    days_used: int = 0

    def as_dict(self):
        d = {"state": self.state, "pair_no": self.pair_no, "days_used": self.days_used}
        if self.sell:
            s = self.sell
            d.update(sell_date=s.date, base=s.base, atr=s.atr, tp_price=s.tp_price, sl_price=s.sl_price,
                     max_days=s.params.get("max_days"), params=s.params)
        return d


def _ok(x):
    return x is not None and not (isinstance(x, float) and math.isnan(x))


def replay(dates, o, c, atr, score, indicator, params_at, start=0):
    """从第 start 根K线开始，以“等待卖出”起步逐日推进。

    params_at(date) 返回当天生效的参数 dict：thresholds{k:[卖出, 底部]}, tp_atr, sl_atr, max_days。
    卖出后的一整轮都用卖出当天的参数快照。
    返回 (events, state)。
    """
    n = len(dates)
    st = State()
    events = []
    last_buy = -1
    cache = {}

    def P(d):
        if d not in cache:
            cache[d] = params_at(d)
        return cache[d]

    for t in range(start, n):
        if st.state == "wait_buy":
            sell = st.sell
            if sell.base is None:               # 卖出信号次日：用开盘价定基准价和止盈 / 止损价
                sell.base = sell.next_open = float(o[t])
                sell.tp_price = sell.base - sell.params["tp_atr"] * sell.atr
                sell.sl_price = sell.base + sell.params["sl_atr"] * sell.atr
            st.days_used = t - sell.idx
            reason = ""
            if _ok(score[t]) and score[t] <= sell.params["bottom"]:
                reason = "bottom"
            elif c[t] <= sell.tp_price:
                reason = "tp"
            elif c[t] >= sell.sl_price:
                reason = "sl"
            elif st.days_used >= sell.params["max_days"]:
                reason = "timeout"
            if reason:
                ev = Event(t, dates[t], "buy", st.pair_no, float(score[t]) if _ok(score[t]) else None,
                           float(c[t]), reason)
                if t + 1 < n:
                    ev.next_open = float(o[t + 1])
                events.append(ev)
                st = State(pair_no=st.pair_no)
                last_buy = t
            continue
        # 等待卖出
        if t == last_buy or not _ok(score[t]) or not _ok(atr[t]) or atr[t] <= 0:
            continue
        p = P(dates[t])
        s_th, b_th = p["thresholds"][indicator]
        if score[t] >= s_th:
            snap = {"sell": s_th, "bottom": b_th, "tp_atr": p["tp_atr"], "sl_atr": p["sl_atr"],
                    "max_days": p["max_days"]}
            ev = Event(t, dates[t], "sell", st.pair_no + 1, float(score[t]), float(c[t]),
                       atr=float(atr[t]), params=snap)
            events.append(ev)
            st = State("wait_buy", st.pair_no + 1, ev, 0)
    return events, st
