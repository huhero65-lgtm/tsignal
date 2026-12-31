"""“放量见顶”高抛提醒（2026-12-31 用户提出并同意加；研究见 docs/strategy.md 4.54、research/exp_volgreen.py）。

规则（按走完的 5 分钟K）：10:00–14:30，这根量 ≥ 同一天前 6 根平均的 2 倍、收 < 开、最高价是当天到现在最高、比昨收涨 5% 以上、没碰到涨停。
每天标第一次；3 倍以上的标成强的（第一次不到 3 倍、后面又出 3 倍的，再标一次）。
“典型”= 前面价升量缩（前 6 根均量 ≤ 更早均量的 70%、均价更高）、这根的量又回到今天之前最大一根的 80% 以上：4.55，只有 46 次，单独记着看。
历史（125 只，2025 年起）：51% 是当天顶，3 倍量 64%；单靠它做T没过标准，所以只在图上提醒，不推送、不改别的信号。
收盘后把当天的都记进 vol_top，看实际效果：下一根开盘卖、14:50 买回，扣 0.13%。
"""
from . import db, intraday
from .tresearch10 import SLOT

COST = 0.0013
FROM, TO, BACK = SLOT["10:00"], SLOT["14:30"], SLOT["14:50"]
SCHEMA = """CREATE TABLE IF NOT EXISTS vol_top (       -- 放量见顶提醒的实际结果（app/voltop.py，2026-12-31 起）
  date TEXT NOT NULL, symbol TEXT NOT NULL, t TEXT NOT NULL, strong INTEGER NOT NULL, ratio REAL, high REAL, up REAL,
  p0 REAL, p1 REAL, ret REAL, is_top INTEGER, shape INTEGER, PRIMARY KEY (date, symbol, t)
);"""


def init():
    with db.tx() as cx:
        cx.executescript(SCHEMA)


def scan(bars, pc, lim):
    """一天走完的 5 分钟K（从 9:35 起、中间不缺）→ 提醒列表。pc 昨收，lim 涨停幅度。"""
    bars = [b for b in bars if b["dt"][11:16] in SLOT]
    if not pc or not bars or [SLOT[b["dt"][11:16]] for b in bars] != list(range(len(bars))):
        return []
    out, hh = [], 0.0
    for i, b in enumerate(bars):
        new = b["high"] >= hh; hh = max(hh, b["high"])
        if not FROM <= i <= TO or not new or not b["close"] < b["open"]:
            continue
        ma = sum(x["vol"] or 0 for x in bars[i - 6:i]) / 6; up = b["high"] / pc - 1
        if ma <= 0 or (b["vol"] or 0) < 2 * ma or up < .05 or up >= lim - .003:
            continue
        strong = b["vol"] >= 3 * ma; old = bars[:i - 6]; mean = lambda q, k: sum(x[k] or 0 for x in q) / len(q)      # noqa: E731
        shape = len(old) >= 3 and ma <= .7 * mean(old, "vol") and mean(bars[i - 6:i], "close") > mean(old, "close") and b["vol"] >= .8 * max(x["vol"] or 0 for x in bars[:i])
        if not out or (strong and not any(e["strong"] for e in out)):
            br = next((x["dt"][11:16] for x in bars[i + 1:] if x["high"] > b["high"]), None)
            out.append({"i": i, "d": b["dt"][:10], "t": b["dt"][11:16], "strong": strong, "shape": shape, "ratio": round(b["vol"] / ma, 1), "high": b["high"], "price": b["close"], "up": round(up, 4), "broken": br})
    return out


def _lim(symbol):
    from . import factors, store
    return factors._limit_pct(symbol, store.name_of(symbol))


def compute(symbol, freq, prev_close=None, m5=None, closed_until=None):
    """图上用：分时 / 1 分钟只给当天，5 分钟给最近 3 天。prev_close 是今天的昨收（除权日以它为准）。"""
    if freq not in ("line", "m1", "m5"):
        return {"ok": False, "events": []}
    days = intraday.split_days(m5 if m5 is not None else intraday.fetch(symbol, "m5")); ds = sorted(days); lim = _lim(symbol); ev = []
    for k in range(max(1, len(ds) - (3 if freq == "m5" else 1)), len(ds)):
        d = ds[k]; last = k == len(ds) - 1
        cu = (closed_until if closed_until is not None else intraday._closed_until(d)) if last else None
        ev += scan([b for b in days[d] if not cu or b["dt"][11:16] <= cu], (prev_close if last else None) or days[ds[k - 1]][-1]["close"], lim)
    return {"ok": True, "events": [{k: v for k, v in e.items() if k != "i"} for e in ev], "stat": stats()}


def record(day, symbols):
    """收盘任务：用刚存的 5 分钟K复盘当天。返回 (看了几只, 提醒几次)。"""
    from . import quotes
    init(); qs = quotes.get(symbols); n = m = 0
    for s in symbols:
        days = intraday.split_days([b for b in intraday.stored(s, "m5") if b["dt"][:10] <= day]); ds = sorted(days)
        if day not in days or len(ds) < 2:
            continue
        bars = [b for b in days[day] if b["dt"][11:16] in SLOT]
        if len(bars) != len(SLOT):
            continue
        q = qs.get(s) or {}; pc = q.get("prev_close") if str(q.get("time") or "")[:10] == day else None
        n += 1; ev = scan(bars, pc or days[ds[-2]][-1]["close"], _lim(s))
        with db.tx() as cx:
            cx.execute("DELETE FROM vol_top WHERE date=? AND symbol=?", (day, s))
            for e in ev:
                nx = bars[e["i"] + 1]; p1 = bars[BACK]["close"]; p0 = nx["open"] if nx["high"] > nx["low"] else None
                cx.execute("INSERT INTO vol_top VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (day, s, e["t"], int(e["strong"]), e["ratio"], e["high"], e["up"], p0, p1, (1 - p1 / p0 - COST) if p0 else None, int(not e["broken"]), int(e["shape"])))
        m += len(ev)
    return n, m


def stats():
    """上线以来全部跟踪的票：{n, top（是当天顶的次数）, avg（扣成本平均）}。"""
    init()
    r = db.q1("SELECT COUNT(*) n, SUM(is_top) top, AVG(ret) avg, MIN(date) since FROM vol_top")
    return {"n": r["n"], "top": r["top"] or 0, "avg": r["avg"], "since": r["since"]}
