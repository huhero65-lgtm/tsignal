"""量化交易 · 底部放量（第三个模拟账户，2026-12-17 起；选股自动、买入手动、破 5 日线自动清仓，也可以手动卖）。

账户：归管理员，初始 2000 万，不接实盘、不推送。
- 选股：Claude 定时任务每个交易日 14:24 左右在东方财富条件选股里筛"底部 + 最近几天突然放量 + 今天收阳、还没涨停"，
  挑 10 只写进 Supabase 表 tsignal_picks；服务器 14:25–15:00 每 2 分钟取一次（18:00 后取复盘时再补一次），页面上也能手动取。
- 买（管理员在页面上对每只选出来的票点"移除"或"买入"）：
  指定价格：挂单时现价 ≤ 指定价 → 立刻按现价成交；否则挂到下一个交易日收盘：开盘就 ≤ 指定价按开盘价，
           盘中跌到指定价按指定价成交；到期没成交自动撤。
  次日开盘：下一个开盘按开盘价成交；开盘涨停或停牌买不到，自动撤。
  每只 = 成交时净值 × 5%（按手取整，现金不够就少买），同一只票不重复持有；涨停价不成交。
- 卖：买入第二天起，盘中现价跌破 5 日线就按现价全部卖出。现价算进 5 日线以后，"现价 < 5 日线"等价于
  "现价 < 前 4 天收盘均价"，所以每天的破位价是固定的，前一天收盘就能算出来。跌停或停牌卖不出，等能卖时再卖。
  盘中撮合漏掉的，收盘结算按日K补：开盘就在破位价下面按开盘价，否则按破位价。
- 手动卖（2026-12-18 起，持仓表点"卖出"；可以卖全部或按手卖一部分，T+1）：
  现价：交易时段内马上按现价成交（跌停、停牌卖不了）。
  指定价格：挂单时现价 ≥ 指定价 → 立刻按现价成交；否则挂到下一个交易日收盘：开盘就 ≥ 指定价按开盘价，盘中涨到指定价按指定价成交；
           到期没成交自动撤。
  次日开盘：下一个开盘按开盘价卖；开盘跌停或停牌卖不出，自动撤。
  手动卖单挂着时，破 5 日线照样自动清仓（清仓后卖单自动撤）。
- 记账：不复权真实价格，费用同热点主线账户（佣金万 2.5 最低 5 元、过户费、卖出印花税 0.05%、卖出滑点 0.08%）。

盘中撮合：quant-tick（交易时段每分钟）调 tick()；收盘结算：market 任务 15:35 调 settle()。
"""
import datetime as dt
import json
import logging
import threading

from . import db, market, quotes, store

log = logging.getLogger("tsignal.bvol")

NAME = "底部放量"
P = {"init_cash": 20_000_000.0, "slot": 0.05, "pull_from": "14:25", "pull_every": 120}
LOT = 100
_lock = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS bv_account (        -- 底部放量模拟账户（app/bvol.py）
  id INTEGER PRIMARY KEY, start_date TEXT NOT NULL, init_cash REAL NOT NULL, cash REAL NOT NULL, params TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS bv_pick (           -- 每天的选股：new 待处理 / removed 移除 / ordered 已挂单 / bought 已买入
  date TEXT NOT NULL, symbol TEXT NOT NULL, name TEXT NOT NULL DEFAULT '', rank INTEGER NOT NULL DEFAULT 0,
  data TEXT NOT NULL DEFAULT '{}', status TEXT NOT NULL DEFAULT 'new',
  updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime')), PRIMARY KEY (date, symbol)
);
CREATE TABLE IF NOT EXISTS bv_order (          -- 买单：kind = limit 指定价格 / open 次日开盘；status = open / filled / cancelled / expired
  id INTEGER PRIMARY KEY AUTOINCREMENT, pick_date TEXT NOT NULL, symbol TEXT NOT NULL, name TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL, limit_px REAL, placed_at TEXT NOT NULL, start_date TEXT NOT NULL, expire_date TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open', fill_date TEXT, fill_px REAL, shares INTEGER, note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS bv_sell (           -- 手动卖单：kind = now 现价 / limit 指定价格 / open 次日开盘；shares 为空 = 全部；status 同买单
  id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT NOT NULL, name TEXT NOT NULL DEFAULT '', kind TEXT NOT NULL, limit_px REAL, shares INTEGER,
  placed_at TEXT NOT NULL, start_date TEXT NOT NULL, expire_date TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open', fill_date TEXT, fill_px REAL, fill_shares INTEGER, note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS bv_pos (            -- 持仓（真实股数、含费用的总成本）；line = line_date 那天的 5 日线破位价
  symbol TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', order_id INTEGER, shares INTEGER NOT NULL, cost_total REAL NOT NULL,
  buy_date TEXT NOT NULL, buy_px REAL NOT NULL, last_px REAL, line REAL, line_date TEXT
);
CREATE TABLE IF NOT EXISTS bv_trade (
  id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT NOT NULL, time TEXT NOT NULL DEFAULT '', symbol TEXT NOT NULL, name TEXT NOT NULL DEFAULT '',
  side TEXT NOT NULL, shares INTEGER NOT NULL, price REAL NOT NULL, amount REAL NOT NULL, fee REAL NOT NULL,
  pnl REAL NOT NULL DEFAULT 0, reason TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS bv_nav (
  date TEXT PRIMARY KEY, nav REAL NOT NULL, cash REAL NOT NULL, mv REAL NOT NULL, n_pos INTEGER NOT NULL, sh REAL
);
"""


class BvolError(Exception):
    pass


def init():
    with db.tx() as cx:
        cx.executescript(SCHEMA)


# ---------------- 小工具 ----------------
def _q():
    from . import quant
    return quant


def _fee(amt, sell, slip):
    return _q()._fee(amt, sell, slip)


def _up(symbol, pc, name=""):
    return round(pc * (1 + _q()._limit_pct(symbol, name)) + 1e-9, 2)


def _down(symbol, pc, name=""):
    return _q()._down_limit(symbol, pc, name)


def _next_day(d):
    return _q().next_trading_day(d)


def _now():
    return market.now()


def account():
    return db.q1("SELECT * FROM bv_account ORDER BY id LIMIT 1")


def ensure_account(T):
    a = account()
    if a:
        return a
    db.ex("INSERT OR IGNORE INTO bv_account(id,start_date,init_cash,cash,params) VALUES(1,?,?,?,?)",
          (str(T), P["init_cash"], P["init_cash"], json.dumps(P, ensure_ascii=False)))
    return account()


def _nav_now():
    acc = account()
    mv = sum(p["shares"] * (p["last_px"] or p["buy_px"]) for p in db.q("SELECT * FROM bv_pos"))
    return acc["cash"] + mv


def _closes_before(symbol, T, n=4):
    return [r["close"] for r in db.q("SELECT close FROM q_bar WHERE symbol=? AND date<? ORDER BY date DESC LIMIT ?", (symbol, str(T), n))]


def _line(symbol, T, prev_close=None, fetch=True):
    """T 这天的 5 日线破位价 = T 之前 4 个收盘的均价（现价低于它 ⇔ 现价低于算上现价的 5 日线）。
    prev_close（实时行情的昨收）对不上 q_bar 最后一根时先补一次日K，还对不上就用昨收顶替（昨天的日K没存上）。"""
    cs = _closes_before(symbol, T)
    if prev_close and (not cs or abs(cs[0] - prev_close) > 0.005) and fetch:
        try:
            _q().fetch_bars([symbol], lmt=10)
        except Exception as e:      # noqa: BLE001
            log.warning("补日K失败 %s：%s", symbol, e)
        cs = _closes_before(symbol, T)
    if prev_close and (not cs or abs(cs[0] - prev_close) > 0.005):
        cs = [prev_close] + cs[:3]
    return sum(cs) / 4 if len(cs) >= 4 else None


def _trade(cx, date, tm, symbol, name, side, shares, px, fee, pnl, reason):
    cx.execute("INSERT INTO bv_trade(date,time,symbol,name,side,shares,price,amount,fee,pnl,reason) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
               (date, tm, symbol, name, side, int(shares), round(px, 4), round(shares * px, 2), round(fee, 2), round(pnl, 2), reason))


def _fill(order, px, date, tm, how):
    """按 px 成交一张买单（只成交一次）。返回成交股数，0 = 没买成（单子已撤）。"""
    with db.tx() as cx:
        o = cx.execute("SELECT * FROM bv_order WHERE id=? AND status='open'", (order["id"],)).fetchone()
        if not o:
            return 0
        if cx.execute("SELECT 1 FROM bv_pos WHERE symbol=?", (order["symbol"],)).fetchone():
            cx.execute("UPDATE bv_order SET status='cancelled', note='已经持有' WHERE id=?", (order["id"],))
            return 0
        acc = cx.execute("SELECT * FROM bv_account WHERE id=1").fetchone()
        mv = sum(r["shares"] * (r["last_px"] or r["buy_px"]) for r in cx.execute("SELECT * FROM bv_pos").fetchall())
        budget = min((acc["cash"] + mv) * P["slot"], acc["cash"])
        sh = int(budget / px // LOT * LOT)
        while sh > 0 and sh * px + _fee(sh * px, False, False) > acc["cash"]:
            sh -= LOT
        if sh <= 0:
            cx.execute("UPDATE bv_order SET status='cancelled', note='现金不够一手' WHERE id=?", (order["id"],))
            cx.execute("UPDATE bv_pick SET status='new', updated_at=datetime('now','localtime') WHERE date=? AND symbol=?",
                       (order["pick_date"], order["symbol"]))
            return 0
        amt = sh * px
        fee = _fee(amt, False, False)
        cx.execute("UPDATE bv_account SET cash=cash-? WHERE id=1", (amt + fee,))
        cx.execute("INSERT INTO bv_pos(symbol,name,order_id,shares,cost_total,buy_date,buy_px,last_px) VALUES(?,?,?,?,?,?,?,?)",
                   (order["symbol"], order["name"], order["id"], sh, amt + fee, date, px, px))
        cx.execute("UPDATE bv_order SET status='filled', fill_date=?, fill_px=?, shares=?, note=? WHERE id=?",
                   (date, round(px, 4), sh, how, order["id"]))
        cx.execute("UPDATE bv_pick SET status='bought', updated_at=datetime('now','localtime') WHERE date=? AND symbol=?",
                   (order["pick_date"], order["symbol"]))
        kind = "指定价格" if order["kind"] == "limit" else "次日开盘"
        _trade(cx, date, tm, order["symbol"], order["name"], "buy", sh, px, fee, 0, f"{kind}：{how}")
    return sh


def _close_order(order, status, note):
    with db.tx() as cx:
        cur = cx.execute("UPDATE bv_order SET status=?, note=? WHERE id=? AND status='open'", (status, note, order["id"]))
        if cur.rowcount:
            cx.execute("UPDATE bv_pick SET status='new', updated_at=datetime('now','localtime') WHERE date=? AND symbol=? AND status='ordered'",
                       (order["pick_date"], order["symbol"]))
        return cur.rowcount


def _sell(symbol, px, date, tm, reason, shares=None, sell_id=None):
    """按 px 卖出：shares 为空或不少于持股 = 全部卖，否则卖一部分（成本按股数比例扣）。sell_id = 手动卖单（只成交一次）。
    返回卖出股数，0 = 没卖（没持仓或单子已经处理过）。全部卖完后，这只还挂着的手动卖单自动撤。"""
    with db.tx() as cx:
        p = cx.execute("SELECT * FROM bv_pos WHERE symbol=?", (symbol,)).fetchone()
        if not p:
            if sell_id:
                cx.execute("UPDATE bv_sell SET status='cancelled', note='持仓已经卖完' WHERE id=? AND status='open'", (sell_id,))
            return 0
        sh = p["shares"] if not shares or shares >= p["shares"] else int(shares)
        if sell_id and not cx.execute("UPDATE bv_sell SET status='filled', fill_date=?, fill_px=?, fill_shares=?, note=? WHERE id=? AND status='open'",
                                      (date, round(px, 4), sh, reason, sell_id)).rowcount:
            return 0
        amt = sh * px
        fee = _fee(amt, True, True)
        cost = p["cost_total"] * sh / p["shares"]
        if sh >= p["shares"]:
            cx.execute("DELETE FROM bv_pos WHERE symbol=?", (symbol,))
            cx.execute("UPDATE bv_sell SET status='cancelled', note='持仓已经卖完' WHERE symbol=? AND status='open'", (symbol,))
        else:
            cx.execute("UPDATE bv_pos SET shares=shares-?, cost_total=cost_total-? WHERE symbol=?", (sh, cost, symbol))
        cx.execute("UPDATE bv_account SET cash=cash+? WHERE id=1", (amt - fee,))
        _trade(cx, date, tm, symbol, p["name"], "sell", sh, px, fee, amt - fee - cost, reason)
    return sh


def _sell_all(pos, px, date, tm, reason):
    return _sell(pos["symbol"], px, date, tm, reason)


def _close_sell(order, status, note):
    return db.ex("UPDATE bv_sell SET status=?, note=? WHERE id=? AND status='open'", (status, note, order["id"])).rowcount


# ---------------- 选股：从 Supabase 取回 ----------------
def save_picks(rows):
    """存选股（同一天同一只只更新排名和指标，不动状态）。返回新增只数。"""
    init()
    n = 0
    with db.tx() as cx:
        for x in rows:
            d = str(x.get("date") or "")[:10]
            sym = market.to_symbol(x.get("symbol") or x.get("code") or "")
            if not sym or len(d) != 10:
                continue
            data = x.get("data") or {}
            if isinstance(data, str):
                try:
                    data = json.loads(data)
                except ValueError:
                    data = {}
            cur = cx.execute("INSERT OR IGNORE INTO bv_pick(date,symbol,name,rank,data) VALUES(?,?,?,?,?)",
                             (d, sym, (x.get("name") or "").strip(), int(x.get("rank") or 0), json.dumps(data, ensure_ascii=False)))
            if cur.rowcount:
                n += 1
            else:
                cx.execute("UPDATE bv_pick SET name=?, rank=?, data=? WHERE date=? AND symbol=?",
                           ((x.get("name") or "").strip(), int(x.get("rank") or 0), json.dumps(data, ensure_ascii=False), d, sym))
    return n


def pull(days=3):
    """从 Supabase 取回最近几天的选股。返回 {"new": 新增只数, "today": 今天共几只}。"""
    from . import feed
    rows = feed.pull_picks(days)
    n = save_picks(rows)
    today = str(market.today())
    cnt = db.q1("SELECT COUNT(*) n FROM bv_pick WHERE date=?", (today,))["n"]
    db.put_setting("bvol_pull", json.dumps({"at": f"{_now():%Y-%m-%d %H:%M}", "ok": True, "new": n, "today": cnt}, ensure_ascii=False))
    return {"new": n, "today": cnt}


def _maybe_pull(now):
    """14:25 之后还没取到今天的选股，每 2 分钟取一次。"""
    if not market.is_trading_day(now.date()) or now.strftime("%H:%M") < P["pull_from"]:
        return None
    if db.q1("SELECT 1 FROM bv_pick WHERE date=? LIMIT 1", (str(now.date()),)):
        return None
    last = json.loads(db.get_setting("bvol_pull") or "null") or {}
    if last.get("at") and (now.replace(tzinfo=None) - dt.datetime.strptime(last["at"], "%Y-%m-%d %H:%M")).total_seconds() < P["pull_every"]:
        return None
    try:
        return pull()
    except Exception as e:      # noqa: BLE001
        db.put_setting("bvol_pull", json.dumps({"at": f"{now:%Y-%m-%d %H:%M}", "ok": False, "error": str(e)[:200]}, ensure_ascii=False))
        log.warning("底部放量选股没取回：%s", e)
        return None


# ---------------- 页面操作 ----------------
def set_pick(date, symbol, action):
    init()
    p = db.q1("SELECT * FROM bv_pick WHERE date=? AND symbol=?", (date, symbol))
    if not p:
        raise BvolError("没有这只选股")
    if action == "remove":
        if p["status"] != "new":
            raise BvolError("已挂单或已买入的不能移除（先撤单）")
        db.ex("UPDATE bv_pick SET status='removed', updated_at=datetime('now','localtime') WHERE date=? AND symbol=?", (date, symbol))
    elif action == "restore":
        if p["status"] != "removed":
            raise BvolError("这只没有被移除")
        db.ex("UPDATE bv_pick SET status='new', updated_at=datetime('now','localtime') WHERE date=? AND symbol=?", (date, symbol))
    else:
        raise BvolError("不认识的操作")
    return {"ok": True}


def place(date, symbol, kind, price=None, now=None):
    """对一只选股下买单。kind = limit（指定价格，需要 price）/ open（次日开盘）。返回 {"order": ..., "filled": 股数}。"""
    init()
    now = now or _now()
    today = str(now.date())
    with _lock:
        p = db.q1("SELECT * FROM bv_pick WHERE date=? AND symbol=?", (date, symbol))
        if not p:
            raise BvolError("没有这只选股")
        if p["status"] != "new":
            raise BvolError({"removed": "这只已移除", "ordered": "这只已经挂单了", "bought": "这只已经买过了"}.get(p["status"], "这只不能下单"))
        if db.q1("SELECT 1 FROM bv_pos WHERE symbol=?", (symbol,)):
            raise BvolError("已经持有这只")
        if db.q1("SELECT 1 FROM bv_order WHERE symbol=? AND status='open'", (symbol,)):
            raise BvolError("这只已经有挂单")
        if kind not in ("limit", "open"):
            raise BvolError("买入方式只能是指定价格或次日开盘")
        if kind == "limit" and not (price and float(price) > 0):
            raise BvolError("请填买入价格")
        ensure_account(today)
        trading = market.is_trading_day(now.date())
        tm = now.strftime("%H:%M")
        if kind == "open":
            start = today if trading and tm < "09:25" else _next_day(today)
            expire = start
        else:
            start = today if trading and tm < "15:00" else _next_day(today)
            expire = _next_day(today) if trading and tm < "15:00" else start
        name = p["name"]
        with db.tx() as cx:
            cur = cx.execute("INSERT INTO bv_order(pick_date,symbol,name,kind,limit_px,placed_at,start_date,expire_date) VALUES(?,?,?,?,?,?,?,?)",
                             (date, symbol, name, kind, round(float(price), 3) if kind == "limit" else None, f"{now:%Y-%m-%d %H:%M:%S}", start, expire))
            oid = cur.lastrowid
            cx.execute("UPDATE bv_pick SET status='ordered', updated_at=datetime('now','localtime') WHERE date=? AND symbol=?", (date, symbol))
        o = db.q1("SELECT * FROM bv_order WHERE id=?", (oid,))
        filled = 0
        if kind == "limit" and _q()._session(now) == "open":
            q = quotes.get([symbol]).get(symbol) or {}
            px, pc = q.get("price"), q.get("prev_close")
            if px and pc and not q.get("halted") and px <= o["limit_px"] and px < _up(symbol, pc, name) - 0.005:
                filled = _fill(o, px, today, now.strftime("%H:%M"), f"挂单时现价 {px:.2f} ≤ {o['limit_px']:.2f}，按现价成交")
        return {"order": db.q1("SELECT * FROM bv_order WHERE id=?", (oid,)), "filled": filled}


def cancel(order_id):
    o = db.q1("SELECT * FROM bv_order WHERE id=?", (int(order_id),))
    if not o or o["status"] != "open":
        raise BvolError("这张单子已经成交或撤掉了")
    _close_order(o, "cancelled", "手动撤单")
    return {"ok": True}


SELL_KIND = {"now": "现价", "limit": "指定价格", "open": "次日开盘"}


def _sell_shares(pos, shares):
    """要卖的股数：空 / 0 / 不少于持股 = 全部（返回 None）；卖一部分要按手。"""
    if shares in (None, "", 0):
        return None
    try:
        sh = int(shares)
    except (TypeError, ValueError):
        raise BvolError("卖出股数不对") from None
    if sh <= 0:
        raise BvolError("卖出股数要大于 0")
    if sh >= pos["shares"]:
        return None
    if sh % LOT:
        raise BvolError("不是全部卖出的话，股数要是 100 的整数倍")
    return sh


def sell(symbol, kind, price=None, shares=None, now=None):
    """手动卖出一只持仓。kind = now（现价，交易时段内马上成交）/ limit（指定价格，需要 price）/ open（次日开盘）；
    shares 为空 = 全部。返回 {"order": 卖单, "filled": 卖出股数}。"""
    init()
    now = now or _now()
    today, tm = str(now.date()), now.strftime("%H:%M")
    with _lock:
        p = db.q1("SELECT * FROM bv_pos WHERE symbol=?", (symbol,))
        if not p:
            raise BvolError("没有持有这只")
        if kind not in SELL_KIND:
            raise BvolError("卖出方式只能是现价、指定价格或次日开盘")
        if db.q1("SELECT 1 FROM bv_sell WHERE symbol=? AND status='open'", (symbol,)):
            raise BvolError("这只已经有卖单挂着（先撤单）")
        sh = _sell_shares(p, shares)
        if kind == "limit" and not (price and float(price) > 0):
            raise BvolError("请填卖出价格")
        trading = market.is_trading_day(now.date())
        can_today = trading and p["buy_date"] < today          # T+1：买入当天不能卖
        session = _q()._session(now)
        q = {}
        if kind == "now" or (kind == "limit" and session == "open" and can_today):
            q = quotes.get([symbol]).get(symbol) or {}
        px, pc = q.get("price"), q.get("prev_close")
        if kind == "now":
            if session != "open":
                raise BvolError("现在不是交易时间，只能挂指定价格或次日开盘")
            if not can_today:
                raise BvolError("今天买入的要到下一个交易日才能卖（T+1），可以挂指定价格或次日开盘")
            if q.get("halted") or not px or not pc:
                raise BvolError("停牌或取不到现价，卖不了")
            if px <= _down(symbol, pc, p["name"]) + 0.005:
                raise BvolError(f"现价 {px:.2f} 跌停，卖不出")
            start = expire = today
        elif kind == "open":
            start = today if can_today and tm < "09:25" else _next_day(today)
            expire = start
        else:
            start = today if can_today and tm < "15:00" else _next_day(today)
            expire = _next_day(today) if trading and tm < "15:00" else start
        with db.tx() as cx:
            oid = cx.execute("INSERT INTO bv_sell(symbol,name,kind,limit_px,shares,placed_at,start_date,expire_date) VALUES(?,?,?,?,?,?,?,?)",
                             (symbol, p["name"], kind, round(float(price), 3) if kind == "limit" else None, sh,
                              f"{now:%Y-%m-%d %H:%M:%S}", start, expire)).lastrowid
        filled = 0
        if kind == "now":
            filled = _sell(symbol, px, today, tm, f"手动卖出（现价）：{px:.2f}", sh, oid)
        elif kind == "limit" and start == today and session == "open" and px and pc and not q.get("halted"):
            lim = round(float(price), 3)
            if px >= lim and px > _down(symbol, pc, p["name"]) + 0.005:
                filled = _sell(symbol, px, today, tm, f"手动卖出（指定价格 {lim:.2f}）：挂单时现价 {px:.2f} ≥ 指定价，按现价成交", sh, oid)
        return {"order": db.q1("SELECT * FROM bv_sell WHERE id=?", (oid,)), "filled": filled}


def cancel_sell(order_id):
    o = db.q1("SELECT * FROM bv_sell WHERE id=?", (int(order_id),))
    if not o or o["status"] != "open":
        raise BvolError("这张卖单已经成交或撤掉了")
    _close_sell(o, "cancelled", "手动撤单")
    return {"ok": True}


def _tick_sells(sells, qs, T, tm):
    """盘中撮合手动卖单。返回成交笔数。"""
    n = 0
    for o in sells:
        q = qs.get(o["symbol"]) or {}
        px, pc, op = q.get("price"), q.get("prev_close"), q.get("open")
        if q.get("halted") or not px or not pc:
            continue
        down = _down(o["symbol"], pc, o["name"]) + 0.005
        if o["kind"] == "open":
            if not op:
                continue
            if op <= down:
                _close_sell(o, "cancelled", f"开盘跌停 {op:.2f}，卖不出")
            else:
                n += 1 if _sell(o["symbol"], op, T, "09:30", f"手动卖出（次日开盘）：开盘价 {op:.2f}", o["shares"], o["id"]) else 0
            continue
        lim = o["limit_px"]
        fresh = o["placed_at"][:10] == T and o["placed_at"][11:16] >= "09:30"    # 今天盘中才挂的单：开盘价不算
        if not fresh and op and op >= lim and op > down:
            n += 1 if _sell(o["symbol"], op, T, "09:30", f"手动卖出（指定价格 {lim:.2f}）：开盘价 {op:.2f} ≥ 指定价", o["shares"], o["id"]) else 0
        elif px >= lim and px > down:
            n += 1 if _sell(o["symbol"], lim if lim > down else px, T, tm, f"手动卖出（指定价格 {lim:.2f}）：盘中涨到指定价", o["shares"], o["id"]) else 0
    return n


# ---------------- 盘中撮合（每分钟） ----------------
def tick(now=None):
    """交易时段每分钟：取选股、撮合买单、撮合手动卖单、破 5 日线卖出。返回 {"trades": 笔数, "pulled": ...}。"""
    init()
    now = now or _now()
    out = {"trades": 0, "pulled": _maybe_pull(now)}
    if _q()._session(now) != "open" or not account():
        return out
    T, tm = str(now.date()), now.strftime("%H:%M")
    orders = db.q("SELECT * FROM bv_order WHERE status='open' AND start_date<=? AND expire_date>=?", (T, T))
    pos = db.q("SELECT * FROM bv_pos")
    sells = db.q("SELECT * FROM bv_sell WHERE status='open' AND start_date<=? AND expire_date>=?", (T, T))
    syms = sorted({o["symbol"] for o in orders} | {p["symbol"] for p in pos})
    if not syms:
        return out
    qs = quotes.get(syms)
    with _lock:
        out["trades"] += _tick_sells(sells, qs, T, tm)
        pos = db.q("SELECT * FROM bv_pos")
        for o in orders:
            q = qs.get(o["symbol"]) or {}
            px, pc, op = q.get("price"), q.get("prev_close"), q.get("open")
            if q.get("halted") or not px or not pc:
                continue
            up = _up(o["symbol"], pc, o["name"]) - 0.005
            if o["kind"] == "open":
                if not op:
                    continue
                if op >= up:
                    _close_order(o, "cancelled", f"开盘涨停 {op:.2f}，买不到")
                elif _fill(o, op, T, "09:30", f"开盘价 {op:.2f}"):
                    out["trades"] += 1
                continue
            lim = o["limit_px"]
            fresh = o["placed_at"][:10] == T and o["placed_at"][11:16] >= "09:30"    # 今天盘中才挂的单：开盘价不算
            if not fresh and op and op <= lim and op < up:
                got = _fill(o, op, T, "09:30", f"开盘价 {op:.2f} ≤ {lim:.2f}")
            elif px <= lim and px < up:
                got = _fill(o, lim if lim < up else px, T, tm, f"盘中跌到 {lim:.2f}")
            else:
                got = 0
            out["trades"] += 1 if got else 0
        for p in pos:
            q = qs.get(p["symbol"]) or {}
            px, pc = q.get("price"), q.get("prev_close")
            if not px or not pc:
                continue
            if p["buy_date"] >= T:                       # T+1：买入当天不卖
                db.ex("UPDATE bv_pos SET last_px=? WHERE symbol=?", (px, p["symbol"]))
                continue
            line = p["line"] if p["line_date"] == T else _line(p["symbol"], T, pc)
            db.ex("UPDATE bv_pos SET last_px=?, line=?, line_date=? WHERE symbol=?", (px, line, T if line else None, p["symbol"]))
            if q.get("halted") or line is None or px >= line - 1e-9:
                continue
            if px <= _down(p["symbol"], pc, p["name"]) + 0.005:
                continue                                 # 跌停卖不出，等打开
            _sell_all(p, px, T, tm, f"盘中 {px:.2f} 跌破 5 日线（破位价 {line:.2f}）")
            out["trades"] += 1
    return out


# ---------------- 收盘结算（每天 15:35） ----------------
def _bar(symbol, T):
    return db.q1("SELECT * FROM q_bar WHERE symbol=? AND date=?", (symbol, str(T)))


def _prev_close(symbol, T):
    r = db.q1("SELECT close FROM q_bar WHERE symbol=? AND date<? ORDER BY date DESC LIMIT 1", (symbol, str(T)))
    return r["close"] if r else None


def _settle_orders(T):
    """盘中撮合漏掉的买单按当天日K补。"""
    n = 0
    for o in db.q("SELECT * FROM bv_order WHERE status='open' AND start_date<=?", (T,)):
        b, pc = _bar(o["symbol"], T), _prev_close(o["symbol"], T)
        if not b or not pc or not b["open"]:
            continue                                     # 停牌或没取到日K
        up = _up(o["symbol"], pc, o["name"]) - 0.005
        if o["kind"] == "open":
            if b["open"] >= up:
                _close_order(o, "cancelled", f"开盘涨停 {b['open']:.2f}，买不到")
            else:
                n += 1 if _fill(o, b["open"], T, "09:30", f"开盘价 {b['open']:.2f}（日K补）") else 0
            continue
        lim = o["limit_px"]
        fresh = o["placed_at"][:10] == T and o["placed_at"][11:16] >= "09:30"
        if b["low"] >= up:
            continue                                     # 一字涨停
        if not fresh and b["open"] <= lim and b["open"] < up:
            n += 1 if _fill(o, b["open"], T, "09:30", f"开盘价 {b['open']:.2f} ≤ {lim:.2f}（日K补）") else 0
        elif (b["close"] if fresh else b["low"]) <= lim:
            n += 1 if _fill(o, lim if lim < up else b["close"], T, "15:00", f"跌到 {lim:.2f}（日K补）") else 0
    return n


def _settle_sells(T):
    """盘中撮合漏掉的手动卖单按当天日K补。"""
    n = 0
    for o in db.q("SELECT * FROM bv_sell WHERE status='open' AND start_date<=?", (T,)):
        if not db.q1("SELECT 1 FROM bv_pos WHERE symbol=?", (o["symbol"],)):
            _close_sell(o, "cancelled", "持仓已经卖完")
            continue
        b, pc = _bar(o["symbol"], T), _prev_close(o["symbol"], T)
        if not b or not pc or not b["open"]:
            continue                                     # 停牌或没取到日K
        down = _down(o["symbol"], pc, o["name"]) + 0.005
        if o["kind"] == "open":
            if b["open"] <= down:
                _close_sell(o, "cancelled", f"开盘跌停 {b['open']:.2f}，卖不出")
            else:
                n += 1 if _sell(o["symbol"], b["open"], T, "09:30", f"手动卖出（次日开盘）：开盘价 {b['open']:.2f}（日K补）", o["shares"], o["id"]) else 0
            continue
        lim = o["limit_px"]
        fresh = o["placed_at"][:10] == T and o["placed_at"][11:16] >= "09:30"
        if b["high"] <= down:
            continue                                     # 一字跌停
        if not fresh and b["open"] >= lim and b["open"] > down:
            n += 1 if _sell(o["symbol"], b["open"], T, "09:30", f"手动卖出（指定价格 {lim:.2f}）：开盘价 {b['open']:.2f} ≥ 指定价（日K补）", o["shares"], o["id"]) else 0
        elif (b["close"] if fresh else b["high"]) >= lim:
            n += 1 if _sell(o["symbol"], lim if lim > down else b["close"], T, "15:00", f"手动卖出（指定价格 {lim:.2f}）：涨到指定价（日K补）", o["shares"], o["id"]) else 0
    return n


def _settle_positions(T):
    """盘中撮合漏掉的破 5 日线按当天日K补卖。"""
    n = 0
    for p in db.q("SELECT * FROM bv_pos WHERE buy_date<?", (T,)):
        b, pc = _bar(p["symbol"], T), _prev_close(p["symbol"], T)
        if not b or not pc:
            continue
        line = p["line"] if p["line_date"] == T else _line(p["symbol"], T, fetch=False)
        if line is None or b["low"] >= line:
            continue
        down = _down(p["symbol"], pc, p["name"])
        if b["high"] <= down + 0.005:
            continue                                     # 一字跌停卖不出
        px = max(b["open"] if b["open"] < line else line, down)
        _sell_all(p, px, T, "15:00", f"跌破 5 日线（破位价 {line:.2f}，日K补）")
        n += 1
    return n


def settle(T=None, fetch=True):
    """每天收盘后结算一次：日K补撮合、过期挂单、算明天的破位价、记净值。返回摘要 dict。"""
    init()
    T = str(T or store.expected_date())
    if not market.is_trading_day(dt.date.fromisoformat(T)):
        return {"skipped": f"{T} 不是交易日"}
    with _lock:
        if not account():
            if not db.q1("SELECT 1 FROM bv_order LIMIT 1"):
                return {"skipped": "还没有下过单，账户没建"}
            ensure_account(T)
        if db.q1("SELECT 1 FROM bv_nav WHERE date=?", (T,)):
            return {"skipped": f"{T} 已结算过"}
        syms = {r["symbol"] for r in db.q("SELECT symbol FROM bv_pos")} | \
               {r["symbol"] for r in db.q("SELECT symbol FROM bv_order WHERE status='open' AND start_date<=?", (T,))}
        if fetch and syms:
            _q().fetch_bars(sorted(syms), lmt=30)
        bought = _settle_orders(T)
        sold = _settle_sells(T)
        sold += _settle_positions(T)
        expired = 0
        for o in db.q("SELECT * FROM bv_order WHERE status='open' AND expire_date<=?", (T,)):
            expired += _close_order(o, "expired", "到期没成交，自动撤")
        for o in db.q("SELECT * FROM bv_sell WHERE status='open' AND expire_date<=?", (T,)):
            expired += _close_sell(o, "expired", "到期没成交，自动撤")
        nxt = _next_day(T)
        for p in db.q("SELECT * FROM bv_pos"):
            b = _bar(p["symbol"], T)
            px = b["close"] if b else (p["last_px"] or p["buy_px"])
            db.ex("UPDATE bv_pos SET last_px=?, line=?, line_date=? WHERE symbol=?", (px, _line(p["symbol"], nxt, fetch=False), nxt, p["symbol"]))
        nav = _mark(T)
    return {"date": T, "bought": bought, "sold": sold, "expired": expired, "nav": nav["nav"], "n_pos": nav["n_pos"]}


def _mark(T):
    acc = account()
    pos = db.q("SELECT * FROM bv_pos")
    mv = sum(p["shares"] * (p["last_px"] or p["buy_px"]) for p in pos)
    sh = db.q1("SELECT close FROM board_bar WHERE code='IDX000001' AND date=?", (T,))
    nav = acc["cash"] + mv
    db.ex("INSERT OR REPLACE INTO bv_nav(date,nav,cash,mv,n_pos,sh) VALUES(?,?,?,?,?,?)", (T, nav, acc["cash"], mv, len(pos), sh["close"] if sh else None))
    return {"nav": nav, "n_pos": len(pos)}


# ---------------- 页面 ----------------
def view(live=True):
    init()
    acc = account()
    navs = db.q("SELECT * FROM bv_nav ORDER BY date")
    dates = [r["date"] for r in db.q("SELECT DISTINCT date FROM bv_pick ORDER BY date DESC LIMIT 5")]
    picks = db.q(f"SELECT * FROM bv_pick WHERE date IN ({','.join('?' * len(dates))}) ORDER BY date DESC, rank, symbol", dates) if dates else []
    orders = db.q("SELECT * FROM bv_order ORDER BY id DESC LIMIT 60")
    pos = db.q("SELECT * FROM bv_pos ORDER BY buy_date, symbol")
    sells = db.q("SELECT * FROM bv_sell ORDER BY id DESC LIMIT 60")
    qs = {}
    if live:
        syms = sorted({p["symbol"] for p in picks if p["date"] == (dates[0] if dates else "")} | {p["symbol"] for p in pos}
                      | {o["symbol"] for o in orders if o["status"] == "open"})
        try:
            qs = quotes.get(syms) if syms else {}
        except Exception as e:      # noqa: BLE001
            log.warning("底部放量页面取行情失败：%s", e)
    for p in picks:
        p["data"] = json.loads(p["data"] or "{}")
        q = qs.get(p["symbol"]) or {}
        p["px"], p["chg"] = q.get("price"), q.get("chg")
    for o in orders + sells:
        q = qs.get(o["symbol"]) or {}
        o["px"] = q.get("price")
    T = str(market.today())
    open_sell = {o["symbol"]: o for o in sells if o["status"] == "open"}
    for p in pos:
        q = qs.get(p["symbol"]) or {}
        p["px"] = q.get("price") or p["last_px"] or p["buy_px"]
        p["mv"] = p["shares"] * p["px"]
        p["pnl"] = p["mv"] - p["cost_total"]
        p["ret"] = p["px"] / (p["cost_total"] / p["shares"]) - 1 if p["shares"] else None
        p["line_today"] = p["line"] if p["line_date"] == T else None
        p["t1"] = p["buy_date"] >= T
        p["sell"] = open_sell.get(p["symbol"])
    out = {"name": NAME, "params": P, "picks": picks, "pick_dates": dates, "orders": orders, "sells": sells, "positions": pos,
           "pull": json.loads(db.get_setting("bvol_pull") or "null"), "session": _q()._session(_now())}
    if not acc:
        out.update(account=None, nav=[], trades=[])
        return out
    nav = navs[-1]["nav"] if navs else acc["init_cash"]
    prev = navs[-2]["nav"] if len(navs) >= 2 else acc["init_cash"]
    live_nav = acc["cash"] + sum(p["mv"] for p in pos)
    trades = db.q("SELECT * FROM bv_trade ORDER BY id DESC LIMIT 200")
    from .perf import episodes
    eps = episodes(db.q("SELECT date, symbol, side, shares, amount, fee, pnl FROM bv_trade ORDER BY date, id"))
    sh0 = next((n["sh"] for n in navs if n["sh"]), None)
    out.update(account={**acc, "date": navs[-1]["date"] if navs else None, "nav": nav, "live_nav": live_nav,
                        "ret": nav / acc["init_cash"] - 1, "day_pnl": nav - prev,
                        "invested": sum(p["mv"] for p in pos) / live_nav if live_nav else 0, "n_pos": len(pos),
                        "closed": len(eps), "wins": sum(1 for e in eps if e["pnl"] > 0)},
               nav=[[n["date"], n["nav"] / acc["init_cash"], (n["sh"] / sh0) if (n["sh"] and sh0) else None] for n in navs],
               trades=trades)
    return out
