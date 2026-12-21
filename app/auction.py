"""竞价抢筹记录（2026-12-17 起）。

每个交易日 9:15–9:26 每分钟用腾讯行情（qt.gtimg.cn，免 Key）给全部 A 股拍一次快照：
- auc_tick：全市场每分钟的撮合价、匹配量、成交额、买一 / 卖一（保留 60 天）
- auc_raw：自选股每分钟的原始字段（核对腾讯竞价期间各字段含义用，保留 30 天）
9:26 撮合完成后算出每只股票的竞价指标存 auc_day；15:35 市场任务存全市场收盘 auc_eod，
用来算“竞价额占昨天成交额”和事后结果（当天收盘、次日收盘）。

“抢筹”判断规则在 classify()，规则只看存下来的指标、读的时候现算，改规则不用重新记录。
v1（2026-12-17）在 v0 的“高开 + 竞价额”门槛上加了 9:20–9:25（不能撤单）的走势：撮合价、未匹配买单、匹配量
三者一起往上才算抢筹；抬价但未匹配买单在减少（买单被吃掉、没人接着买）或未匹配的是卖单，记为“弱”；
9:20 前（能撤单）冲高又回落的扣分。自选股 9:20–9:25 每 15 秒多拍一次，走势看得更细。
v0 的结果留着做对照（tier_v0），攒够 15 个交易日后在页面上看两版的事后结果再定。
2026-12-21 起每天 9:26 存同花顺“集合竞价个股机会筛选”的异动标签（auc_opp，其中有现成的“竞价抢筹”），页面上自选股旁边显示，
事后结果里和我们自己的规则对比；自选股 9:15–9:25 每分钟同时取一份同花顺实时竞价（auc_ths_live），核对腾讯竞价期间的数据是否及时。
竞价成交额用 成交量 × 竞价价（单一价格撮合，和同花顺一分不差；腾讯给的是万元取整，小票误差大）；
imb_fin = 撮合后挂在竞价价上没成交的量（买一价 = 竞价价取 +买一量，卖一价 = 竞价价取 −卖一量，股数），和同花顺 auction_unmatched 同口径。
2026-12-20 起 9:26 拍完后再从同花顺官方接口取一次全市场竞价终态（竞价价、成交量、成交额、未匹配量、竞价换手、量比）存 auc_ths，
用来核对腾讯字段；同花顺没配钥匙或取不到不影响记录。

未匹配量的取法见 _imb()：竞价期间买一价 = 卖一价 = 虚拟撮合价，没匹配上的量在买二 / 卖二量（价格为空）或
买一量与卖一量之差里。两种显示口径都按“(买一量 − 卖一量) + (买二量 − 卖二量)”算，第一天的 auc_raw 用来核对。
"""
import concurrent.futures as cf
import datetime as dt
import json
import logging
import time

import httpx

from . import db, market, quotes

log = logging.getLogger(__name__)


T_START, T_LAST = dt.time(9, 15), dt.time(9, 26)
WORKERS = 4

# 规则（经验口径，待验证）：金额单位元
RULES = {
    "version": "v2（v1 + 匹配量按全市场前 30%、未匹配买单 ≥ 100 万，待验证）",
    "limit_seal": 3e7,          # 竞价涨停：没成交的买单 ≥ 3000 万
    "strong": {"gap": (0.02, 0.095), "ratio": 0.10, "amt": 2e7},
    "mid": {"gap": (0.01, 0.095), "ratio": 0.05, "amt": 1e7},
    "px_flat": 0.003,           # 9:20→9:25 撮合价变动在 ±0.3% 内算“持平”
    "vol_grow_strong": 1.5,     # 只给没有全市场排名的旧数据用：匹配量至少放大到 1.5 倍
    "vol_up_pct": 0.70,         # v2：9:20→9:25 匹配量放大倍数排进当天全市场前 30% 才算“匹配量抬升”（几乎每只都会放大几倍，绝对倍数分不开）
    "imb_min_amt": 1e6,         # v2：9:24 未匹配买单至少 100 万才算“未匹配买单增加”
    "fake_spike": 0.02,         # 9:20 前最高撮合价比开盘价高 2% 以上 = 可撤单阶段冲高回落
}
FLAG_TIERS = ("涨停抢筹", "强", "中")
WATCH_EXTRA = (20, 35, 50)      # 自选股 9:20–9:24 每分钟第 20/35/50 秒多拍一次


def init():
    """表建在 db.py 的 SCHEMA 里（auc_*），这里留着兼容调用。"""


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _imb(t):
    """未匹配量（股）：正 = 没成交的买单多，负 = 卖单多；不是竞价状态（买一价≠卖一价）返回 None。"""
    b1p, a1p = t.get("b1p") or 0, t.get("a1p") or 0
    if b1p <= 0 or a1p <= 0 or abs(b1p - a1p) > 1e-6:
        return None
    hand = (t.get("b1v") or 0) - (t.get("a1v") or 0) + (t.get("b2v") or 0) - (t.get("a2v") or 0)
    return hand * 100


def universe():
    rows = db.q("SELECT symbol, name FROM instrument WHERE kind='stock'")
    return {r["symbol"]: r["name"] for r in rows if r["symbol"].split(".")[-1] in ("SH", "SZ", "BJ")}


def watch_symbols():
    return [r["symbol"] for r in db.q("SELECT symbol FROM watchlist UNION SELECT symbol FROM holding")]


def _fetch(chunk):
    r = quotes._client().get(quotes.URL + ",".join(quotes._key(s) for s in chunk))
    r.raise_for_status()
    r.encoding = "gbk"
    out = {}
    for part in r.text.split(";"):
        part = part.strip()
        if not part.startswith("v_") or '="' not in part:
            continue
        key, body = part[2:].split('="', 1)
        f = body.rstrip('"').split("~")
        if len(f) < 38:
            continue
        out[f"{key[2:]}.{key[:2].upper()}"] = f
    return out


def fetch_raw(symbols):
    """{symbol: 原始字段列表}；按 60 只一批并发取，取不到的批次跳过。"""
    chunks = [symbols[i:i + quotes.BATCH] for i in range(0, len(symbols), quotes.BATCH)]
    out, bad = {}, 0
    with cf.ThreadPoolExecutor(WORKERS) as ex:
        for fut in [ex.submit(_fetch, c) for c in chunks]:
            try:
                out.update(fut.result())
            except (httpx.HTTPError, ValueError):
                bad += 1
    return out, bad


def _row(f):
    """腾讯字段：3 现价 / 撮合价，4 昨收，5 今开，6 成交量（手），9/10 买一价/量，12 买二量，19/20 卖一价/量，22 卖二量，
    30 时间，37 成交额（万），47 涨停价，72 流通股。
    科创板（688/689）的 6 成交量本来就是股，不再 ×100（2026-12-21 对同花顺核出来的；买一/卖一量仍是手）。
    竞价期间（9:25 前）6 成交量是 0，匹配量在买一量 = 卖一量里，见 _imb_vol。"""
    g = lambda i: _f(f[i]) if len(f) > i else None      # noqa: E731
    vol, amt = g(6), g(37)
    star = len(f) > 2 and str(f[2]).startswith(("688", "689"))
    return {"px": g(3), "prev": g(4), "open": g(5), "vol": (vol if star else vol * 100) if vol is not None else None,
            "amt": amt * 1e4 if amt is not None else None, "b1p": g(9), "b1v": g(10), "a1p": g(19), "a1v": g(20),
            "b2v": g(12), "a2v": g(22), "up": g(47), "float_sh": g(72), "time": f[30] if len(f) > 30 else ""}


def snapshot(date, ts, uni=None, watch=None):
    uni = uni if uni is not None else universe()
    watch = set(watch if watch is not None else watch_symbols())
    syms = sorted(set(uni) | watch)
    raw, bad = fetch_raw(syms)
    want = set(syms)
    raw = {s: f for s, f in raw.items() if s in want}
    rows = []
    for s, f in raw.items():
        r = _row(f)
        rows.append((date, ts, s, r["px"], r["open"], r["vol"], r["amt"], r["b1p"], r["b1v"], r["a1p"], r["a1v"], r["b2v"], r["a2v"]))
    meta = []
    for s, f in raw.items():
        r = _row(f)
        if r["prev"]:
            meta.append((date, s, r["prev"], r["up"], r["float_sh"]))
    with db.tx() as cx:
        cx.executemany("INSERT OR REPLACE INTO auc_tick VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        cx.executemany("INSERT OR IGNORE INTO auc_meta VALUES (?,?,?,?,?)", meta)
        cx.executemany("INSERT OR REPLACE INTO auc_raw VALUES (?,?,?,?)",
                       [(date, ts, s, json.dumps(raw[s][:80], ensure_ascii=False)) for s in watch if s in raw])
    return len(rows), bad, raw


def _prev_amounts(date, symbols):
    """昨天成交额、近 5 天平均成交额：先用 auc_eod（全市场），没有的用自选股日K（bars）。"""
    days = [r["date"] for r in db.q("SELECT DISTINCT date FROM auc_eod WHERE date<? ORDER BY date DESC LIMIT 5", (date,))]
    prev, avg5 = {}, {}
    if days:
        ph = ",".join("?" * len(days))
        acc = {}
        for r in db.q(f"SELECT symbol, date, amt FROM auc_eod WHERE date IN ({ph})", days):
            acc.setdefault(r["symbol"], {})[r["date"]] = r["amt"]
        for s, m in acc.items():
            if days[0] in m:
                prev[s] = m[days[0]]
            v = [x for x in m.values() if x]
            if len(v) >= 3:
                avg5[s] = sum(v) / len(v)
    for s in symbols:
        if s in prev and s in avg5:
            continue
        rows = db.q("SELECT amount FROM bars WHERE symbol=? AND date<? ORDER BY date DESC LIMIT 5", (s, date))
        v = [r["amount"] for r in rows if r["amount"]]
        if v:
            prev.setdefault(s, v[0])
            if len(v) >= 3:
                avg5.setdefault(s, sum(v) / len(v))
    return prev, avg5


def compute_day(date, names=None):
    """用当天的分钟快照算竞价指标：最后一张 9:25 之后的快照 = 撮合结果；9:20–9:25 看撮合价和匹配量怎么走。"""
    names = names if names is not None else universe()
    ticks = {}
    for r in db.q("SELECT * FROM auc_tick WHERE date=? ORDER BY ts", (date,)):
        ticks.setdefault(r["symbol"], []).append(r)
    metas = {r["symbol"]: r for r in db.q("SELECT * FROM auc_meta WHERE date=?", (date,))}
    prev_amt, avg5 = _prev_amounts(date, list(ticks))
    rows = []
    for s, ts in ticks.items():
        fin = [t for t in ts if t["ts"] >= "09:25:00" and (t["open"] or 0) > 0]
        if not fin:
            continue
        f = fin[-1]
        pre = [t for t in ts if "09:20:00" <= t["ts"] < "09:25:00" and (t["px"] or 0) > 0]
        early = [t["px"] for t in ts if t["ts"] < "09:20:00" and (t["px"] or 0) > 0]
        px = [t["px"] for t in pre]
        imb = [x for x in (_imb(t) for t in pre) if x is not None]
        meta = dict(metas.get(s) or {})
        vol, amt = _fin_vol_amt(f)
        rows.append({"date": date, "symbol": s, "name": names.get(s) or _stock_name(s), "prev": meta.get("prev"),
                     "open": f["open"], "vol": vol, "amt": amt, "imb_fin": _imb_fin(f), "up_limit": meta.get("up"), "float_sh": meta.get("float_sh"),
                     "b1p": f["b1p"], "b1v": f["b1v"], "a1p": f["a1p"], "a1v": f["a1v"],
                     "px920": pre[0]["px"] if pre else None, "vol920": _imb_vol(pre[0]) if pre else None, "vol924": _imb_vol(pre[-1]) if pre else None,
                     "px_up": sum(1 for a, b in zip(px, px[1:]) if b >= a), "px_steps": max(len(px) - 1, 0),
                     "prev_amt": prev_amt.get(s), "avg5_amt": avg5.get(s),
                     "px_pre_max": max(early) if early else None, "px924": pre[-1]["px"] if pre else None,
                     "imb920": imb[0] if imb else None, "imb924": imb[-1] if imb else None, "imb_max": max(imb) if imb else None,
                     "imb_up": sum(1 for a, b in zip(imb, imb[1:]) if b >= a) if imb else None, "imb_steps": max(len(imb) - 1, 0) if imb else None})
    # 匹配量放大倍数（9:20 → 9:25）在当天全市场的百分位：1.0 = 最大
    vg = sorted((r["vol"] / r["vol920"], i) for i, r in enumerate(rows) if r.get("vol920") and r.get("vol"))
    for k, (_, i) in enumerate(vg):
        rows[i]["vg_pct"] = (k + 1) / len(vg)
    for r in rows:
        r.setdefault("vg_pct", None)
    with db.tx() as cx:
        cx.execute("DELETE FROM auc_day WHERE date=?", (date,))
        if rows:
            cols = list(rows[0])
            cx.executemany(f"INSERT INTO auc_day ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                           [tuple(r[c] for c in cols) for r in rows])
    return len(rows)


def _fin_vol_amt(f):
    """竞价成交量（股）和成交额（元）。单一价格撮合，成交额 = 量 × 竞价价；拿腾讯的万元成交额核一下单位：
    量 × 价 是它的 100 倍左右 → 量其实是股却被 ×100 了（科创板 2026-12-21 前存的、北交所等），除回去；
    还对不上（差超过 0.51 万，腾讯按万四舍五入）就用腾讯的成交额。"""
    vol, o, amt_t = f.get("vol"), f.get("open") or 0, f.get("amt")
    if not vol or not o:
        return vol, amt_t
    if amt_t and 50 < vol * o / amt_t < 200:
        vol = vol / 100
    cand = round(vol * o, 2)
    if amt_t and abs(cand - amt_t) > 5100 + 1e-4 * amt_t:
        return vol, amt_t
    return vol, cand


def _imb_fin(f):
    """撮合后挂在竞价价上没成交的量（股）：买一价 = 竞价价 → +买一量；卖一价 = 竞价价 → −卖一量；都不是 → 0。和同花顺 auction_unmatched 同口径（它按手）。"""
    o = f.get("open") or 0
    if not o:
        return None
    if f.get("b1p") and abs(f["b1p"] - o) < 1e-6 and f.get("b1v"):
        return f["b1v"] * 100
    if f.get("a1p") and abs(f["a1p"] - o) < 1e-6 and f.get("a1v"):
        return -f["a1v"] * 100
    return 0


def _stock_name(symbol):
    r = db.q1("SELECT name FROM stocks WHERE symbol=?", (symbol,))
    return r["name"] if r else None


def _schedule(day, has_watch):
    """(时刻, 是否全市场)：9:15–9:26 每分钟第 5 秒全市场；有自选股时 9:20–9:24 每分钟第 20/35/50 秒只拍自选股。"""
    out = []
    cur = dt.datetime.combine(day, T_START).replace(second=5)
    last = dt.datetime.combine(day, T_LAST).replace(second=5)
    while cur <= last:
        out.append((cur, True))
        if has_watch and dt.time(9, 20) <= cur.time() < dt.time(9, 25):
            out += [(cur.replace(second=x), False) for x in WATCH_EXTRA]
        cur += dt.timedelta(minutes=1)
    return out


def _local(t):
    """market.now() 带时区，计划时刻是本地无时区的：统一成北京时间、去掉时区再比（2026-12-18 首日因此没记上）。"""
    return t.astimezone(market.TZ).replace(tzinfo=None) if t.tzinfo else t


def run(now=None, sleep=time.sleep):
    """9:14 由定时器启动，每分钟第 5 秒拍一次快照到 9:26，然后算当天指标。"""
    from .jobs import Run
    R = Run("auction")
    date = R.date
    try:
        if not market.is_trading_day(market.today()):
            R.step("交易日检查", "skipped", "非交易日")
            R.finish("skipped", "非交易日")
            return R.id
        R.step("交易日检查", "ok")
        init()
        uni, watch = universe(), watch_symbols()
        if not uni:
            R.step("证券列表", "warn", "证券列表是空的，只记自选股")
        n_ok, n_bad, shots, extra, n_live = 0, 0, 0, 0, 0
        for cur, full in _schedule(market.today(), bool(watch)):
            now_ = _local((now or market.now)())
            if now_ < cur:
                sleep((cur - now_).total_seconds())
            elif (now_ - cur).total_seconds() > (50 if full else 10):      # 启动晚了：错过的不补
                continue
            try:
                n, bad, _ = snapshot(date, cur.strftime("%H:%M:%S"), uni if full else {}, watch)
                if full and watch and cur.time() < dt.time(9, 26):
                    n_live += ths_live(date, cur.strftime("%H:%M:%S"), watch)
                if full:
                    n_ok, n_bad, shots = n_ok + n, n_bad + bad, shots + 1
                else:
                    extra += 1
            except Exception as e:      # noqa: BLE001  一次失败不影响后面
                log.exception("竞价快照失败 %s", cur)
                n_bad += full
                if full:
                    R.step(f"快照 {cur:%H:%M}", "warn", type(e).__name__)
        R.step("竞价快照", "ok" if shots and not n_bad else ("warn" if shots else "failed"),
               f"{shots} 次，平均每次 {n_ok // max(shots, 1)} 只" + (f"，{n_bad} 批取不到" if n_bad else "")
               + (f"；自选股 9:20 后加拍 {extra} 次" if extra else "") + (f"；同花顺实时竞价对照 {n_live} 条" if n_live else ""))
        n = compute_day(date, uni)
        flagged = [r for r in day_rows(date) if r["tier"] in FLAG_TIERS]
        mine = set(watch)
        fm = [r for r in flagged if r["symbol"] in mine]
        R.step("竞价指标", "ok" if n else "warn", f"{n} 只有竞价成交；按 {RULES['version']} 标记抢筹 {len(flagged)} 只"
               + (f"，自选股 {len(fm)} 只：{'、'.join(r['name'] or r['symbol'] for r in fm[:6])}" if fm else "，自选股没有"))
        opp_step(R, date, watch)
        ths_step(R, date, sorted(set(uni) | set(watch)), sleep=sleep)     # 指标先算完再核对，同花顺慢或取不到都不耽误页面
        R.finish("ok" if n else "warn")
    except Exception as e:      # noqa: BLE001
        log.exception("竞价记录失败")
        R.finish("failed", f"{type(e).__name__}: {e}"[:200])
    return R.id


def ths_live(date, ts, watch):
    """自选股这一分钟的同花顺实时竞价（一次请求），存 auc_ths_live；取不到返回 0，不影响腾讯快照。"""
    from . import hithink
    if not hithink.configured():
        return 0
    syms = [s for s in sorted(watch) if s.split(".")[-1] in ("SH", "SZ")][:100]
    try:
        d = hithink.get("/api/a-share/auction/snapshot", {"thscodes": ",".join(syms), "stage": "live"}) or {}
    except Exception as e:      # noqa: BLE001
        log.info("同花顺实时竞价没取到 %s：%s", ts, e)
        return 0
    rows = [(date, ts, x["thscode"], x.get("auction_price"), x.get("auction_volume"), x.get("auction_amount"), x.get("auction_unmatched"))
            for x in d.get("item") or [] if x.get("thscode")]
    with db.tx() as cx:
        cx.executemany("INSERT OR REPLACE INTO auc_ths_live VALUES (?,?,?,?,?,?,?)", rows)
        cx.execute("DELETE FROM auc_ths_live WHERE date<?", (str(dt.date.fromisoformat(date) - dt.timedelta(days=30)),))
    return len(rows)


OPP_PATH = "/api/a-share/special-data/auction-stock-opportunities"


def ths_opps(date, max_pages=80):
    """同花顺“集合竞价个股机会筛选”某天的全部异动标签（每页 20 条，翻到底）存 auc_opp。返回条数。"""
    from . import hithink
    rows, page = [], 1
    while page <= max_pages:
        d = hithink.get(OPP_PATH, {"date": date, "page": page}) or {}
        if d.get("trade_date") and d["trade_date"] != date:
            break                               # 这天没有数据时接口会回最近一天，不能存错日期
        for x in d.get("item") or []:
            if not x.get("thscode") or not x.get("warn_type"):
                continue
            ts = x.get("warn_timestamp")
            ts = dt.datetime.fromtimestamp(ts / 1000, market.TZ).strftime("%H:%M:%S") if ts else None
            num = lambda k: float(x[k]) if x.get(k) not in (None, "") else None      # noqa: E731
            rows.append((date, x["thscode"], str(x["warn_type"]), x.get("warn_name"), x.get("name"), ts,
                         num("bid_price"), num("bid_change_ratio"), num("bid_amount"), num("previous_amount"),
                         num("bid_volume"), num("previous_volume"), x.get("explain"), x.get("grade")))
        if not (d.get("pagination") or {}).get("has_next"):
            break
        page += 1
    if rows:
        with db.tx() as cx:
            cx.execute("DELETE FROM auc_opp WHERE date=?", (date,))
            cx.executemany("INSERT OR REPLACE INTO auc_opp VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    return len(rows)


def opp_step(R, date, watch):
    from . import hithink
    if not hithink.configured():
        R.step("同花顺异动标签", "skipped", "没有配置同花顺 API Key")
        return
    try:
        n = ths_opps(date)
        hot = db.q("SELECT symbol, name FROM auc_opp WHERE date=? AND warn_name='竞价抢筹'", (date,))
        mine = [r["name"] or r["symbol"] for r in hot if r["symbol"] in set(watch)]
        R.step("同花顺异动标签", "ok" if n else "warn", f"{n} 条，其中竞价抢筹 {len(hot)} 只"
               + (f"，自选股 {len(mine)} 只：{'、'.join(mine[:6])}" if mine else "，自选股没有"))
    except Exception as e:      # noqa: BLE001
        log.warning("同花顺异动标签没取到：%s", e)
        R.step("同花顺异动标签", "warn", f"{type(e).__name__}: {e}"[:120])


def opps(date, symbols=None):
    """{symbol: [标签, …]}（同一只可能有几个标签，按时间排）。"""
    q, args = "SELECT * FROM auc_opp WHERE date=?", [date]
    if symbols is not None:
        if not symbols:
            return {}
        q += f" AND symbol IN ({','.join('?' * len(symbols))})"
        args += list(symbols)
    out = {}
    for r in db.q(q + " ORDER BY ts", args):
        out.setdefault(r["symbol"], []).append(dict(r))
    return out


def ths_step(R, date, symbols, sleep=time.sleep):
    try:
        got, why = ths_final(date, symbols, sleep=sleep)
        R.step("同花顺核对", "ok" if got else "skipped", f"官方竞价终态 {got} 只" if got else why)
    except Exception as e:      # noqa: BLE001
        log.warning("同花顺竞价终态没取到：%s", e)
        R.step("同花顺核对", "warn", f"{type(e).__name__}: {e}"[:120])


def ths_final(date, symbols, sleep=time.sleep, waits=3):
    """同花顺官方竞价终态（每次最多 100 只）存 auc_ths。返回 (只数, 没取的原因)。
    接口的 data_status 实际是 final / live 等；只有一条都没返回时才当“还没准备好”，整次最多等 waits 回、每回 30 秒，
    等完还没有就放弃（2026-12-21 曾因只认 ready 每批都等 90 秒，卡住了后面的指标计算）。"""
    from . import hithink
    if not hithink.configured():
        return 0, "没有配置同花顺 API Key"
    syms = [s for s in symbols if s.split(".")[-1] in ("SH", "SZ")]
    rows = []
    for i in range(0, len(syms), 100):
        part = syms[i:i + 100]
        while True:
            d = hithink.get("/api/a-share/auction/snapshot", {"thscodes": ",".join(part), "stage": "final"}) or {}
            if d.get("item") or waits <= 0:
                break
            waits -= 1
            sleep(30)
        for x in d.get("item") or []:
            if not x.get("thscode"):
                continue
            rows.append((date, x["thscode"], x.get("auction_price"), x.get("auction_pct"), x.get("auction_volume"), x.get("auction_amount"),
                         x.get("auction_unmatched"), x.get("auction_turnover_pct"), x.get("auction_yesterday_ratio_pct"),
                         x.get("auction_volume_ratio"), x.get("pre_close_price"), x.get("float_market_cap")))
    with db.tx() as cx:
        cx.executemany("INSERT OR REPLACE INTO auc_ths VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        cx.execute("DELETE FROM auc_ths WHERE date<?", (str(dt.date.fromisoformat(date) - dt.timedelta(days=60)),))
    return len(rows), ""


def recompute(date=None):
    """管理员补算：用已经存下的快照重算某天的竞价指标，再取一次同花顺官方终态。后台线程跑，记一条任务。"""
    import threading
    from .jobs import Run
    date = date or str(market.today())
    if not db.q1("SELECT 1 FROM auc_tick WHERE date=? LIMIT 1", (date,)):
        return {"ok": False, "msg": f"{date} 没有竞价快照"}

    def go():
        R = Run("auction", date)
        try:
            n = compute_day(date)
            flagged = [r for r in day_rows(date) if r["tier"] in FLAG_TIERS]
            R.step("竞价指标（补算）", "ok" if n else "warn", f"{n} 只有竞价成交；标记抢筹 {len(flagged)} 只")
            opp_step(R, date, watch_symbols())
            ths_step(R, date, sorted(set(universe()) | set(watch_symbols())))
            R.finish("ok" if n else "warn")
        except Exception as e:      # noqa: BLE001
            log.exception("竞价补算失败")
            R.finish("failed", f"{type(e).__name__}: {e}"[:200])
    threading.Thread(target=go, daemon=True).start()
    return {"ok": True, "msg": f"已开始补算 {date}"}


def check(symbols=None):
    """管理员检查竞价记录：最近几次任务、各表最新日期和条数、同花顺官方竞价终态样例和腾讯记录的对比。"""
    from . import hithink
    runs = []
    for r in db.q("SELECT * FROM run WHERE task='auction' ORDER BY id DESC LIMIT 5"):
        r["steps"] = db.q("SELECT step,status,note,ts FROM run_step WHERE run_id=? ORDER BY rowid", (r["id"],))
        runs.append(r)
    tabs = {}
    for t in ("auc_tick", "auc_day", "auc_meta", "auc_eod", "auc_ths"):
        r = db.q1(f"SELECT MAX(date) d FROM {t}")
        tabs[t] = {"last": r["d"], "rows": db.q1(f"SELECT COUNT(*) n FROM {t} WHERE date=?", (r["d"],))["n"] if r["d"] else 0}
    nd = market.today() + dt.timedelta(days=1)
    while not market.is_trading_day(nd):
        nd += dt.timedelta(days=1)
    for t in ("auc_opp", "auc_ths_live"):
        r = db.q1(f"SELECT MAX(date) d FROM {t}")
        tabs[t] = {"last": r["d"], "rows": db.q1(f"SELECT COUNT(*) n FROM {t} WHERE date=?", (r["d"],))["n"] if r["d"] else 0}
    out = {"runs": runs, "tables": tabs, "next_run": f"{nd} 09:14", "universe": len(universe()), "watch": len(watch_symbols())}
    ld = tabs["auc_ths_live"]["last"]
    if ld:      # 腾讯 vs 同花顺 竞价期间每分钟：撮合价、匹配量（股）、未匹配量（股）
        tk = {(r["ts"], r["symbol"]): r for r in db.q("SELECT * FROM auc_tick WHERE date=?", (ld,))}
        cmp_ = []
        for r in db.q("SELECT * FROM auc_ths_live WHERE date=? ORDER BY symbol, ts", (ld,)):
            t = tk.get((r["ts"], r["symbol"]))
            if t:
                cmp_.append({"ts": r["ts"], "symbol": r["symbol"], "qq_px": t["px"], "ths_px": r["price"],
                             "qq_vol": _imb_vol(t), "ths_vol": (r["vol"] or 0) * 100, "qq_imb": _imb(dict(t)), "ths_imb": (r["unmatched"] or 0) * 100})
        out["live"] = {"date": ld, "n": len(cmp_), "px_diff": sum(1 for x in cmp_ if x["qq_px"] and x["ths_px"] and abs(x["qq_px"] - x["ths_px"]) > 1e-6),
                       "sample": cmp_[:24]}
    if hithink.configured():
        syms = (symbols or watch_symbols() or ["600519.SH", "000001.SZ"])[:20]
        try:
            d = hithink.get("/api/a-share/auction/snapshot", {"thscodes": ",".join(syms), "stage": "final"}) or {}
            items = d.get("item") or []
            out["ths"] = {"phase": d.get("auction_phase"), "status": d.get("data_status"), "n": len(items), "sample": items[:3]}
            day = tabs["auc_day"]["last"]
            if day:
                ours = {r["symbol"]: r for r in db.q(f"SELECT symbol, open, vol, amt FROM auc_day WHERE date=? AND symbol IN ({','.join('?' * len(syms))})", (day, *syms))}
                ths = {r["symbol"]: r for r in db.q(f"SELECT * FROM auc_ths WHERE date=? AND symbol IN ({','.join('?' * len(syms))})", (day, *syms))}
                out["compare"] = [{"symbol": s, "ours": ours.get(s), "ths": ths.get(s)} for s in syms if s in ours or s in ths][:10]
        except hithink.HithinkError as e:
            out["ths_error"] = str(e)
    return out


def _imb_vol(t):
    """竞价期间腾讯的匹配量（股）：9:25 前 vol 是 0，匹配量在买一量 = 卖一量（手）。"""
    if t.get("vol"):
        return t["vol"]
    if t.get("b1p") and t.get("a1p") and abs(t["b1p"] - t["a1p"]) < 1e-6:
        return min(t.get("b1v") or 0, t.get("a1v") or 0) * 100
    return None


def eod(date=None):
    """15:35 市场任务：全市场收盘存 auc_eod（明天算竞价额比、看今天抢筹的结果用）；顺带清理旧快照。"""
    init()
    date = str(date or market.today())
    raw, bad = fetch_raw(sorted(set(universe()) | set(watch_symbols())))
    rows = []
    for s, f in raw.items():
        r = _row(f)
        if not r["vol"] or not r["px"] or not (r["time"] or "").startswith(date.replace("-", "")):
            continue        # 停牌 / 不是今天的行情
        rows.append((date, s, r["open"], r["px"], _f(f[33]), _f(f[34]), r["amt"]))
    with db.tx() as cx:
        cx.executemany("INSERT OR REPLACE INTO auc_eod VALUES (?,?,?,?,?,?,?)", rows)
        cut = str(dt.date.fromisoformat(date) - dt.timedelta(days=60))
        cx.execute("DELETE FROM auc_tick WHERE date<?", (cut,))
        cx.execute("DELETE FROM auc_raw WHERE date<?", (str(dt.date.fromisoformat(date) - dt.timedelta(days=30)),))
    return len(rows), bad


# ---------------- 读 ----------------
def classify_v0(r):
    """v0（只看高开幅度和竞价额）：返回 (标记, 说明)，标记：涨停抢筹 / 强 / 中 / None。留着和 v1 对照。"""
    if not r.get("open") or not r.get("prev"):
        return None, ""
    gap = r["open"] / r["prev"] - 1
    amt = r.get("amt") or 0
    ratio = amt / r["prev_amt"] if r.get("prev_amt") else None
    at_limit = bool(r.get("up")) and r["open"] >= r["up"] - 0.005
    if at_limit:
        seal = (r.get("b1v") or 0) * 100 * r["open"] if (r.get("b1p") or 0) >= r["up"] - 0.005 else 0
        if seal >= RULES["limit_seal"]:
            return "涨停抢筹", f"竞价涨停，没成交的买单约 {seal / 1e8:.2f} 亿"
        return None, "竞价涨停，但没成交的买单不多"
    up_trend = r.get("px920") is None or r["open"] >= r["px920"] - 1e-9
    for k, name in (("strong", "强"), ("mid", "中")):
        c = RULES[k]
        if c["gap"][0] <= gap < c["gap"][1] and ratio is not None and ratio >= c["ratio"] and amt >= c["amt"] and up_trend:
            return name, f"高开 {gap * 100:.1f}%，竞价额 {amt / 1e8:.2f} 亿 = 昨天成交额的 {ratio * 100:.0f}%"
    return None, ""


def dynamics(r):
    """9:20–9:25（不能撤单）的走势：撮合价、未匹配买单、匹配量；外加 9:20 前虚拉。返回 dict。"""
    o = r.get("open")
    d = {"px": None, "imb": None, "vol_grow": None, "fake": None}
    if o and r.get("px920"):
        ch = o / r["px920"] - 1
        d["px_ch"] = ch
        d["px"] = "升" if ch >= RULES["px_flat"] else ("平" if ch > -RULES["px_flat"] else "降")
    i0, i1 = r.get("imb920"), r.get("imb924")
    if i1 is not None:
        if i1 <= 0:
            d["imb"] = "卖单多"
        elif o and i1 * o < RULES["imb_min_amt"]:
            d["imb"] = "买单太少"
        elif i1 >= max(i0 or 0, 0):
            d["imb"] = "买单增加"
        else:
            d["imb"] = "买单减少"
    if r.get("vol920") and r.get("vol"):
        d["vol_grow"] = r["vol"] / r["vol920"]
    d["vg_pct"] = r.get("vg_pct")
    d["vol_up"] = (d["vg_pct"] >= RULES["vol_up_pct"]) if d["vg_pct"] is not None else (d["vol_grow"] or 0) >= RULES["vol_grow_strong"]
    if o and r.get("px_pre_max") and r["px_pre_max"] >= o * (1 + RULES["fake_spike"]):
        d["fake"] = r["px_pre_max"] / o - 1
    return d


def rise3(d):
    """复核同花顺竞价抢筹用：9:20 后（不能撤单）撮合价、未匹配买单、匹配量三项是不是同时抬升。
    返回 (抬升项数, 结论, [各项是否抬升])。不看高开和竞价额门槛——那是 v1 标记的事。"""
    parts = [d["px"] == "升", d["imb"] == "买单增加", bool(d.get("vol_up"))]
    n = sum(parts)
    tag = ("三项同升" + ("（9:20 前虚拉）" if d["fake"] else "")) if n == 3 else ("两项抬升" if n == 2 else "不认可")
    return n, tag, parts


def score(r, d, gap, ratio):
    """0–100 的竞价强度，给自选股排序看：价 25 + 未匹配买单 35 + 匹配量 20 + 竞价额占比 20，9:20 前虚拉扣 15。"""
    sc = {"升": 25, "平": 15, "降": 0}.get(d["px"], 10)
    sc += {"买单增加": 35, "买单太少": 12, "买单减少": 12, "卖单多": 0}.get(d["imb"], 15)
    if d.get("vg_pct") is not None:      # v2：匹配量看全市场排名
        sc += 20 if d["vg_pct"] >= RULES["vol_up_pct"] else (10 if d["vg_pct"] >= 0.5 else 0)
    else:
        vg = d["vol_grow"]
        sc += 20 if vg and vg >= 2 else (10 if vg and vg >= 1.3 else 0)
    sc += 20 if ratio and ratio >= 0.10 else (10 if ratio and ratio >= 0.05 else 0)
    if d["fake"]:
        sc -= 15
    if gap is not None and gap < 0:
        sc = min(sc, 40)
    # 走势不对的封顶：抬价但买单被吃掉、未匹配的是卖单、撮合价走低
    if d["imb"] == "卖单多" or d["px"] == "降":
        sc = min(sc, 40)
    elif d["imb"] in ("买单减少", "买单太少") and d["px"] == "升":
        sc = min(sc, 50)
    return max(0, min(100, sc))


def classify(r):
    """v1：返回 (标记, 说明, 理由列表, 强度分)。标记：涨停抢筹 / 强 / 中 / 弱 / None。
    “弱”= 高开、竞价额也够，但 9:20 后撮合价走低、抬价时未匹配买单在减少、或未匹配的是卖单——抬价没人接着买。"""
    if not r.get("open") or not r.get("prev"):
        return None, "", [], None
    gap = r["open"] / r["prev"] - 1
    amt = r.get("amt") or 0
    ratio = amt / r["prev_amt"] if r.get("prev_amt") else None
    d = dynamics(r)
    why = []
    if d["px"]:
        why.append({"升": f"9:20 后撮合价抬升 {d['px_ch'] * 100:.1f}%", "平": "9:20 后撮合价持平",
                    "降": f"9:20 后撮合价走低 {d['px_ch'] * 100:.1f}%"}[d["px"]])
    if d["imb"]:
        i0, i1 = r.get("imb920") or 0, r.get("imb924") or 0
        amt_ = lambda x: f"{abs(x) * r['open'] / 1e4:.0f} 万"      # noqa: E731
        why.append({"买单增加": f"未匹配买单增加（{amt_(i0)} → {amt_(i1)}）",
                    "买单太少": f"未匹配买单只有 {amt_(i1)}（不到 {RULES['imb_min_amt'] / 1e4:.0f} 万）",
                    "买单减少": f"未匹配买单减少（{amt_(i0)} → {amt_(i1)}）",
                    "卖单多": f"未匹配的是卖单（约 {amt_(i1)}）"}[d["imb"]])
    else:
        why.append("没取到未匹配量")
    if d["vol_grow"]:
        why.append(f"匹配量放大 {d['vol_grow']:.1f} 倍" + (f"（全市场前 {max(1, round((1 - d['vg_pct']) * 100))}%）" if d.get("vg_pct") is not None else ""))
    if d["fake"]:
        why.append(f"9:20 前冲高 {d['fake'] * 100:.1f}% 又回落（可撤单阶段）")
    sc = score(r, d, gap, ratio)

    at_limit = bool(r.get("up")) and r["open"] >= r["up"] - 0.005
    if at_limit:
        seal = (r.get("b1v") or 0) * 100 * r["open"] if (r.get("b1p") or 0) >= r["up"] - 0.005 else 0
        if seal >= RULES["limit_seal"]:
            trend = "，9:20 后封单在加" if d["imb"] == "买单增加" else ("，但 9:20 后封单在减" if d["imb"] == "买单减少" else "")
            return "涨停抢筹", f"竞价涨停，没成交的买单约 {seal / 1e8:.2f} 亿{trend}", why, max(sc, 80)
        return None, "竞价涨停，但没成交的买单不多", why, sc

    base = f"高开 {gap * 100:.1f}%，竞价额 {amt / 1e8:.2f} 亿" + (f" = 昨天成交额的 {ratio * 100:.0f}%" if ratio is not None else "")
    gate = {}
    for k in ("strong", "mid"):
        c = RULES[k]
        gate[k] = c["gap"][0] <= gap < c["gap"][1] and ratio is not None and ratio >= c["ratio"] and amt >= c["amt"]
    if not gate["mid"]:
        return None, "", why, sc
    if d["imb"] is None:        # 没有未匹配量：退回 v0 判断，说明里写清楚
        t, w = classify_v0(r)
        return t, (w + "（未匹配量缺失，按 v0 判断）") if t else "", why, sc
    weak = d["px"] == "降" or d["imb"] in ("卖单多", "买单减少", "买单太少")
    if weak:
        reason = ("9:20 后撮合价走低" if d["px"] == "降" else
                  "未匹配的是卖单" if d["imb"] == "卖单多" else
                  f"未匹配买单不到 {RULES['imb_min_amt'] / 1e4:.0f} 万" if d["imb"] == "买单太少" else "抬价时未匹配买单在减少，没人接着买")
        return "弱", f"{base}；{reason}", why, sc
    tier = "强" if gate["strong"] and d["vol_up"] else "中"
    if d["fake"]:
        tier = "中" if tier == "强" else "弱"
    return tier, f"{base}；9:20 后价、买单、匹配量一起往上" + ("（但 9:20 前有虚拉，降一档）" if d["fake"] else ""), why, sc


def _enrich(r, eod0, eod1, day1):
    r = dict(r)
    r["up"] = r.get("up_limit")
    r["gap"] = r["open"] / r["prev"] - 1 if r.get("open") and r.get("prev") else None
    r["ratio"] = r["amt"] / r["prev_amt"] if r.get("amt") and r.get("prev_amt") else None
    r["ratio5"] = r["amt"] / r["avg5_amt"] if r.get("amt") and r.get("avg5_amt") else None
    r["turnover"] = r["vol"] / r["float_sh"] if r.get("vol") and r.get("float_sh") else None
    r["vol_grow"] = r["vol"] / r["vol920"] if r.get("vol920") and r.get("vol") else None      # 9:20 → 9:25 撮合完成
    r["seal"] = (r.get("b1v") or 0) * 100 * (r.get("b1p") or 0) if r.get("up") and (r.get("b1p") or 0) >= r["up"] - 0.005 else None
    r["tier"], r["why"], r["reasons"], r["score"] = classify(r)
    r["tier_v0"], _ = classify_v0(r)
    dd = dynamics(r)
    r["rise_n"], r["rise_tag"], r["rise_parts"] = rise3(dd)
    r["fake"] = dd["fake"]
    r["imb924_amt"] = r["imb924"] * r["open"] if r.get("imb924") is not None and r.get("open") else None
    r["imb920_amt"] = r["imb920"] * r["open"] if r.get("imb920") is not None and r.get("open") else None
    r["px_ch"] = r["open"] / r["px920"] - 1 if r.get("open") and r.get("px920") else None
    e0, e1 = eod0.get(r["symbol"]), eod1.get(r["symbol"])
    r["close"] = e0["close"] if e0 else None
    r["ret_oc"] = r["close"] / r["open"] - 1 if r["close"] and r.get("open") else None      # 开盘买、当天收盘
    r["ret_pc"] = r["close"] / r["prev"] - 1 if r["close"] and r.get("prev") else None
    r["next_close"] = e1["close"] if e1 else None
    r["ret_o1"] = r["next_close"] / r["open"] - 1 if r["next_close"] and r.get("open") else None    # 开盘买、次日收盘
    d1 = day1.get(r["symbol"])
    r["next_open"] = (d1 and d1["open"]) or (e1 and e1["open"]) or None
    return r


def _eod(date):
    return {r["symbol"]: r for r in db.q("SELECT * FROM auc_eod WHERE date=?", (date,))} if date else {}


def _next_date(date):
    r = db.q1("SELECT MIN(date) d FROM auc_eod WHERE date>?", (date,))
    return r["d"] if r else None


def day_rows(date, symbols=None):
    init()
    if symbols is not None:
        if not symbols:
            return []
        rows = db.q(f"SELECT * FROM auc_day WHERE date=? AND symbol IN ({','.join('?' * len(symbols))})", (date, *symbols))
    else:
        rows = db.q("SELECT * FROM auc_day WHERE date=?", (date,))
    d1 = _next_date(date)
    eod0, eod1 = _eod(date), _eod(d1)
    day1 = {r["symbol"]: r for r in db.q("SELECT symbol, open FROM auc_day WHERE date=?", (d1,))} if d1 else {}
    return [_enrich(r, eod0, eod1, day1) for r in rows]


def dates(limit=30):
    init()
    return [r["date"] for r in db.q("SELECT DISTINCT date FROM auc_day ORDER BY date DESC LIMIT ?", (limit,))]


TIER_ORDER = {"涨停抢筹": 0, "强": 1, "中": 2, "弱": 3, None: 9}


def stats(limit_days=60):
    """各标记的事后结果：开盘买到当天收盘、到次日收盘。对照组 = 同样高开 1%–9.5% 但没标记的。"""
    ds = sorted(dates(limit_days))
    groups = {}
    n_days = 0
    for d in ds:
        rows = [r for r in day_rows(d) if r["ret_oc"] is not None]
        if not rows:
            continue
        n_days += 1
        op = opps(d)
        for r in rows:
            ks = [r["tier"] or ("同样高开没标记" if r["gap"] is not None and 0.01 <= r["gap"] < 0.095 else None)]
            if r["tier_v0"] in ("强", "中"):
                ks.append("v0·" + r["tier_v0"])
            names = {x["warn_name"] for x in op.get(r["symbol"], [])}
            ks += ["同花顺·" + w for w in ("竞价抢筹", "竞价砸盘") if w in names]
            if "竞价抢筹" in names:
                ks.append("同花顺·竞价抢筹·复核三项同升" if r["rise_n"] == 3 else "同花顺·竞价抢筹·复核没过")
            for k in ks:
                if not k:
                    continue
                g = groups.setdefault(k, {"oc": [], "o1": []})
                g["oc"].append(r["ret_oc"])
                if r["ret_o1"] is not None:
                    g["o1"].append(r["ret_o1"])
    out = []
    for k in ("涨停抢筹", "强", "中", "弱", "同样高开没标记", "同花顺·竞价抢筹", "同花顺·竞价抢筹·复核三项同升", "同花顺·竞价抢筹·复核没过", "同花顺·竞价砸盘", "v0·强", "v0·中"):
        g = groups.get(k)
        if not g:
            continue
        oc, o1 = g["oc"], g["o1"]
        out.append({"tier": k, "n": len(oc), "oc_avg": sum(oc) / len(oc), "oc_win": sum(x > 0 for x in oc) / len(oc),
                    "o1_n": len(o1), "o1_avg": sum(o1) / len(o1) if o1 else None,
                    "o1_win": sum(x > 0 for x in o1) / len(o1) if o1 else None})
    return {"days": n_days, "rows": out, "need_days": 15}


def view(symbols, date=None):
    ds = dates()
    date = date or (ds[0] if ds else None)
    if not date:
        return {"date": None, "dates": [], "rules": RULES, "mine": [], "market": [], "limit": [], "stats": stats(), "today": str(market.today())}
    allr = day_rows(date)
    mine_set = set(symbols)
    key = lambda r: (TIER_ORDER.get(r["tier"], 9), -(r["ratio"] or 0))      # noqa: E731
    mine = sorted([r for r in allr if r["symbol"] in mine_set], key=lambda r: (TIER_ORDER.get(r["tier"], 9), -(r["score"] or 0)))
    op = opps(date)
    for r in allr:
        r["ths"] = [x["warn_name"] for x in op.get(r["symbol"], [])]
    # 我的自选只放有同花顺异动标签的（2026-12-21 用户要求）；这天没取到同花顺标签就全放，页面上说明
    mine_all = len(mine)
    if op:
        mine = sorted([r for r in mine if r["ths"]], key=lambda r: ("竞价抢筹" not in r["ths"], -r["rise_n"], -(r["score"] or 0)))
    tk = _ticks_many([r["symbol"] for r in mine], date)
    for r in mine:
        r["ticks"] = tk.get(r["symbol"], [])
    flagged = [r for r in allr if r["tier"] in ("强", "中")]
    lim = sorted([r for r in allr if r["tier"] == "涨停抢筹"], key=lambda r: -(r["seal"] or 0))
    # 同花顺竞价抢筹用我们的逻辑复核后只放最强 10 只（同花顺的 grade 基本都是 0、不能排强弱）：
    # 9:20 后撮合价、未匹配买单、匹配量三项同时抬升的排前面（虚拉的靠后），再按强度分、竞价额占昨天成交额
    hot = sorted([r for r in allr if "竞价抢筹" in r["ths"]],
                 key=lambda r: (-r["rise_n"], bool(r["fake"]), -(r["score"] or 0), -(r["ratio"] or 0)))
    return {"date": date, "dates": ds, "rules": RULES, "today": str(market.today()),
            "mine": mine, "market": sorted(flagged, key=key)[:60], "limit": lim[:40], "ths_hot": hot[:10],
            "counts": {"all": len(allr), "flagged": len(flagged) + len(lim), "ths_hot": len(hot),
                       "ths_hot3": sum(1 for r in hot if r["rise_n"] == 3), "mine_all": mine_all, "mine_filtered": bool(op), "ths_opp": sum(map(len, op.values()))},
            "stats": stats()}


def known_symbols(symbols, date=None):
    """这些股票里这天（默认最近一天）有竞价记录的。"""
    date = date or (dates(1) or [None])[0]
    if not date or not symbols:
        return set()
    return {r["symbol"] for r in db.q(f"SELECT symbol FROM auc_day WHERE date=? AND symbol IN ({','.join('?' * len(symbols))})", (date, *symbols))}


def summary(symbols):
    """首页卡片：今天（最近一次记录）自选股里标记为抢筹的。"""
    ds = dates(1)
    if not ds:
        return {"date": None, "n": 0, "items": []}
    rows = [r for r in day_rows(ds[0], list(symbols)) if r["tier"] in FLAG_TIERS]
    rows.sort(key=lambda r: TIER_ORDER.get(r["tier"], 9))
    return {"date": ds[0], "today": str(market.today()), "n": len(rows),
            "items": [{"symbol": r["symbol"], "name": r["name"], "tier": r["tier"], "gap": r["gap"]} for r in rows]}


def _ticks_many(symbols, date):
    """自选股的竞价走势（画小图用）：[时刻, 撮合价, 匹配量, 未匹配量]。"""
    if not symbols:
        return {}
    out = {}
    for t in db.q(f"SELECT * FROM auc_tick WHERE date=? AND symbol IN ({','.join('?' * len(symbols))}) ORDER BY ts", (date, *symbols)):
        t = dict(t)
        if t["ts"] > "09:25:30":
            continue
        out.setdefault(t["symbol"], []).append([t["ts"], t["px"], t["vol"], _imb(t)])
    return out


def ticks(symbol, date):
    init()
    return [dict(r, imb=_imb(dict(r))) for r in db.q("SELECT * FROM auc_tick WHERE date=? AND symbol=? ORDER BY ts", (date, symbol))]
