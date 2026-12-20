"""量化交易 · 双涨停（第二个模拟账户，和热点主线并行；2026-12-09 起，规则 = docs/strategy.md 4.28 定稿方案）。

账户：归管理员，初始 2000 万，每天收盘任务里结算一次，不接实盘、不推送。
- 选股：主板（60 / 00 开头）、非 ST；连续两个及以上收盘涨停；第一个涨停前一天（起涨点）收盘价 ≤ 30 元、
  总市值 ≤ 200 亿、处在近 1 年（250 个交易日，后复权收盘）区间的下 30%；每个涨停板当天换手 < 10%。
- 观察：连板结束那天（第一天没收盘涨停）起 20 个交易日。还没买时，收盘跌破起涨点 3% 且当天换手 ≥ 连板最大换手 → 放弃。
- 买：股价回到起涨点上方 1.5% 以内（最低价 ≤ 起涨点 × 1.015）之后，某天收盘重新站上 5 日线（前一天在 5 日线下）
  → 当天按收盘价买入（模拟 14:50 买入）。每只 = 净值 × 10%，最多同时 5 只，同一只票不重复买。
- 卖（按当天日K判断，和回测同一顺序；买入当天不卖，T+1）：
  止损：盘中跌破买入价 8% → 按 max(开盘 与 止损价中低的那个, 跌停价) 卖光；一字跌停卖不出，顺延到下一个能卖的交易日开盘卖。
  第一次止盈：盘中涨到买入价 +8% → 卖一半（价格 = max(开盘, 止盈价)），剩下一半的止损提到成本价（保本）。
  第二次止盈：碰到前高（第一个涨停到买入前一天的最高价）→ 卖掉剩下的；还没卖过一半时碰到前高，先卖一半，
  剩下的收盘破 5 日线次日开盘卖。
  时间：买入后 20 个交易日还没碰到前高，第 20 天收盘卖光。
- 记账：不复权真实价格，费用同热点主线账户（佣金万 2.5 最低 5 元、过户费、卖出印花税 0.05%、卖出滑点 0.08%）。

行情：全市场主板实时行情（腾讯）找当天涨停；跟踪中的股票用 quant.fetch_bars 取日K（存 q_bar）。
回测：research/exp_dbl19.py（止损 8% + 带宽 1.5% + 涨 8% 先卖一半），每笔 +1.83%、胜率 58%。
"""
import datetime as dt
import json
import logging
import math
import threading

import numpy as np

from . import db, market, quotes, store

log = logging.getLogger("tsignal.dbl")

NAME = "双涨停"
P = {"init_cash": 20_000_000.0, "slot": 0.10, "max_pos": 5, "max_price": 30.0, "max_cap": 200.0, "low_n": 250, "low_pos": 0.30,
     "board_turn": 10.0, "window": 20, "band": 0.015, "abandon": 0.03, "stop": 0.08, "tp1": 0.08, "hold": 20}
LOT = 100
MIN_UNI = 1000          # 证券列表里主板股票少于这个数说明列表不完整
_lock = threading.RLock()
_boot = {}

SCHEMA = """
CREATE TABLE IF NOT EXISTS dbl_account (       -- 双涨停模拟账户（app/dbl.py）
  id INTEGER PRIMARY KEY, start_date TEXT NOT NULL, init_cash REAL NOT NULL, cash REAL NOT NULL, params TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS dbl_up (            -- 每天收盘涨停的主板股票（找连板用）
  date TEXT NOT NULL, symbol TEXT NOT NULL, PRIMARY KEY (date, symbol)
);
CREATE TABLE IF NOT EXISTS dbl_setup (         -- 连板事件：boarding 连板中 / watch 观察期 / bought / rejected / abandoned / expired / skipped / missed
  id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT NOT NULL, name TEXT NOT NULL DEFAULT '', d1 TEXT NOT NULL, e_date TEXT,
  boards INTEGER NOT NULL DEFAULT 2, p0 REAL, c1 REAL, c2 REAL, price0 REAL, cap0 REAL, pos250 REAL, to_pre REAL, to_max REAL,
  status TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '', near INTEGER NOT NULL DEFAULT 0, left INTEGER, buy_date TEXT,
  updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime')), UNIQUE (symbol, d1)
);
CREATE TABLE IF NOT EXISTS dbl_pos (           -- 持仓（真实股数、含费用的总成本）
  symbol TEXT PRIMARY KEY, setup_id INTEGER, shares INTEGER NOT NULL, cost_total REAL NOT NULL, buy_date TEXT NOT NULL,
  buy_px REAL NOT NULL, hi REAL NOT NULL, t1 INTEGER NOT NULL DEFAULT 0, half INTEGER NOT NULL DEFAULT 0,
  pend INTEGER NOT NULL DEFAULT 0, age INTEGER NOT NULL DEFAULT 1, last_px REAL
);
CREATE TABLE IF NOT EXISTS dbl_trade (
  id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT NOT NULL, symbol TEXT NOT NULL, setup_id INTEGER, side TEXT NOT NULL,
  shares INTEGER NOT NULL, price REAL NOT NULL, amount REAL NOT NULL, fee REAL NOT NULL, pnl REAL NOT NULL DEFAULT 0, reason TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS dbl_nav (
  date TEXT PRIMARY KEY, nav REAL NOT NULL, cash REAL NOT NULL, mv REAL NOT NULL, n_pos INTEGER NOT NULL, sh REAL
);
"""


class DblError(Exception):
    pass


def init():
    with db.tx() as cx:
        cx.executescript(SCHEMA)


# ---------------- 小工具 ----------------
def _main_board(symbol):
    return symbol[:2] in ("60", "00") and symbol.endswith((".SH", ".SZ"))


def _bad_name(name):
    n = (name or "").upper()
    return "ST" in n or "退" in n


def up_price(pc):
    return round(pc * 1.10 + 1e-9, 2)


def down_price(pc):
    return round(pc * 0.90 + 1e-9, 2)


def is_up(c, pc):
    return pc > 0 and c >= up_price(pc) - 0.005


def _one_word_down(bar, pc):
    return bar["high"] is not None and bar["high"] <= down_price(pc) + 0.005


def universe():
    rows = db.q("SELECT symbol, name FROM instrument WHERE kind='stock'")
    return {r["symbol"]: r["name"] for r in rows if _main_board(r["symbol"]) and not _bad_name(r["name"])}


def _bars(symbol, upto):
    from . import quant
    df = quant.bars(symbol, upto)
    return [] if df is None or df.empty else df.to_dict("records")


def _fetch(symbols, lmt):
    if not symbols:
        return 0
    from . import quant
    return quant.fetch_bars(list(symbols), lmt=lmt)


def _fee(amt, sell, slip):
    from . import quant
    return quant._fee(amt, sell, slip)


def account():
    return db.q1("SELECT * FROM dbl_account ORDER BY id LIMIT 1")


def ensure_account(T):
    a = account()
    if a:
        return a
    db.ex("INSERT INTO dbl_account(id,start_date,init_cash,cash,params) VALUES(1,?,?,?,?)",
          (T, P["init_cash"], P["init_cash"], json.dumps(P, ensure_ascii=False)))
    return account()


def _trade(cx, date, symbol, setup_id, side, shares, px, fee, pnl, reason):
    cx.execute("INSERT INTO dbl_trade(date,symbol,setup_id,side,shares,price,amount,fee,pnl,reason) VALUES(?,?,?,?,?,?,?,?,?,?)",
               (date, symbol, setup_id, side, int(shares), round(px, 4), round(shares * px, 2), round(fee, 2), round(pnl, 2), reason))


def _sell(cx, pos, shares, px, date, reason):
    shares = min(int(shares), pos["shares"])
    if shares <= 0:
        return 0.0
    amt = shares * px
    fee = _fee(amt, True, True)
    basis = pos["cost_total"] * shares / pos["shares"]
    _trade(cx, date, pos["symbol"], pos["setup_id"], "sell", shares, px, fee, amt - fee - basis, reason)
    left = pos["shares"] - shares
    if left <= 0:
        cx.execute("DELETE FROM dbl_pos WHERE symbol=?", (pos["symbol"],))
    else:
        cx.execute("UPDATE dbl_pos SET shares=?, cost_total=? WHERE symbol=?", (left, pos["cost_total"] - basis, pos["symbol"]))
    pos["shares"], pos["cost_total"] = max(left, 0), pos["cost_total"] - basis
    cx.execute("UPDATE dbl_account SET cash=cash+? WHERE id=1", (amt - fee,))
    return amt - fee


def _ma5(closes):
    return sum(closes[-5:]) / 5 if len(closes) >= 5 else None


def _float_shares(symbol, q=None):
    q = q or quotes.get([symbol]).get(symbol) or {}
    return q.get("float_shares")


# ---------------- 连板识别和选股 ----------------
def streak_from_bars(bs, i):
    """bs[i] 收盘涨停时，往回找这一轮连板的第一天下标 d1；不是涨停返回 None。"""
    if i < 1 or not is_up(bs[i]["close"], bs[i - 1]["close"]):
        return None
    d1 = i
    while d1 - 1 >= 1 and is_up(bs[d1 - 1]["close"], bs[d1 - 2]["close"]):
        d1 -= 1
    return d1


def evaluate(setup, bs, q):
    """连板结束那天（bs 最后一根是结束日）做选股判断。返回 (ok, 字段 dict, 不通过的原因)。"""
    idx = {b["date"]: k for k, b in enumerate(bs)}
    if setup["d1"] not in idx:
        return False, {}, "日K里找不到第一个涨停"
    d1 = idx[setup["d1"]]
    d0 = d1 - 1
    e = len(bs) - 1
    if d0 < P["low_n"] - 1:
        return False, {}, "上市不满一年，判断不了低位"
    p0 = bs[d0]["close"]
    c1 = bs[d1]["close"]
    c2 = bs[d1 + 1]["close"] if d1 + 1 < len(bs) else c1
    hf = [b["hfq"] if b.get("hfq") else b["close"] for b in bs]
    w = hf[d0 - P["low_n"] + 1:d0 + 1]
    lo, hi = min(w), max(w)
    pos = (hf[d0] - lo) / (hi - lo) if hi > lo else 0.5
    fs = (q or {}).get("float_shares")
    tos = [b["vol"] / fs * 100 for b in bs[d1:e]] if fs else []
    to_max = max(tos) if tos else None
    pre = [b["vol"] / fs * 100 for b in bs[max(0, d0 - 19):d0 + 1]] if fs else []
    to_pre = sum(pre) / len(pre) if pre else None
    cap_now = (q or {}).get("mcap")
    last_c = bs[e]["close"]
    cap0 = cap_now * p0 / last_c if cap_now and last_c else None
    f = {"p0": p0, "c1": c1, "c2": c2, "price0": p0, "cap0": cap0, "pos250": pos, "to_pre": to_pre, "to_max": to_max,
         "boards": e - d1}
    why = []
    if p0 > P["max_price"]:
        why.append(f"起涨价 {p0:.2f} > {P['max_price']:.0f} 元")
    if cap0 is None:
        why.append("取不到市值")
    elif cap0 > P["max_cap"]:
        why.append(f"市值约 {cap0:.0f} 亿 > {P['max_cap']:.0f} 亿")
    if pos > P["low_pos"]:
        why.append(f"不在低位（近 1 年区间 {pos * 100:.0f}% 处）")
    if to_max is None:
        why.append("取不到流通股本，算不了换手")
    elif to_max >= P["board_turn"]:
        why.append(f"涨停当天换手最高 {to_max:.1f}% ≥ {P['board_turn']:.0f}%")
    return not why, f, "；".join(why)


# ---------------- 结算 ----------------
def _prev_trading_day(d):
    return str(market.prev_trading_day(dt.date.fromisoformat(d)))


def _today_ups(T, uni):
    qs = quotes.get(list(uni))
    ups, got = [], 0
    for s, q in qs.items():
        if not q or q.get("halted") or not q.get("time", "").startswith(T):
            continue
        got += 1
        pc, c = q.get("prev_close"), q.get("price")
        if pc and c and is_up(c, pc):
            ups.append(s)
    return ups, got, qs


def settle(T=None, fetch=True):
    """每天收盘后结算一次。返回摘要 dict。"""
    init()
    T = str(T or store.expected_date())
    if not market.is_trading_day(dt.date.fromisoformat(T)):
        return {"skipped": f"{T} 不是交易日"}
    with _lock:
        acc = ensure_account(T)
        if db.q1("SELECT 1 FROM dbl_nav WHERE date=?", (T,)):
            return {"skipped": f"{T} 已结算过"}
        uni = universe()
        if len(uni) < MIN_UNI:
            raise DblError(f"证券列表只有 {len(uni)} 只主板股票，先等列表刷新")
        ups, got, qs = _today_ups(T, uni)
        if got < 0.8 * len(uni):
            raise DblError(f"当天行情只取到 {got}/{len(uni)} 只，稍后重试")
        with db.tx() as cx:
            cx.executemany("INSERT OR IGNORE INTO dbl_up(date,symbol) VALUES(?,?)", [(T, s) for s in ups])
        ups_set = set(ups)
        prev = _prev_trading_day(T)
        prev_ups = {r["symbol"] for r in db.q("SELECT symbol FROM dbl_up WHERE date=?", (prev,))}
        have_prev = bool(prev_ups) or bool(db.q1("SELECT 1 FROM dbl_up WHERE date=? LIMIT 1", (prev,)))
        boarding = {r["symbol"]: r for r in db.q("SELECT * FROM dbl_setup WHERE status='boarding'")}
        # 今天涨停、昨天也涨停（昨天没有记录时全部检查）且还没在跟踪的：新连板
        cand = [s for s in ups if s not in boarding and (s in prev_ups or not have_prev)]
        ended = [s for s in boarding if s not in ups_set]
        watch = [r["symbol"] for r in db.q("SELECT symbol FROM dbl_setup WHERE status='watch'")]
        held = [r["symbol"] for r in db.q("SELECT symbol FROM dbl_pos")]
        if fetch:
            _fetch(set(cand) | set(ended), 300)
            _fetch((set(watch) | set(held)) - set(cand) - set(ended), 40)
        n_new = _new_streaks(T, cand, uni)
        n_watch, n_rej = _end_streaks(T, ended, qs)
        for s in boarding:
            if s in ups_set:
                db.ex("UPDATE dbl_setup SET boards=boards+1, updated_at=datetime('now','localtime') WHERE symbol=? AND status='boarding'", (s,))
        sold = _manage_positions(T)
        bought, events = _scan_watch(T, qs)
        nav = _mark(T)
    return {"date": T, "ups": len(ups), "new": n_new, "watch_new": n_watch, "rejected": n_rej, "bought": bought, "sold": sold,
            "events": events, "nav": nav["nav"], "n_pos": nav["n_pos"]}


def _new_streaks(T, cand, uni):
    n = 0
    for s in cand:
        bs = _bars(s, T)
        if not bs or bs[-1]["date"] != T:
            continue
        d1 = streak_from_bars(bs, len(bs) - 1)
        if d1 is None or len(bs) - 1 - d1 < 1:              # 要两个及以上涨停
            continue
        if d1 - 1 >= 1 and is_up(bs[d1 - 1]["close"], bs[d1 - 2]["close"]):
            continue
        cur = db.ex("INSERT OR IGNORE INTO dbl_setup(symbol,name,d1,boards,status) VALUES(?,?,?,?, 'boarding')",
                    (s, uni.get(s, s[:6]), bs[d1]["date"], len(bs) - d1))
        n += cur.rowcount if hasattr(cur, "rowcount") else 1
    return n


def _end_streaks(T, ended, qs):
    nw = nr = 0
    for s in ended:
        st = db.q1("SELECT * FROM dbl_setup WHERE symbol=? AND status='boarding'", (s,))
        bs = _bars(s, T)
        if not bs or bs[-1]["date"] != T:
            continue                                        # 停牌或没取到：明天再判断
        ok, f, why = evaluate(st, bs, qs.get(s) or {})
        sets = ", ".join(f"{k}=?" for k in f)
        vals = list(f.values())
        if ok:
            db.ex(f"UPDATE dbl_setup SET {sets}, e_date=?, status='watch', left=?, reason='', updated_at=datetime('now','localtime') WHERE id=?",
                  vals + [T, P["window"], st["id"]])
            nw += 1
        else:
            db.ex(f"UPDATE dbl_setup SET {sets + ', ' if sets else ''}e_date=?, status='rejected', reason=?, updated_at=datetime('now','localtime') WHERE id=?",
                  vals + [T, why, st["id"]])
            nr += 1
    return nw, nr


def _scan_watch(T, qs):
    """观察期里的股票：放弃 / 回到起涨点附近 / 站回 5 日线就当天收盘买。"""
    acc = account()
    bought, events = 0, []
    nav = _nav_value(T)
    for st in db.q("SELECT * FROM dbl_setup WHERE status='watch' ORDER BY e_date, id"):
        bs = _bars(st["symbol"], T)
        if not bs or bs[-1]["date"] != T:
            continue                                        # 停牌：不算天数
        b, closes = bs[-1], [x["close"] for x in bs]
        fs = (qs.get(st["symbol"]) or {}).get("float_shares")
        to = b["vol"] / fs * 100 if fs else None
        left = (st["left"] if st["left"] is not None else P["window"]) - 1
        if b["close"] < st["p0"] * (1 - P["abandon"]) and to is not None and st["to_max"] and to >= st["to_max"]:
            db.ex("UPDATE dbl_setup SET status='abandoned', reason=?, left=?, updated_at=datetime('now','localtime') WHERE id=?",
                  (f"{T} 放量（换手 {to:.1f}%）跌破起涨点 3%", left, st["id"]))
            events.append(f"{st['name']} 放量跌破起涨点，放弃")
            continue
        near = st["near"] or (b["low"] <= st["p0"] * (1 + P["band"]))
        m5, m5p = _ma5(closes), _ma5(closes[:-1])
        signal = near and m5 is not None and m5p is not None and b["close"] >= m5 and closes[-2] < m5p
        if signal:
            n_pos = db.q1("SELECT COUNT(*) n FROM dbl_pos")["n"]
            if db.q1("SELECT 1 FROM dbl_pos WHERE symbol=?", (st["symbol"],)):
                why = "已经持有"
            elif n_pos >= P["max_pos"]:
                why = f"已持有 {n_pos} 只，满仓"
            else:
                why = None
            px = b["close"]
            budget = min(nav * P["slot"], acc["cash"])
            shares = int(budget / (px * (1 + 0.0004)) / LOT) * LOT
            if why is None and shares < LOT:
                why = "现金不够一手"
            if why:
                db.ex("UPDATE dbl_setup SET status='skipped', reason=?, left=?, near=1, updated_at=datetime('now','localtime') WHERE id=?",
                      (f"{T} 出买入信号但没买：{why}", left, st["id"]))
                events.append(f"{st['name']} 出信号但{why}")
                continue
            d1i = next((k for k, x in enumerate(bs) if x["date"] == st["d1"]), None)
            hi = max(x["high"] for x in bs[d1i:-1]) if d1i is not None else max(st["c1"], st["c2"])
            amt = shares * px
            fee = _fee(amt, False, False)
            with db.tx() as cx:
                cx.execute("INSERT INTO dbl_pos(symbol,setup_id,shares,cost_total,buy_date,buy_px,hi,last_px) VALUES(?,?,?,?,?,?,?,?)",
                           (st["symbol"], st["id"], shares, amt + fee, T, px, hi, px))
                cx.execute("UPDATE dbl_account SET cash=cash-? WHERE id=1", (amt + fee,))
                _trade(cx, T, st["symbol"], st["id"], "buy", shares, px, fee, 0,
                       f"回到起涨点 {st['p0']:.2f} 附近后收盘站回 5 日线（{m5:.2f}）；止损 {px * (1 - P['stop']):.2f}，"
                       f"+8% 先卖一半 {px * (1 + P['tp1']):.2f}，前高 {hi:.2f}")
                cx.execute("UPDATE dbl_setup SET status='bought', buy_date=?, near=1, left=?, updated_at=datetime('now','localtime') WHERE id=?",
                           (T, left, st["id"]))
            acc = account()
            bought += 1
            events.append(f"买入 {st['name']} {shares} 股 @ {px:.2f}")
            continue
        if left <= 0:
            db.ex("UPDATE dbl_setup SET status='expired', reason=?, left=0, near=?, updated_at=datetime('now','localtime') WHERE id=?",
                  ("20 个交易日内没出买入信号" + ("" if near else "（没回到起涨点附近）"), 1 if near else 0, st["id"]))
            continue
        db.ex("UPDATE dbl_setup SET left=?, near=?, updated_at=datetime('now','localtime') WHERE id=?", (left, 1 if near else 0, st["id"]))
    return bought, events


def _manage_positions(T):
    """按当天日K处理持仓（买入当天不处理）。顺序同回测：顺延的止损 → 止损 → +8% 卖一半 → 前高 → 破 5 日线 → 20 天。"""
    n = 0
    for pos in db.q("SELECT * FROM dbl_pos WHERE buy_date < ?", (T,)):
        bs = _bars(pos["symbol"], T)
        if len(bs) < 2 or bs[-1]["date"] != T:
            continue                                        # 停牌：顺延
        b, pc = bs[-1], bs[-2]["close"]
        o, h, lo, c = b["open"], b["high"], b["low"], b["close"]
        age = pos["age"] + 1
        px0 = pos["buy_px"]
        with db.tx() as cx:
            cx.execute("UPDATE dbl_pos SET age=?, last_px=? WHERE symbol=?", (age, c, pos["symbol"]))
            pos = dict(pos, age=age)
            if pos["pend"]:
                if _one_word_down(b, pc):
                    continue
                reason = "止损（前一天一字跌停卖不出，顺延）" if pos["pend"] == 1 else "破 5 日线（前一天收盘判断）"
                _sell(cx, pos, pos["shares"], max(o, down_price(pc)), T, reason)
                n += 1
                continue
            if not pos["half"]:
                sl = px0 if pos["t1"] else px0 * (1 - P["stop"])
                if lo <= sl:
                    if _one_word_down(b, pc):
                        cx.execute("UPDATE dbl_pos SET pend=1 WHERE symbol=?", (pos["symbol"],))
                        continue
                    _sell(cx, pos, pos["shares"], max(min(o, sl), down_price(pc)), T,
                          "保本止损（已卖过一半）" if pos["t1"] else f"止损（跌破买入价 {P['stop'] * 100:.0f}%）")
                    n += 1
                    continue
                if not pos["t1"] and h >= px0 * (1 + P["tp1"]):
                    q = max(LOT, int(pos["shares"] / 2 / LOT) * LOT) if pos["shares"] > LOT else pos["shares"]
                    _sell(cx, pos, q, max(o, px0 * (1 + P["tp1"])), T, f"涨到买入价 +{P['tp1'] * 100:.0f}%，先卖一半")
                    cx.execute("UPDATE dbl_pos SET t1=1 WHERE symbol=?", (pos["symbol"],))
                    pos["t1"] = 1
                    n += 1
                    if pos["shares"] <= 0:
                        continue
                if h >= pos["hi"]:
                    if pos["t1"]:
                        _sell(cx, pos, pos["shares"], max(o, pos["hi"]), T, f"碰到前高 {pos['hi']:.2f}，卖完")
                        n += 1
                        continue
                    q = max(LOT, int(pos["shares"] / 2 / LOT) * LOT) if pos["shares"] > LOT else pos["shares"]
                    _sell(cx, pos, q, max(o, pos["hi"]), T, f"碰到前高 {pos['hi']:.2f}，先卖一半")
                    cx.execute("UPDATE dbl_pos SET half=1 WHERE symbol=?", (pos["symbol"],))
                    pos["half"] = 1
                    n += 1
            if pos["half"]:
                m5 = _ma5([x["close"] for x in bs])
                if m5 is not None and c < m5:
                    cx.execute("UPDATE dbl_pos SET pend=2 WHERE symbol=?", (pos["symbol"],))
                continue
            if age >= P["hold"]:
                _sell(cx, pos, pos["shares"], c, T, f"{P['hold']} 个交易日没碰到前高，收盘卖")
                n += 1
    return n


def _price_of(symbol, T):
    r = db.q1("SELECT close FROM q_bar WHERE symbol=? AND date<=? ORDER BY date DESC LIMIT 1", (symbol, T))
    return r["close"] if r else None


def _nav_value(T):
    acc = account()
    mv = 0.0
    for p in db.q("SELECT * FROM dbl_pos"):
        px = _price_of(p["symbol"], T) or p["last_px"] or p["buy_px"]
        mv += p["shares"] * px
    return acc["cash"] + mv


def _mark(T):
    acc = account()
    mv, n = 0.0, 0
    for p in db.q("SELECT * FROM dbl_pos"):
        px = _price_of(p["symbol"], T) or p["last_px"] or p["buy_px"]
        mv += p["shares"] * px
        n += 1
    sh = db.q1("SELECT close FROM board_bar WHERE code='IDX000001' AND date=?", (T,))
    nav = acc["cash"] + mv
    db.ex("INSERT OR REPLACE INTO dbl_nav(date,nav,cash,mv,n_pos,sh) VALUES(?,?,?,?,?,?)", (T, nav, acc["cash"], mv, n, sh["close"] if sh else None))
    return {"nav": nav, "n_pos": n}


# ---------------- 启动回补：找最近 20 个交易日内结束的连板 ----------------
def bootstrap(T=None, max_symbols=None):
    """逐只取主板日K（腾讯，40 根）找最近一个月的连板，建立观察名单；同时补最近几天的涨停记录。
    已经过了观察期、或者之前就该出买入信号的，记成 missed，不追买。几千只股票，要十几分钟。"""
    from . import quant
    init()
    T = str(T or store.expected_date())
    uni = universe()
    syms = sorted(uni)[:max_symbols] if max_symbols else sorted(uni)
    _boot.update({"running": True, "done": 0, "total": len(syms), "found": 0, "started": str(market.now())[:19], "error": None})
    found = []
    try:
        for k, s in enumerate(syms):
            _boot["done"] = k + 1
            try:
                rows = [r for r in quant._tx_kline(quant._secid(s), 0, 40) if r[0] <= T]
            except Exception as e:      # noqa: BLE001
                log.info("回补日K失败 %s：%s", s, e)
                continue
            if len(rows) < 25:
                continue
            closes = [r[2] for r in rows]
            dates = [r[0] for r in rows]
            ups = [i for i in range(1, len(rows)) if is_up(closes[i], closes[i - 1])]
            with db.tx() as cx:
                cx.executemany("INSERT OR IGNORE INTO dbl_up(date,symbol) VALUES(?,?)", [(dates[i], s) for i in ups if i >= len(rows) - 5])
            us = set(ups)
            for i in range(2, len(rows)):
                if i in us and i - 1 in us and (i - 2) not in us:
                    e = i + 1
                    while e < len(rows) and e in us:
                        e += 1
                    if e >= len(rows) - P["window"] or e >= len(rows):
                        found.append((s, dates[i - 1]))
        _boot["found"] = len(found)
        if found:
            quant.fetch_bars(sorted({s for s, _ in found}), lmt=300)
        qs = quotes.get(sorted({s for s, _ in found}))
        made = 0
        for s, d1 in found:
            bs = _bars(s, T)
            idx = {b["date"]: k for k, b in enumerate(bs)}
            if d1 not in idx:
                continue
            i1 = idx[d1]
            e = i1
            while e + 1 < len(bs) and is_up(bs[e + 1]["close"], bs[e]["close"]):
                e += 1
            e += 1                                          # 第一天没收盘涨停
            if db.q1("SELECT 1 FROM dbl_setup WHERE symbol=? AND d1=?", (s, d1)):
                continue
            if e >= len(bs):                                # 还在连板
                db.ex("INSERT OR IGNORE INTO dbl_setup(symbol,name,d1,boards,status) VALUES(?,?,?,?, 'boarding')",
                      (s, uni.get(s, s[:6]), d1, len(bs) - i1))
                made += 1
                continue
            ok, f, why = evaluate({"d1": d1}, bs[:e + 1], qs.get(s) or {})
            status, reason, near, left = ("watch", "", 0, P["window"]) if ok else ("rejected", why, 0, None)
            if ok:                                          # 结束日到 T 之间重放：放弃 / 已出信号 / 过期
                for k in range(e, len(bs)):
                    b = bs[k]
                    cl = [x["close"] for x in bs[:k + 1]]
                    left -= 1
                    fs = (qs.get(s) or {}).get("float_shares")
                    to = b["vol"] / fs * 100 if fs else None
                    if b["close"] < f["p0"] * (1 - P["abandon"]) and to is not None and f["to_max"] and to >= f["to_max"]:
                        status, reason = "abandoned", f"{b['date']} 放量跌破起涨点 3%"
                        break
                    near = near or b["low"] <= f["p0"] * (1 + P["band"])
                    m5, m5p = _ma5(cl), _ma5(cl[:-1])
                    if near and m5 and m5p and b["close"] >= m5 and cl[-2] < m5p:
                        status, reason = "missed", f"{b['date']} 已出买入信号（账户开始之前，不追买）"
                        break
                    if left <= 0:
                        status, reason = "expired", "20 个交易日内没出买入信号"
                        break
            cols = dict(f, symbol=s, name=uni.get(s, s[:6]), d1=d1, e_date=bs[e]["date"], status=status, reason=reason,
                        near=1 if near else 0, left=left)
            db.ex(f"INSERT OR IGNORE INTO dbl_setup({','.join(cols)}) VALUES({','.join('?' * len(cols))})", list(cols.values()))
            made += 1
        _boot.update({"made": made})
        return {"scanned": len(syms), "found": len(found), "made": made}
    except Exception as e:
        _boot["error"] = f"{type(e).__name__}: {e}"
        raise
    finally:
        _boot["running"] = False
        _boot["finished"] = str(market.now())[:19]


def bootstrap_async():
    if _boot.get("running"):
        return False
    threading.Thread(target=lambda: _safe(bootstrap), daemon=True).start()
    return True


def _safe(fn):
    try:
        fn()
    except Exception:      # noqa: BLE001
        log.exception("双涨停回补失败")


# ---------------- 页面 ----------------

def _fx(*lists):
    """给页面上的股票加因子分（只标注；取不到不影响页面）。"""
    try:
        from . import factors
        for rows in lists:
            factors.attach(rows)
    except Exception as e:      # noqa: BLE001
        log.info("因子分没加上：%s", e)


def view():
    init()
    acc = account()
    navs = db.q("SELECT * FROM dbl_nav ORDER BY date")
    T = navs[-1]["date"] if navs else None
    out = {"params": P, "boot": dict(_boot), "name": NAME}
    names = {r["symbol"]: r["name"] for r in db.q("SELECT symbol,name FROM dbl_setup")}
    watch = []
    for s in db.q("SELECT * FROM dbl_setup WHERE status='watch' ORDER BY e_date DESC, id DESC"):
        r = db.q1("SELECT close FROM q_bar WHERE symbol=? ORDER BY date DESC LIMIT 1", (s["symbol"],))
        watch.append({**s, "px": r["close"] if r else None, "zone": s["p0"] * (1 + P["band"]), "abandon": s["p0"] * (1 - P["abandon"])})
    recent = db.q("SELECT * FROM dbl_setup WHERE status NOT IN ('watch','boarding') ORDER BY COALESCE(e_date, d1) DESC, id DESC LIMIT 60")
    boarding = db.q("SELECT * FROM dbl_setup WHERE status='boarding' ORDER BY d1 DESC")
    counts = {r["status"]: r["n"] for r in db.q("SELECT status, COUNT(*) n FROM dbl_setup GROUP BY status")}
    _fx(watch, boarding)
    out.update(watch=watch, recent=recent, boarding=boarding, counts=counts)
    if not acc:
        out.update(account=None, nav=[], positions=[], trades=[])
        return out
    nav = navs[-1]["nav"] if navs else acc["init_cash"]
    prev = navs[-2]["nav"] if len(navs) >= 2 else acc["init_cash"]
    pos = []
    syms = [p["symbol"] for p in db.q("SELECT symbol FROM dbl_pos")]
    for p in db.q("SELECT * FROM dbl_pos ORDER BY buy_date"):
        px = p["last_px"] or p["buy_px"]
        sl = p["buy_px"] if p["t1"] else p["buy_px"] * (1 - P["stop"])
        pos.append({**p, "name": names.get(p["symbol"], p["symbol"][:6]), "px": px, "mv": p["shares"] * px,
                    "pnl": p["shares"] * px - p["cost_total"], "ret": px / (p["cost_total"] / p["shares"]) - 1 if p["shares"] else None,
                    "sl": sl, "tp1": p["buy_px"] * (1 + P["tp1"]), "left": max(0, P["hold"] - p["age"])})
    trades = db.q("SELECT * FROM dbl_trade ORDER BY id DESC LIMIT 200")
    for t in trades:
        t["name"] = names.get(t["symbol"], t["symbol"][:6])
    closed = db.q("SELECT setup_id, SUM(CASE WHEN side='sell' THEN pnl ELSE 0 END) pnl, SUM(CASE WHEN side='buy' THEN amount+fee ELSE 0 END) cost "
                  "FROM dbl_trade GROUP BY setup_id HAVING setup_id NOT IN (SELECT setup_id FROM dbl_pos WHERE setup_id IS NOT NULL)")
    wins = sum(1 for c in closed if c["pnl"] > 0)
    sh0 = next((n["sh"] for n in navs if n["sh"]), None)
    out.update(account={**acc, "date": T, "nav": nav, "ret": nav / acc["init_cash"] - 1, "day_pnl": nav - prev,
                        "invested": (navs[-1]["mv"] / nav) if navs else 0, "n_pos": len(syms),
                        "closed": len(closed), "wins": wins},
               nav=[[n["date"], n["nav"] / acc["init_cash"], (n["sh"] / sh0) if (n["sh"] and sh0) else None] for n in navs],
               positions=pos, trades=trades)
    _fx(pos)
    return out
