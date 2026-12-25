"""日K做T（缠论）开仓信号的强弱（2026-12-25 起试运行；研究见 docs/strategy.md 4.53，模型见 app/models/chan_grade.json）。

- 不改信号、不拦截，只在信号旁边标“强 / 中 / 弱”并记下来，以后看实际效果。
- 18 个条件：大盘（全市场等权）离 20 / 60 日线、涨跌、站上 20 日线的家数、波动、离高点；个股涨跌、强弱、波动、放量、位置。岭回归，2016–2023 训练，正T / 反T 各一套。
- 研究里的仓位：弱 0.5、中 1、强 1.5 份。
- 盘中用全市场实时行情拼出今天的大盘；行情不够 3000 只、或本地日K不是上一个交易日的，就不标，不拿旧数据凑。
"""
import datetime as dt
import json
import logging
from pathlib import Path

import numpy as np
import pandas as pd

from . import db, market

log = logging.getLogger(__name__)
_M = json.loads((Path(__file__).parent / "models" / "chan_grade.json").read_text())
NAMES = _M["names"]
GRADES = ("弱", "中", "强")
SIZE = {"弱": 0.5, "中": 1.0, "强": 1.5}
MIN_STOCKS = 3000


def market_feats(rets, above):
    """rets：逐日等权涨跌（最后一个是要算的那天）；above：当天站上 20 日线的家数占比。"""
    x = pd.Series(np.cumprod(1 + np.nan_to_num(np.asarray(rets, float))))
    if len(x) < 61:
        raise ValueError("大盘历史不够 61 天")
    v = lambda s: float(s.iloc[-1])      # noqa: E731
    return {"mkt_ma20": v(x / x.rolling(20).mean() - 1), "mkt_ma60": v(x / x.rolling(60).mean() - 1), "mkt_r5": v(x.pct_change(5)), "mkt_r20": v(x.pct_change(20)),
            "breadth": float(above), "mkt_vol": v(x.pct_change().rolling(20).std()), "mkt_dd": v(x / x.rolling(60).max() - 1)}


def market_now(date, live):
    """date 当天的大盘特征。live=True 用实时行情拼今天，否则本地日K必须已经有 date。取不到就抛 ValueError。"""
    from . import factors, quotes
    P = factors.FxPanel(upto=date)
    if live and P.dates[-1] == date:                            # 收盘任务已经写过今天：盘中口径只用到昨天
        keep = P.T - 1
    else:
        keep = P.T
    want = str(market.prev_trading_day(dt.date.fromisoformat(date))) if live else date
    if str(P.dates[keep - 1]) != want:
        raise ValueError(f"本地日K到 {P.dates[keep - 1]}，需要 {want}")
    C, U = P.close[:keep], P.U[:keep]
    pc = np.vstack([np.full((1, P.N), np.nan), C[:-1]])
    with np.errstate(all="ignore"):
        r = np.nanmean(np.where(U, np.clip(C / pc - 1, -.21, .21), np.nan)[1:], axis=1)
    if not live:
        last, ok, hist = C[-1], U[-1], C[-20:]
    else:
        qs = quotes.get([s for s, u in zip(P.syms, U[-1]) if u])
        rt = np.full(P.N, np.nan)
        for j, s in enumerate(P.syms):
            q = qs.get(s) or {}
            if U[-1, j] and q.get("price") and q.get("prev_close") and not q.get("halted") and str(q.get("time") or "")[:10] == date:
                rt[j] = q["price"] / q["prev_close"] - 1
        ok = np.isfinite(rt)
        if ok.sum() >= MIN_STOCKS:
            r = np.r_[r, np.clip(rt[ok], -.21, .21).mean()]
        last = C[-1] * (1 + rt); hist = np.vstack([C[-19:], last])
    if ok.sum() < MIN_STOCKS:
        raise ValueError(f"全市场只有 {int(ok.sum())} 只有行情")
    ma = hist.mean(axis=0); ok = ok & np.isfinite(ma)
    return market_feats(r, (last[ok] > ma[ok]).mean())


def stock_feats(b, score, mkt):
    """b：到当天为止的日K（盘中最后一根是按现价估的，成交额已折算成全天）。"""
    c, h, lo, am = (b[k].astype(float).reset_index(drop=True) for k in ("close", "high", "low", "amount"))
    if len(c) < 121:
        raise ValueError("日K不够 121 根")
    pc = c.shift(1); r = c.pct_change(); v = lambda s: float(s.iloc[-1])      # noqa: E731
    atr = pd.concat([h - lo, (h - pc).abs(), (lo - pc).abs()], axis=1).max(axis=1).rolling(20).mean()
    hi, lw = c.rolling(60).max(), c.rolling(60).min(); r20 = v(c.pct_change(20))
    return {**mkt, "r20": r20, "r60": v(c.pct_change(60)), "rs20": r20 - mkt["mkt_r20"], "atr_pct": v(atr / c), "vol_ratio": v(am.rolling(5).mean() / am.rolling(60).mean()),
            "autocorr": v(r.rolling(250, min_periods=120).corr(r.shift(1))), "score": abs(float(score)), "ma10": v(c / c.rolling(10).mean() - 1), "dd60": v(c / hi - 1),
            "pos60": v((c - lw) / (hi - lw)), "r5": v(c.pct_change(5))}


def grade(side, f):
    """(强 / 中 / 弱, 模型预计每轮收益)。"""
    m = _M["side"][side]; x = np.array([f[k] for k in NAMES], float)
    z = np.nan_to_num((np.clip(x, m["lo"], m["hi"]) - m["mu"]) / m["sd"]); p = m["b0"] + float(z @ np.array(m["b"]))
    return GRADES[int(np.searchsorted(m["cut"], p))], p


def record(date, slot, items):
    """items：[(symbol, side, score, 日K)]，只传开仓信号。存 chan_grade，返回标了几个。"""
    items = [x for x in items if x[2] is not None]
    if not items:
        return 0
    mkt = market_now(date, slot != "close"); rows = []
    for s, side, sc, b in items:
        try:
            f = stock_feats(b, sc, mkt); g, p = grade(side, f)
        except ValueError as e:
            log.info("强弱没标 %s：%s", s, e)
            continue
        rows.append((date, slot, s, side, g, p, json.dumps({k: None if f[k] != f[k] else round(f[k], 5) for k in NAMES})))
    with db.tx() as cx:
        cx.execute("DELETE FROM chan_grade WHERE date=? AND slot=?", (date, slot))
        cx.executemany("INSERT INTO chan_grade(date,slot,symbol,side,grade,pred,feats) VALUES(?,?,?,?,?,?,?)", rows)
    return len(rows)


def of(date):
    """{(symbol, side): {grade, slot, ma60}}：盘中最后一场优先，没有才用收盘的。"""
    out = {}
    for r in db.q("SELECT * FROM chan_grade WHERE date=? ORDER BY CASE slot WHEN 'close' THEN 0 WHEN '11:00' THEN 1 ELSE 2 END", (date,)):
        out[(r["symbol"], r["side"])] = {"grade": r["grade"], "slot": r["slot"], "ma60": json.loads(r["feats"]).get("mkt_ma60")}
    return out


def track(rounds):
    """模拟记账里标过强弱的每一轮（按开仓当天 14:30 那场）：各档轮数和平均，等份与按强弱分份的平均（含进行中）。"""
    G = {(r["symbol"], r["date"], r["side"]): r["grade"] for r in db.q("SELECT * FROM chan_grade WHERE slot='14:30'")}
    x = [(g, r["ret"]) for r in rounds if (g := G.get((r["symbol"], r["d0"], "sell" if r["direction"] == "short" else "buy")))]
    if not x:
        return None
    w = [SIZE[g] for g, _ in x]
    return {"n": len(x), "by": {k: {"n": len(v), "avg": sum(v) / len(v) if v else None} for k in GRADES for v in [[r for g, r in x if g == k]]},
            "equal": sum(r for _, r in x) / len(x), "sized": sum(a * r for a, (_, r) in zip(w, x)) / sum(w)}
