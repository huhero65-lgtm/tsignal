"""买卖信号状态机：严格交替、与研究回测引擎一致、参数按生效日期。"""
import numpy as np

import indicators as ind
from app import params
from app.signals import replay
from conftest import fake_bars
from research.engine import run_stock

P = {"thresholds": {"composite": [90, -60], "meanrev": [70, -40], "chan": [60, -40], "pattern": [45, -20]},
     "tp_atr": 2.0, "sl_atr": 2.0, "max_days": 40}


def _run(seed, k):
    g = ind.compute_all(fake_bars(600, seed))
    o, c, atr = g.open.to_numpy(float), g.close.to_numpy(float), g.atr.to_numpy(float)
    sc = g["score_" + k].to_numpy(float)
    start = int(np.argmax(np.nan_to_num(atr) > 0))
    ev, st = replay(g.date.tolist(), o, c, atr, sc, k, lambda d: P, start)
    return g, ev, st, start


def test_strict_alternation():
    total = 0
    for seed in range(6):
        for k in ind.INDICATORS:
            g, ev, st, _ = _run(seed, k)
            total += len(ev)
            for i, e in enumerate(ev):
                assert e.side == ("sell" if i % 2 == 0 else "buy"), (seed, k, i)
                assert e.pair_no == i // 2 + 1
                if e.side == "buy":
                    sell = ev[i - 1]
                    assert e.idx > sell.idx
                    assert e.reason in ("bottom", "tp", "sl", "timeout")
                    assert sell.base == g.open.iat[sell.idx + 1]          # 基准价 = 卖出次日开盘
                    assert abs(sell.tp_price - (sell.base - 2 * sell.atr)) < 1e-9
            # 买入当天不会再出卖出信号
            buy_days = {e.idx for e in ev if e.side == "buy"}
            assert not any(e.side == "sell" and e.idx in buy_days for e in ev)
            assert st.state == ("wait_buy" if len(ev) % 2 else "wait_sell")
    assert total > 20


def test_matches_research_engine():
    """在不受涨跌停限制时，回放的买入次数 = 回测引擎的交易轮数。"""
    for seed in range(5):
        g = ind.compute_all(fake_bars(600, seed))
        o, c = g.open.to_numpy(float), g.close.to_numpy(float)
        atr = g.atr.fillna(0).to_numpy(float)
        start, end = int(np.argmax(atr > 0)), len(g) - 1
        ok = np.ones(len(g), bool)
        for k in ind.INDICATORS:
            s, b = P["thresholds"][k]
            sc = g["score_" + k].to_numpy(float)
            _, rounds, _ = run_stock(o, c, atr, ok, ok, np.full(len(g), 0.0005), np.nan_to_num(sc, nan=-999) >= s,
                                     np.nan_to_num(sc, nan=999) <= b, 0.4, 1, 2.0, 2.0, 40, 1, start, end, 0.0005)
            ev, _ = replay(g.date.tolist(), o, c, g.atr.to_numpy(float), sc, k, lambda d: P, start)
            assert len([e for e in ev if e.side == "buy" and e.idx < end]) == rounds, (seed, k)


def test_params_effective_date_does_not_rewrite_history():
    g = ind.compute_all(fake_bars(600, 2))
    o, c, atr = g.open.to_numpy(float), g.close.to_numpy(float), g.atr.to_numpy(float)
    sc = g["score_meanrev"].to_numpy(float)
    dates = g.date.tolist()
    start = int(np.argmax(np.nan_to_num(atr) > 0))
    base, _ = replay(dates, o, c, atr, sc, "meanrev", lambda d: P, start)
    cut = dates[len(dates) // 2]
    strict = {**P, "thresholds": {**P["thresholds"], "meanrev": [99, -40]}}
    ev, _ = replay(dates, o, c, atr, sc, "meanrev", lambda d: P if d < cut else strict, start)
    before = [(e.date, e.side) for e in base if e.date < cut]
    assert [(e.date, e.side) for e in ev if e.date < cut] == before
    # 生效日之后只会更少卖出
    assert len([e for e in ev if e.side == "sell" and e.date >= cut]) <= len(
        [e for e in base if e.side == "sell" and e.date >= cut])


def test_tracking_round_keeps_sell_day_params():
    g = ind.compute_all(fake_bars(600, 4))
    o, c, atr = g.open.to_numpy(float), g.close.to_numpy(float), g.atr.to_numpy(float)
    sc = g["score_composite"].to_numpy(float)
    dates = g.date.tolist()
    start = int(np.argmax(np.nan_to_num(atr) > 0))
    ev, _ = replay(dates, o, c, atr, sc, "composite", lambda d: P, start)
    sell = next(e for e in ev if e.side == "sell")
    later = {**P, "max_days": 5, "tp_atr": 0.6, "sl_atr": 0.6}
    ev2, _ = replay(dates, o, c, atr, sc, "composite", lambda d: P if d <= sell.date else later, start)
    s2 = next(e for e in ev2 if e.side == "sell")
    b1 = next(e for e in ev if e.side == "buy")
    b2 = next(e for e in ev2 if e.side == "buy")
    assert s2.params["max_days"] == 40 and (b1.date, b1.reason) == (b2.date, b2.reason)


def test_param_history(env):
    assert params.at("2024-01-01")["thresholds"]["composite"] == [90, -60]
    params.update({"thresholds": {"composite": [95, -60]}, "max_days": 30}, "2024-06-03")
    assert params.at("2024-06-02")["thresholds"]["composite"] == [90, -60]
    assert params.at("2024-06-03")["thresholds"]["composite"] == [95, -60]
    assert params.at("2024-06-03")["max_days"] == 30
    assert params.differs_from_backtest()
    params.reset_to_backtest("2024-07-01")
    assert not params.differs_from_backtest()
    assert params.at("2024-06-10")["max_days"] == 30
