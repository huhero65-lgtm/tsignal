"""把单只股票的计算结果写进数据库，以及按股票取数。"""
import json
import logging

import pandas as pd

import indicators as ind
from indicators import INDICATORS

from . import datasource, db, engine, market, params

log = logging.getLogger("tsignal.store")


def ensure_stock(symbol, name=""):
    r = db.q1("SELECT * FROM stocks WHERE symbol=?", (symbol,))
    if r:
        if name and not r["name"]:
            db.ex("UPDATE stocks SET name=? WHERE symbol=?", (name, symbol))
        return r
    anchor = str(market.trading_days_back(market.today(), 250))
    db.ex("INSERT INTO stocks(symbol,name,anchor_date) VALUES(?,?,?)", (symbol, name, anchor))
    return db.q1("SELECT * FROM stocks WHERE symbol=?", (symbol,))


QUANT_POS = ("q_pos", "dbl_pos", "bv_pos")      # 热点主线 / 双涨停 / 底部放量的模拟持仓


def quant_symbols():
    """量化三个模拟账户当前的持仓股（2026-12-23 用户：量化里所有持仓股都要抓日K，个股详情页才看得到）。表还没建的跳过。"""
    out = set()
    for t in QUANT_POS:
        try:
            out |= {r["symbol"] for r in db.q(f"SELECT DISTINCT symbol FROM {t}")}
        except Exception:      # noqa: BLE001
            pass
    return sorted(out)


def universe():
    """所有启用用户自选股和持仓股、加上量化模拟账户持仓股的并集（日K、信号、分钟线都按这个范围更新）。"""
    base = [r["symbol"] for r in db.q(
        "SELECT w.symbol FROM watchlist w JOIN users u ON u.id=w.user_id WHERE u.enabled=1 "
        "UNION SELECT h.symbol FROM holding h JOIN users u ON u.id=h.user_id WHERE u.enabled=1 ORDER BY 1")]
    have = {r["symbol"] for r in db.q("SELECT symbol FROM stocks")}
    extra = [s for s in quant_symbols() if s in have and s not in base]      # 还没补过日K的先由 jobs.ensure_quant_data 补
    return sorted(base + extra)


def load_bars(symbol, start=None):
    rows = db.q("SELECT date,open,high,low,close,amount FROM bars WHERE symbol=? AND date>=? ORDER BY date",
                (symbol, start or "1900-01-01"))
    return pd.DataFrame(rows, columns=["date", "open", "high", "low", "close", "amount"])


def float_shares(symbol, refresh=True):
    """流通股本（股）。refresh 时从实时行情更新；取不到就用库里上次的值。"""
    if refresh:
        try:
            from . import quotes
            q = quotes.get([symbol]).get(symbol) or {}
            fs = q.get("float_shares")
            if fs and fs > 0:
                db.ex("UPDATE stocks SET float_shares=? WHERE symbol=?", (float(fs), symbol))
                return float(fs)
        except Exception:
            pass
    r = db.q1("SELECT float_shares FROM stocks WHERE symbol=?", (symbol,))
    return r["float_shares"] if r and r["float_shares"] else None


def with_turnover(symbol, bars, refresh=True):
    """加换手率列（小数）= 成交量 / 流通股本。成交量由成交额 / 均价还原（成交额本身按 成交量×均价 估算）。
    流通股本只有当前值，历史换手率在解禁前后会偏低；取不到股本时不加，筹码相关分数为 0。"""
    fs = float_shares(symbol, refresh) if symbol else None
    if not fs or bars is None or len(bars) == 0:
        return bars
    b = bars.copy()
    avgp = (b["open"] + b["high"] + b["low"] + b["close"]) / 4
    b["turnover"] = (b["amount"] / avgp / fs).clip(0, 0.9)
    return b


def save_bars(symbol, bars):
    """前复权价会因除权整体变化，所以每次用最新取到的整段覆盖。"""
    if bars.empty:
        return
    lo = str(bars["date"].iloc[0])
    with db.tx() as c:
        c.execute("DELETE FROM bars WHERE symbol=? AND date>=?", (symbol, lo))
        c.executemany("INSERT INTO bars(symbol,date,open,high,low,close,amount) VALUES(?,?,?,?,?,?,?)",
                      [(symbol, str(r.date), r.open, r.high, r.low, r.close, r.amount)
                       for r in bars.itertuples(index=False)])


def fetch(symbol, include_live=False):
    """从数据源取日K（回放起点前留预热）。返回 (bars, meta, live_row)。"""
    st = ensure_stock(symbol)
    start = datasource.fetch_start(st["anchor_date"])
    bars, meta = datasource.get().daily(symbol, start)
    live = None
    if len(bars) and bool(bars["is_live"].iloc[-1]):
        live = bars.iloc[-1][["date", "open", "high", "low", "close", "amount"]].to_dict()
        if not include_live:
            bars = bars.iloc[:-1]
    upd = {}
    if meta.get("name") and meta["name"] != st["name"]:
        upd["name"] = meta["name"]
    if meta.get("list_date") and meta["list_date"] != st["list_date"]:
        upd["list_date"] = meta["list_date"]
    if upd:
        sets = ",".join(f"{k}=?" for k in upd)
        db.ex(f"UPDATE stocks SET {sets} WHERE symbol=?", (*upd.values(), symbol))
    return bars.drop(columns=["is_live"]), meta, live


def _vp_rows(symbol, g, dates, keep=250):
    """量价形态（最近 keep 根）。算不出来不影响算分。"""
    try:
        from .moves import limit_pct
        P = ind.vp_patterns(g, limit_pct(symbol, name_of(symbol)))
    except Exception:       # noqa: BLE001
        log.exception("量价形态 %s", symbol)
        return []
    lo = max(len(dates) - keep, 0)
    return [(symbol, dates[i], k) for k, arr in P.items() for i in range(lo, len(dates)) if arr[i]]


def persist(symbol, bars, res):
    """写分数（收盘口径）、全部信号、当前状态。信号按固定回放起点重算，结果稳定。"""
    g, start, version = res["g"], res["start"], ind.__version__
    dates = g["date"].astype(str).tolist()
    score_rows, sig_rows, track_rows = [], [], []
    for k in INDICATORS:
        sc = g["score_" + k].to_numpy(float)
        for i in range(max(start - 5, 0), len(g)):
            s = sc[i]
            if s != s:
                score_rows.append((symbol, dates[i], k, "close", None, "数据不足", "[]", version))
                continue
            trig = engine.triggers_of(g, i, "sell" if s >= 0 else "buy")
            score_rows.append((symbol, dates[i], k, "close", round(float(s), 2), ind.label(s, k),
                               json.dumps(trig, ensure_ascii=False), version))
        for e in res["events"][k]:
            fr = engine.forward_returns(g, e.idx)
            trig = engine.triggers_of(g, e.idx, e.side) if e.role == "open" else []
            if e.role == "open" and e.params.get("ext"):
                trig = [f"离10日线 +{e.params['ext_dist']:.0%}（涨太远）"] + trig
            sig_rows.append((symbol, e.date, k, e.side, e.pair_no, e.reason, e.score, e.close, e.next_open,
                             e.base, e.atr, e.tp_price, e.sl_price, json.dumps(trig, ensure_ascii=False),
                             fr["ret5"], fr["ret10"], fr["ret20"], version, e.direction, e.role))
        st = res["states"][k].as_dict()
        track_rows.append((symbol, k, st["state"], st.get("open_date"), st.get("direction"), st.get("base"), st.get("atr"),
                           st.get("tp_price"), st.get("sl_price"), st.get("days_used"), st.get("max_days"),
                           json.dumps(st.get("params") or {}, ensure_ascii=False)))
    with db.tx() as c:
        c.execute("DELETE FROM score WHERE symbol=? AND basis='close' AND date>=?",
                  (symbol, dates[max(start - 5, 0)] if dates else "9999"))
        c.executemany("INSERT OR REPLACE INTO score VALUES(?,?,?,?,?,?,?,?)", score_rows)
        c.execute("DELETE FROM signal WHERE symbol=?", (symbol,))
        c.executemany("INSERT INTO signal(symbol,date,indicator,side,pair_no,reason,score,close,next_open,base,atr,"
                      "tp_price,sl_price,triggers,ret5,ret10,ret20,version,direction,role) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      sig_rows)
        c.execute("DELETE FROM track WHERE symbol=?", (symbol,))
        c.executemany("INSERT OR REPLACE INTO track(symbol,indicator,state,sell_date,direction,base,atr,tp_price,sl_price,"
                      "days_used,max_days,params,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,datetime('now','localtime'))",
                      track_rows)
        c.execute("DELETE FROM vp_flag WHERE symbol=?", (symbol,))
        c.executemany("INSERT OR IGNORE INTO vp_flag(symbol,date,key) VALUES(?,?,?)", _vp_rows(symbol, g, dates))
        c.execute("UPDATE stocks SET first_bar=COALESCE(first_bar,?), updated_at=datetime('now','localtime') "
                  "WHERE symbol=?", (dates[0] if dates else None, symbol))


def refresh(symbol, include_live=False):
    """取数 → 计算 → 落库（收盘口径；include_live 时把收盘后的实时蜡烛当作当天K线）。返回最后一根K线日期。"""
    bars, meta, _ = fetch(symbol, include_live=include_live)
    if bars.empty:
        return None
    save_bars(symbol, bars)
    st = db.q1("SELECT anchor_date FROM stocks WHERE symbol=?", (symbol,))
    res = engine.compute(with_turnover(symbol, bars), st["anchor_date"])
    persist(symbol, bars, res)
    return str(bars["date"].iloc[-1])


def expected_date():
    """最近一个应当已有收盘数据的交易日。"""
    n = market.now()
    d = n.date()
    if market.is_trading_day(d) and (n.hour, n.minute) >= (15, 30):
        return d
    return market.prev_trading_day(d) if not market.is_trading_day(d) or (n.hour, n.minute) < (15, 30) else d


def stock_status(symbol, today=None):
    """数据状态：ok / 数据不足 / 未更新。"""
    today = str(today or expected_date())
    last = db.q1("SELECT MAX(date) d, COUNT(*) n FROM bars WHERE symbol=?", (symbol,))
    if not last or not last["d"]:
        return "未更新"
    if last["n"] < 60:
        return "数据不足"
    return "ok" if last["d"] >= today else "未更新"


def name_of(symbol):
    r = db.q1("SELECT name FROM stocks WHERE symbol=?", (symbol,))
    return (r and r["name"]) or market.code_of(symbol)
