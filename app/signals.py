"""买卖信号状态机（规则见 docs/strategy.md 第 3 节）。

双向做T，每只股票 × 每个指标一份状态，一次只做一对：
- 空闲（idle）：分数 ≥ 卖出阈值 → 卖出，开正T（先卖后买）；分数 ≤ 底部阈值 → 买入，开反T（先买后卖）。
- 正T 进行中（short）：等买回。分数 ≤ 底部阈值（底部）/ 收盘 ≤ 回补价（止盈）/ 收盘 ≥ 止损价（止损）/ 满最长天数（超时）。
- 反T 进行中（long）：等卖出。分数 ≥ 卖出阈值（顶部）/ 收盘 ≥ 止盈价（止盈）/ 收盘 ≤ 止损价（止损）/ 满最长天数（超时）。
- 平仓当天不开新的一对。开仓后的一整轮用开仓当天的参数快照。
纯函数：输入一只股票的日K、ATR、该指标分数，输出全部信号和最后的状态。
"""
import math
from dataclasses import asdict, dataclass, field

RULES_VERSION = 3          # 1：只做正T；2：正T + 反T（2026-11-27）；3：缠论加“涨离 10 日线太远先卖”（2026-12-08）
# 涨太远：指标空闲、分数没到阈值，但收盘高于 10 日线这么多 → 开正T；收盘回到 10 日线 × 1.01 以内买回（止盈），
# 止损 / 超时 / 看底分数和普通正T 一样。回测见 docs/strategy.md 4.26。只对下面的指标、从 EXT_FROM 起生效（不改写以前的信号）。
EXT = {"chan": 0.15}
EXT_FROM = "2026-12-08"
EXT_BACK = 1.01
REASON_NAMES = {"bottom": "底部", "top": "顶部", "tp": "止盈", "sl": "止损", "timeout": "超时"}
DIRECTION_NAMES = {"short": "正T", "long": "反T"}
STATE_NAMES = {"idle": "空闲", "short": "正T 等待买回", "long": "反T 等待卖出"}


@dataclass
class Event:
    idx: int
    date: str
    side: str            # sell | buy
    pair_no: int
    score: float
    close: float
    reason: str = ""     # 平仓原因 bottom / top / tp / sl / timeout；开仓为空
    atr: float = None    # 开仓信号：当天 ATR
    base: float = None   # 开仓后次日开盘价（基准价）
    tp_price: float = None
    sl_price: float = None
    next_open: float = None
    direction: str = "short"   # short 正T | long 反T
    role: str = "open"         # open 开仓 | close 平仓
    params: dict = field(default_factory=dict)

    def as_dict(self):
        return asdict(self)


@dataclass
class State:
    state: str = "idle"
    pair_no: int = 0
    open: Event = None
    days_used: int = 0

    def as_dict(self):
        d = {"state": self.state, "pair_no": self.pair_no, "days_used": self.days_used}
        if self.open:
            s = self.open
            d.update(open_date=s.date, direction=s.direction, base=s.base, atr=s.atr, tp_price=s.tp_price,
                     sl_price=s.sl_price, max_days=s.params.get("max_days"), params=s.params)
        return d


def _ok(x):
    return x is not None and not (isinstance(x, float) and math.isnan(x))


def replay(dates, o, c, atr, score, indicator, params_at, start=0):
    """从第 start 根K线开始，以“空闲”起步逐日推进。

    params_at(date) 返回当天生效的参数 dict：thresholds{k:[卖出, 底部]}, tp_atr, sl_atr, max_days。
    返回 (events, state)。
    """
    n = len(dates)
    ext = EXT.get(indicator)
    ma10 = None
    if ext:
        cc = [float(x) for x in c]
        ma10 = [sum(cc[i - 9:i + 1]) / 10 if i >= 9 else float("nan") for i in range(n)]
    st = State()
    events = []
    last_close = -1
    cache = {}

    def P(d):
        if d not in cache:
            cache[d] = params_at(d)
        return cache[d]

    for t in range(start, n):
        if st.state in ("short", "long"):
            op = st.open
            pr = op.params
            if op.base is None:                 # 开仓信号次日：用开盘价定基准价和止盈 / 止损价
                op.base = op.next_open = float(o[t])
                if st.state == "short":
                    op.tp_price = op.base - pr["tp_atr"] * op.atr
                    op.sl_price = op.base + pr["sl_atr"] * op.atr
                else:
                    op.tp_price = op.base + pr["tp_atr"] * op.atr
                    op.sl_price = op.base - pr["sl_atr"] * op.atr
            if pr.get("ext") and ma10 is not None and _ok(ma10[t]):
                op.tp_price = ma10[t] * EXT_BACK         # 回补价跟着 10 日线走
            st.days_used = t - op.idx
            s = score[t]
            reason = ""
            if st.state == "short":
                if _ok(s) and s <= pr["bottom"]:
                    reason = "bottom"
                elif c[t] <= op.tp_price:
                    reason = "tp"
                elif c[t] >= op.sl_price:
                    reason = "sl"
            else:
                if _ok(s) and s >= pr["sell"]:
                    reason = "top"
                elif c[t] >= op.tp_price:
                    reason = "tp"
                elif c[t] <= op.sl_price:
                    reason = "sl"
            if not reason and st.days_used >= pr["max_days"]:
                reason = "timeout"
            if reason:
                ev = Event(t, dates[t], "buy" if st.state == "short" else "sell", st.pair_no,
                           float(s) if _ok(s) else None, float(c[t]), reason, direction=st.state, role="close")
                if t + 1 < n:
                    ev.next_open = float(o[t + 1])
                events.append(ev)
                st = State(pair_no=st.pair_no)
                last_close = t
            continue
        # 空闲：看顶开正T，看底开反T
        if t == last_close or not _ok(score[t]) or not _ok(atr[t]) or atr[t] <= 0:
            continue
        p = P(dates[t])
        s_th, b_th = p["thresholds"][indicator]
        snap = {"sell": s_th, "bottom": b_th, "tp_atr": p["tp_atr"], "sl_atr": p["sl_atr"], "max_days": p["max_days"]}
        if score[t] >= s_th:
            direction, side = "short", "sell"
        elif score[t] <= b_th:
            direction, side = "long", "buy"
        elif ext and dates[t] >= EXT_FROM and _ok(ma10[t]) and c[t] >= ma10[t] * (1 + ext):
            direction, side = "short", "sell"
            snap.update(ext=ext, ext_dist=round(float(c[t] / ma10[t] - 1), 4))
        else:
            continue
        ev = Event(t, dates[t], side, st.pair_no + 1, float(score[t]), float(c[t]),
                   atr=float(atr[t]), direction=direction, role="open", params=snap)
        events.append(ev)
        st = State(direction, st.pair_no + 1, ev, 0)
    return events, st
