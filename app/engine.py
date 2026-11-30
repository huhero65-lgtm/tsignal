"""单只股票的计算：日K → 各指标分数 → 回放买卖信号。不碰数据库。"""
import numpy as np
import pandas as pd

import indicators as ind
from indicators import INDICATORS, SIGNAL_NAMES

from . import params
from .signals import replay

TOP_FLAGS = [k for k in SIGNAL_NAMES if k.startswith("T_")]
BOT_FLAGS = [k for k in SIGNAL_NAMES if k.startswith("B_")]


def triggers_of(g, i, side):
    keys = TOP_FLAGS if side == "sell" else BOT_FLAGS
    return [SIGNAL_NAMES[k] for k in keys if k in g.columns and bool(g[k].iat[i])]


def compute(bars, anchor_date, params_at=None):
    """bars: DataFrame(date[str], open, high, low, close, amount)，按日期升序，前复权。

    返回 dict:
      g       带分数的特征表（含 score_<k>）
      start   回放起点下标
      events  {k: [Event]}
      states  {k: State}
    """
    params_at = params_at or params.at
    cols = ["date", "open", "high", "low", "close", "amount"] + (["turnover"] if "turnover" in bars.columns else [])
    df = bars[cols].copy()
    df["date"] = df["date"].astype(str)
    g = ind.compute_all(df)
    dates = g["date"].astype(str).tolist()
    start = int(np.searchsorted(np.array(dates), anchor_date)) if anchor_date else 0
    o, c, atr = g["open"].to_numpy(float), g["close"].to_numpy(float), g["atr"].to_numpy(float)
    events, states = {}, {}
    for k in INDICATORS:
        ev, st = replay(dates, o, c, atr, g["score_" + k].to_numpy(float), k, params_at, start)
        events[k], states[k] = ev, st
    return {"g": g, "start": start, "events": events, "states": states}


def forward_returns(g, idx):
    c = g["close"].to_numpy(float)
    out = {}
    for n in (5, 10, 20):
        out[f"ret{n}"] = float(c[idx + n] / c[idx] - 1) if idx + n < len(c) else None
    return out


def labels(g, k):
    return [ind.label(s, k) for s in g["score_" + k]]


def with_estimated_today(bars, live_row, fraction):
    """盘中估算：用实时价拼一根“今天的估计K线”，成交额按已交易时间比例换算成全天。"""
    row = dict(live_row)
    if row.get("amount") is not None and fraction > 0:
        row["amount"] = float(row["amount"]) / fraction
    b = bars[bars["date"].astype(str) < str(row["date"])]
    return pd.concat([b, pd.DataFrame([row])[b.columns]], ignore_index=True)
