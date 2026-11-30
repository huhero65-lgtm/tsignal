"""单只股票的历史信号回测（“适合 / 谨慎”评估），口径与研究回测一致：
双向做T（正T + 反T，一轮最长 15 个交易日），机动仓 25%，收盘信号次日开盘成交，开盘涨跌停不能成交，含佣金、印花税、滑点。"""
import datetime as dt

import numpy as np

import indicators as ind
from research.engine2 import run_pairs

SWING = 0.25          # 机动仓：持仓的 25%

from . import datasource, db, market, params, store


def _limit_pct(symbol):
    code, ex = symbol.split(".")
    if ex == "BJ":
        return 0.295
    if code.startswith(("300", "301", "688", "689")):
        return 0.195
    return 0.095


def evaluate(symbol, years=4):
    start = market.today() - dt.timedelta(days=int(365.25 * years) + 120)
    bars, meta = datasource.get().daily(symbol, start)
    bars = bars[~bars["is_live"]].drop(columns=["is_live"]).reset_index(drop=True)
    if len(bars) < 200:
        _save(symbol, None, bars)
        return None
    from . import store
    g = ind.compute_all(store.with_turnover(symbol, bars, refresh=False))
    o, c = g["open"].to_numpy(float), g["close"].to_numpy(float)
    atr = g["atr"].fillna(0).to_numpy(float)
    pc = np.r_[np.nan, c[:-1]]
    lim = _limit_pct(symbol)
    can_sell = ~(o <= pc * (1 - lim))
    can_buy = ~(o >= pc * (1 + lim))
    dates = g["date"].astype(str).to_numpy()
    stamp = np.where(dates < "2023-08-28", 0.001, 0.0005)
    first = int(np.argmax(atr > 0)) + 60
    end = len(g) - 1
    if end - first < 120:
        _save(symbol, None, bars)
        return None
    P = params.current()
    out = {}
    for k in ind.INDICATORS:
        s_th, b_th = P["thresholds"][k]
        sc = g["score_" + k].to_numpy(float)
        # 双向做T（正T + 反T），规则与线上信号一致；ann_excess 存“年降成本”：机动仓 25% × 每年各对价差之和
        _, _, _, rets, _ = run_pairs(o, c, atr, np.nan_to_num(sc, nan=0.0), can_sell, can_buy, stamp, float(s_th), float(b_th),
                                     float(P["tp_atr"]), float(P["sl_atr"]), int(P["max_days"]), True, True, first, end + 1)
        yrs = (end - first + 1) / 244
        out[k] = {"start": dates[first], "end": dates[end], "years": round(yrs, 2),
                  "ann_excess": float(SWING * rets.sum() / yrs), "rounds_py": float(len(rets) / yrs),
                  "winrate": float((rets > 0).mean()) if len(rets) else 0.0}
    _save(symbol, out, bars)
    return out


def _save(symbol, out, bars):
    with db.tx() as c:
        c.execute("DELETE FROM evaluation WHERE symbol=?", (symbol,))
        for k, v in (out or {}).items():
            c.execute("INSERT INTO evaluation VALUES(?,?,?,?,?,?,?,?,datetime('now','localtime'))",
                      (symbol, k, v["start"], v["end"], v["years"], v["ann_excess"], v["rounds_py"], v["winrate"]))
        if len(bars):
            c.execute("UPDATE stocks SET first_bar=MIN(COALESCE(first_bar,'9999'),?) WHERE symbol=?",
                      (str(bars["date"].iloc[0]), symbol))


def suitability(symbol, indicator=None):
    """返回 {'verdict': 适合/谨慎/未验证/—, ...}。"""
    indicator = indicator or params.main_indicator()
    st = db.q1("SELECT list_date FROM stocks WHERE symbol=?", (symbol,))
    why = market.unverified_reason(symbol, st and st["list_date"])
    e = db.q1("SELECT * FROM evaluation WHERE symbol=? AND indicator=?", (symbol, indicator))
    if why:
        return {"verdict": "未验证", "reason": why, "eval": e}
    if not e:
        return {"verdict": "—", "reason": "历史数据不足或尚未评估", "eval": None}
    v = "适合" if e["ann_excess"] >= 0 else "谨慎"
    return {"verdict": v, "reason": "" if v == "适合" else "历史上按信号做T没有降低成本", "eval": e}
