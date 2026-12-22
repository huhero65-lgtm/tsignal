"""买卖信号状态机：双向成对、与研究回测引擎一致、参数按生效日期。"""
import numpy as np

import indicators as ind
from app import params
from app.signals import replay
from conftest import fake_bars
from research.engine2 import run_pairs

P = {"thresholds": {k: list(v) for k, v in ind.THRESHOLDS.items()}, "tp_atr": 2.0, "sl_atr": 2.0, "max_days": 15}


def _run(seed, k):
    g = ind.compute_all(fake_bars(600, seed))
    o, c, atr = g.open.to_numpy(float), g.close.to_numpy(float), g.atr.to_numpy(float)
    sc = g["score_" + k].to_numpy(float)
    start = int(np.argmax(np.nan_to_num(atr) > 0))
    ev, st = replay(g.date.tolist(), o, c, atr, sc, k, lambda d: P, start)
    return g, ev, st, start


def test_pairs_two_way():
    """一次只做一对：开仓、平仓交替；正T 先卖后买、反T 先买后卖；平仓当天不开新的一对。"""
    total = longs = 0
    for seed in range(6):
        for k in ind.INDICATORS:
            g, ev, st, _ = _run(seed, k)
            total += len(ev)
            for i, e in enumerate(ev):
                assert e.role == ("open" if i % 2 == 0 else "close"), (seed, k, i)
                assert e.pair_no == i // 2 + 1
                if e.role == "open":
                    assert e.side == ("sell" if e.direction == "short" else "buy")
                    longs += e.direction == "long"
                else:
                    op = ev[i - 1]
                    assert e.direction == op.direction and e.side != op.side and e.idx > op.idx
                    assert e.reason in (("bottom", "tp", "sl", "timeout") if op.direction == "short" else ("top", "tp", "sl", "timeout"))
                    assert op.base == g.open.iat[op.idx + 1]                 # 基准价 = 开仓次日开盘
                    sign = -1 if op.direction == "short" else 1
                    assert abs(op.tp_price - (op.base + sign * 2 * op.atr)) < 1e-9
                    assert abs(op.sl_price - (op.base - sign * 2 * op.atr)) < 1e-9
                    assert e.idx - op.idx <= P["max_days"]
            close_days = {e.idx for e in ev if e.role == "close"}
            assert not any(e.role == "open" and e.idx in close_days for e in ev)
            assert st.state == ((ev[-1].direction if ev[-1].role == "open" else "idle") if ev else "idle")
    assert total > 20 and longs > 5


def test_matches_research_engine():
    """不受涨跌停限制时，回放的每一对（方向、开仓、平仓、原因）与双向回测引擎完全一致。"""
    codes = {"bottom": 1, "top": 1, "tp": 2, "sl": 3, "timeout": 4}
    for seed in range(5):
        g = ind.compute_all(fake_bars(600, seed))
        o, c = g.open.to_numpy(float), g.close.to_numpy(float)
        atr = g.atr.fillna(0).to_numpy(float)
        start, end = int(np.argmax(atr > 0)), len(g)
        ok = np.ones(len(g), bool)
        for k in ind.INDICATORS:
            s, b = P["thresholds"][k]
            sc = g["score_" + k].to_numpy(float)
            kinds, opens, closes, _, reasons = run_pairs(o, c, atr, np.nan_to_num(sc, nan=0.0), ok, ok, np.full(len(g), 0.0005),
                                                         float(s), float(b), 2.0, 2.0, P["max_days"], True, True, start, end)
            ev, _ = replay(g.date.tolist(), o, c, g.atr.to_numpy(float), sc, k, lambda d: P, start)
            got = [(-1 if e.direction == "short" else 1, e.idx + 1, x.idx + 1, codes[x.reason])
                   for e, x in zip(ev[0::2], ev[1::2]) if x.idx + 1 < end]
            want = list(zip(kinds.tolist(), opens.tolist(), closes.tolist(), reasons.tolist()))
            assert got == want, (seed, k, got[:3], want[:3])


def test_params_effective_date_does_not_rewrite_history():
    g = ind.compute_all(fake_bars(600, 2))
    o, c, atr = g.open.to_numpy(float), g.close.to_numpy(float), g.atr.to_numpy(float)
    sc = g["score_meanrev"].to_numpy(float)
    dates = g.date.tolist()
    start = int(np.argmax(np.nan_to_num(atr) > 0))
    base, _ = replay(dates, o, c, atr, sc, "meanrev", lambda d: P, start)
    cut = dates[len(dates) // 2]
    strict = {**P, "thresholds": {**P["thresholds"], "meanrev": [101, -100]}}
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
    op = ev[0]                                          # 第一对的开仓
    later = {**P, "max_days": 5, "tp_atr": 0.6, "sl_atr": 0.6}
    ev2, _ = replay(dates, o, c, atr, sc, "composite", lambda d: P if d <= op.date else later, start)
    assert ev2[0].params["max_days"] == P["max_days"]
    assert (ev[1].date, ev[1].reason) == (ev2[1].date, ev2[1].reason)   # 这一轮按开仓当天的参数走完


def test_param_history(env):
    assert params.at("2024-01-01")["thresholds"]["composite"] == [88, -60]
    params.update({"thresholds": {"composite": [95, -60]}, "max_days": 30}, "2024-06-03")
    assert params.at("2024-06-02")["thresholds"]["composite"] == [88, -60]
    assert params.at("2024-06-03")["thresholds"]["composite"] == [95, -60]
    assert params.at("2024-06-03")["max_days"] == 30
    assert params.differs_from_backtest()
    params.reset_to_backtest("2024-07-01")
    assert not params.differs_from_backtest()
    assert params.at("2024-06-10")["max_days"] == 30


def test_chan_ext10_rule():
    """缠论“涨太远”：空闲、分数没到阈值，收盘高于 10 日线 15% 以上 → 开正T；回补价跟 10 日线 × 1.01 走，回到就买回；
    别的指标不受影响；EXT_FROM 之前不生效。"""
    import numpy as np
    from app import signals
    n = 40
    dates = [f"2026-12-{i:02d}" if i <= 31 else f"2027-01-{i - 31:02d}" for i in range(1, n + 1)]
    c = np.array([100.0] * 20 + [100 + 4 * i for i in range(1, 8)] + [128 - 4 * i for i in range(1, 14)])
    o = c.copy()
    atr = np.full(n, 3.0)
    sc = np.zeros(n)
    P = {"thresholds": {"chan": (40, -40), "meanrev": (100, -100)}, "tp_atr": 2.0, "sl_atr": 1.5, "max_days": 15}
    ev, st = signals.replay(dates, o, c, atr, sc, "chan", lambda d: P, 15)
    opens = [e for e in ev if e.role == "open"]
    assert opens and opens[0].side == "sell" and opens[0].params.get("ext") == 0.15
    i0 = opens[0].idx
    ma10 = c[i0 - 9:i0 + 1].mean()
    assert c[i0] >= ma10 * 1.15 and c[i0 - 1] < c[i0 - 10:i0].mean() * 1.15
    closes = [e for e in ev if e.role == "close"]
    assert closes and closes[0].reason == "tp"
    j = closes[0].idx
    assert c[j] <= c[j - 9:j + 1].mean() * 1.01 + 1e-9
    ev2, _ = signals.replay(dates, o, c, atr, sc, "meanrev", lambda d: P, 15)
    assert not ev2
    old = [d.replace("2026-12", "2026-11").replace("2027-01", "2026-12") for d in dates]
    ev3, _ = signals.replay(old[:30], o[:30], c[:30], atr[:30], sc[:30], "chan", lambda d: P, 15)
    assert not [e for e in ev3 if e.idx < 30 and e.date < signals.EXT_FROM]
