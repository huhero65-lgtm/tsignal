"""板块热点（2026-12-02 起）：用户手动添加 / 删除要跟踪的板块（东方财富概念板块，下拉列表选择），
添加时由用户手动分成三类（一类最热），系统跟踪走势、算热度分（参考）并给出规则分析；Claude 每天收盘后写的点评另外同步过来。

数据：东方财富
- 板块列表：push2 clist（概念 m:90+t:3，带今日涨幅，下拉列表按涨幅排序）
- 板块日K：push2his kline（secid=90.BKxxxx），沪深300 用 secid=1.000300 做强弱对照
- 实时行情：push2 ulist（含上涨 / 下跌家数、领涨股）
- 成分股：push2 clist fs=b:BKxxxx
"""
import json
import logging
import threading
import time
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

from . import config, db, health, instruments, market

log = logging.getLogger("tsignal.sectors")

EM = ["push2.eastmoney.com", "82.push2.eastmoney.com", "17.push2.eastmoney.com", "push2delay.eastmoney.com"]   # push2delay：主站断连时的备用
EMH = ["push2his.eastmoney.com", "7.push2his.eastmoney.com", "33.push2his.eastmoney.com", "push2delay.eastmoney.com"]
KINDS = {"concept": ("概念", "m:90+t:3")}          # 只用概念板块（用户要求）；行业是 m:90+t:2
HS300 = "IDX000300"
MAX_WATCH = 30
CATALOG_DAYS = 3
TIERS = ((65, 1), (45, 2), (-1, 3))          # 系统按热度分给的参考分类（≥65 一类、45~65 二类）；页面分组用用户手动定的分类
_cache = {}
_lock = threading.Lock()
_http = None


class SectorError(Exception):
    pass


def _client():
    global _http
    if _http is None:
        # 不复用连接：东方财富会悄悄关掉空闲连接，复用时报 RemoteProtocolError
        _http = httpx.Client(timeout=12, limits=httpx.Limits(max_keepalive_connections=0),
                             headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36",
                                      "Referer": "https://quote.eastmoney.com/", "Connection": "close"})
    return _http


_down = {"until": 0.0}          # push2（实时行情 / 成分）断连后 5 分钟内直接走备用，免得每次请求都卡几秒


def _get(hosts, path, params):
    """依次试几个域名，每个试两次（东方财富偶尔直接断开连接）。push2 整体断连时 5 分钟内直接报错，由调用方走备用。"""
    if hosts is EM and time.time() < _down["until"]:
        raise SectorError(f"东方财富不可用（{path.rsplit('/', 2)[-2]}）：最近断连，暂用备用数据")
    last = None
    for host in hosts:
        for attempt in (0, 1):
            try:
                r = _client().get(f"https://{host}{path}", params=params)
                r.raise_for_status()
                return (r.json() or {}).get("data") or {}
            except (httpx.HTTPError, ValueError) as e:
                last = e
                time.sleep(0.3)
    if hosts is EM:
        _down["until"] = time.time() + 300
    raise SectorError(f"东方财富不可用（{path.rsplit('/', 2)[-2]}）：{type(last).__name__}")


def _cached(key, ttl, fn):
    now = time.time()
    hit = _cache.get(key)
    if hit and now - hit[0] < ttl:
        return hit[1]
    v = fn()
    _cache[key] = (now, v)
    return v


def _num(x):
    try:
        v = float(x)
        return None if np.isnan(v) else v
    except (TypeError, ValueError):
        return None


# ---------------- 板块列表 ----------------
def refresh_catalog():
    rows = []
    for kind, (_, fs) in KINDS.items():
        pn = 1
        while True:
            d = _get(EM, "/api/qt/clist/get", {"pn": pn, "pz": 100, "po": 1, "np": 1, "fltt": 2, "invt": 2, "fid": "f12",
                                                "fs": fs, "fields": "f12,f14"})
            diff, total = d.get("diff") or [], d.get("total") or 0
            for x in diff:
                code, name = str(x.get("f12", "")), str(x.get("f14", "")).strip()
                if code.startswith("BK") and name:
                    rows.append((code, name, kind, instruments.text_abbr(name)))
            if not diff or pn * 100 >= total:
                break
            pn += 1
    if len(rows) < 200:
        raise SectorError(f"板块列表不完整（{len(rows)} 个）")
    with db.tx() as c:
        c.executemany("INSERT OR REPLACE INTO board(code, name, kind, abbr, updated_at) VALUES(?,?,?,?,datetime('now','localtime'))", rows)
    return len(rows)


def _ensure_catalog():
    r = db.q1("SELECT COUNT(*) n, MAX(updated_at) t FROM board")
    stale = not r["n"] or not r["t"] or (pd.Timestamp.now() - pd.Timestamp(r["t"])).days >= CATALOG_DAYS
    if stale:
        try:
            refresh_catalog()
        except SectorError:
            if not r["n"]:
                raise


def _snapshot_path():
    return notes_dir() / "catalog.json"


def _save_snapshot(items):
    """把拿到的板块涨跌存一份；东方财富连不上时下拉列表按它排序（GitHub 的“板块数据导出”中午和收盘后也会送一份过来）。"""
    try:
        f = _snapshot_path()
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps({"at": f"{market.now():%Y-%m-%d %H:%M}", "items": items}, ensure_ascii=False), encoding="utf-8")
        tmp.replace(f)
    except OSError as e:
        log.info("板块涨跌快照没存上：%s", e)


def _load_snapshot():
    try:
        d = json.loads(_snapshot_path().read_text(encoding="utf-8"))
        items = [x for x in d.get("items") or [] if str(x.get("code", "")).startswith("BK") and x.get("name")]
        return (d.get("at"), items) if len(items) >= 200 else (None, [])
    except (OSError, ValueError, AttributeError):
        return None, []


def catalog(user_id=None, meta=None):
    """全部概念板块 + 今日涨跌（缓存 60 秒），按涨幅从高到低。东方财富连不上时用最近一份涨跌快照（meta["asof"] 写明是什么时候的），
    快照也没有就用库里的列表（不带涨跌）。"""
    meta = {} if meta is None else meta
    def go():
        out = []
        for kind, (_, fs) in KINDS.items():
            pn = 1
            while True:
                d = _get(EM, "/api/qt/clist/get", {"pn": pn, "pz": 100, "po": 1, "np": 1, "fltt": 2, "invt": 2, "fid": "f3",
                                                    "fs": fs, "fields": "f12,f14,f3"})
                diff, total = d.get("diff") or [], d.get("total") or 0
                out += [{"code": str(x["f12"]), "name": str(x["f14"]).strip(), "chg": _num(x.get("f3"))}
                        for x in diff if str(x.get("f12", "")).startswith("BK")]
                if not diff or pn * 100 >= total:
                    break
                pn += 1
        return out
    try:
        before = _cache.get("catalog")
        items = _cached("catalog", 60, go)
        meta["asof"] = None
        if len(items) >= 200 and _cache.get("catalog") is not before:      # 刚从东方财富拿到的（不是 60 秒缓存）
            with db.tx() as c:
                c.executemany("INSERT OR REPLACE INTO board(code, name, kind, abbr, updated_at) VALUES(?,?,'concept',?,datetime('now','localtime'))",
                              [(x["code"], x["name"], instruments.text_abbr(x["name"])) for x in items])
            _save_snapshot(items)
        health.mark("catalog", "ok")
    except SectorError:
        at, snap = _load_snapshot()
        if snap:
            meta["asof"] = at
            health.mark("catalog", "est", f"东方财富连不上，用 {at} 的快照")
            items = [{"code": str(x["code"]), "name": str(x["name"]).strip(), "chg": _num(x.get("chg"))} for x in snap]
            with db.tx() as c:                      # 新出的概念也补进库里（搜索用）
                c.executemany("INSERT OR IGNORE INTO board(code, name, kind, abbr, updated_at) VALUES(?,?,'concept',?,datetime('now','localtime'))",
                              [(x["code"], x["name"], instruments.text_abbr(x["name"])) for x in items])
        else:
            _ensure_catalog()
            meta["asof"] = ""
            health.mark("catalog", "missing", "东方财富连不上，也没有快照，只有名称")
            items = [{"code": r["code"], "name": r["name"], "chg": None} for r in db.q("SELECT code, name FROM board WHERE kind='concept' ORDER BY name")]
    mine = {r["code"] for r in db.q("SELECT code FROM sector_watch WHERE user_id=?", (user_id,))} if user_id else set()
    items = sorted(items, key=lambda x: -(x["chg"] if x["chg"] is not None else -999))
    return [{**x, "abbr": instruments.text_abbr(x["name"]), "added": x["code"] in mine} for x in items]


def search(q, user_id=None, limit=20):
    _ensure_catalog()
    q = (q or "").strip()
    if not q:
        return []
    like = f"%{q}%"
    rows = db.q("SELECT code, name, kind FROM board WHERE name LIKE ? OR code LIKE ? OR abbr LIKE ? "
                "ORDER BY (name = ?) DESC, LENGTH(name), kind LIMIT ?", (like, like, like.lower(), q, limit))
    mine = {r["code"] for r in db.q("SELECT code FROM sector_watch WHERE user_id=?", (user_id,))} if user_id else set()
    return [{"code": r["code"], "name": r["name"], "kind": KINDS[r["kind"]][0], "added": r["code"] in mine} for r in rows]


def name_of(code):
    r = db.q1("SELECT name, kind FROM board WHERE code=?", (code,))
    return (r["name"], KINDS.get(r["kind"], ("",))[0]) if r else (code, "")


# ---------------- 日K ----------------
def _tx_index_bars(code, lmt):
    """沪深300 日K 的备用：腾讯（东方财富断连时）。返回东方财富格式的 klines 字符串列表（成交额用 0）。"""
    r = _client().get("https://web.ifzq.gtimg.cn/appstock/app/kline/kline", params={"param": f"sh000300,day,,,{lmt}"})
    rows = ((r.json().get("data") or {}).get("sh000300") or {}).get("day") or []
    return [f"{x[0]},{x[1]},{x[2]},{x[3]},{x[4]},{x[5]},0" for x in rows]


def fetch_bars(code, lmt=320):
    secid = "1.000300" if code == HS300 else f"90.{code}"
    try:
        d = _get(EMH, "/api/qt/stock/kline/get", {"secid": secid, "klt": 101, "fqt": 0, "lmt": lmt, "end": "20500101",
                                                  "fields1": "f1,f2,f3", "fields2": "f51,f52,f53,f54,f55,f56,f57"})
        kl = d.get("klines") or []
        src = "ok"
    except SectorError:
        if code != HS300:
            raise
        try:
            kl = _tx_index_bars(code, lmt)
            src = "fallback"
        except (httpx.HTTPError, ValueError) as e:
            health.mark("hs300", "missing", f"东方财富和腾讯都取不到：{type(e).__name__}")
            raise SectorError(f"沪深300 日K 东方财富和腾讯都取不到：{type(e).__name__}") from e
    out = []
    exp = _expected_date()            # 东方财富的日K含盘中未走完的今天，只存已收盘的日子（今天用实时行情拼）
    for k in kl:
        x = k.split(",")
        if x[0] > exp:
            continue
        out.append((code, x[0], float(x[1]), float(x[3]), float(x[4]), float(x[2]), float(x[5]), float(x[6])))
    if not out:
        raise SectorError(f"{code} 没有日K")
    with db.tx() as c:
        c.executemany("INSERT OR REPLACE INTO board_bar(code, date, open, high, low, close, vol, amount) VALUES(?,?,?,?,?,?,?,?)", out)
    if code == HS300:
        health.mark("hs300", src, "东方财富断连，用腾讯" if src == "fallback" else "")
    elif out[-1][1] >= exp:
        health.mark("board_bar", "ok")
    return len(out)


def estimate_today(code, why=""):
    """板块日K取不到当天的：收盘后用成分股实时行情等权估算一根当天日K（est=1；之后东方财富恢复会被真数据覆盖）。
    只在“最近交易日 = 今天、已收盘、库里只到上一个交易日”时做。返回是否补上。"""
    today = str(market.today())
    if code == HS300 or _expected_date() != today:
        return False
    last = db.q1("SELECT MAX(date) d FROM board_bar WHERE code=?", (code,))["d"]
    if not last or last >= today:
        return False
    try:
        q = _quotes_fallback([code]).get(code)
    except Exception as e:      # noqa: BLE001
        q = None
        why = f"{why}；估算也失败：{type(e).__name__}"
    if not q or not q.get("price"):
        health.mark("board_bar", "missing", f"{code} 当天日K缺失" + (f"（{why}）" if why else ""))
        return False
    db.ex("INSERT OR REPLACE INTO board_bar(code, date, open, high, low, close, vol, amount, est) VALUES(?,?,?,?,?,?,?,?,1)",
          (code, today, q["open"], q["high"], q["low"], q["price"], None, q.get("amount")))
    health.mark("board_bar", "est", f"{code} 当天按成分股估算（{why or '东方财富取不到'}）")
    log.warning("板块日K %s 当天按成分股估算：%+.2f%%", code, q["chg"])
    return True


def bars(code, refresh=True):
    """板块日K（DataFrame）。库里最新一天早于最近交易日时先补。"""
    last = db.q1("SELECT MAX(date) d FROM board_bar WHERE code=?", (code,))["d"]
    if refresh and (not last or last < _expected_date()):
        try:
            with _lock:
                fetch_bars(code)
        except SectorError as e:
            if not last:
                raise
            log.warning("板块日K更新失败 %s：%s", code, e)
            if not estimate_today(code, str(e)[:60]) and code != HS300:
                health.mark("board_bar", "missing", f"{code}：{str(e)[:80]}")
    rows = db.q("SELECT date, open, high, low, close, vol, amount FROM board_bar WHERE code=? AND date<=? ORDER BY date",
                (code, _expected_date()))
    return pd.DataFrame([dict(r) for r in rows])


def _expected_date():
    from . import store
    return str(store.expected_date())


# ---------------- 实时行情 / 成分股 ----------------
def _dc_members(code):
    """东方财富数据中心按板块代码查成分（push2 断连时的备用，GitHub 机房和服务器都能访问）。缓存 1 小时。"""
    def go():
        rows, page = [], 1
        while page <= 20:
            r = _client().get("https://datacenter-web.eastmoney.com/api/data/v1/get",
                              params={"reportName": "RPT_F10_CORETHEME_BOARDTYPE", "columns": "SECUCODE,SECURITY_NAME_ABBR,BOARD_CODE",
                                      "filter": f'(BOARD_CODE="{int(code[2:])}")', "pageSize": 500, "pageNumber": page})
            res = (r.json() or {}).get("result") or {}
            rows += res.get("data") or []
            if page >= (res.get("pages") or 1):
                break
            page += 1
        if not rows:
            raise SectorError("数据中心也取不到成分")
        return [(x["SECUCODE"], x.get("SECURITY_NAME_ABBR") or "") for x in rows if str(x.get("SECUCODE", ""))[:1] in "036"]
    return _cached("dc:" + code, 3600, go)


def _members_fallback(code):
    """成分来自数据中心，行情来自腾讯实时行情（涨跌幅、成交额、换手率）。"""
    from . import quotes as tq
    mem = _dc_members(code)
    qs = tq.get([s for s, _ in mem])
    out = []
    for s, n in mem:
        q = qs.get(s) or {}
        op, pc = q.get("open"), q.get("prev_close")
        out.append({"symbol": s, "name": n, "price": q.get("price"), "chg": None if q.get("chg") is None else round(q["chg"] * 100, 2),
                    "amount": q.get("amount"), "turnover": q.get("turnover"), "mcap": None, "main_net": None,
                    "open_chg": round((op / pc - 1) * 100, 3) if op and pc else None})
    out.sort(key=lambda x: -(x["chg"] if x["chg"] is not None else -999))
    return out


def _quotes_fallback(codes):
    """板块实时行情的备用：用成分股实时行情等权估算涨跌幅、涨跌家数、领涨股（标 est）。"""
    out = {}
    for c in codes:
        try:
            mem = members(c)
        except SectorError:
            continue
        live = [m for m in mem if m.get("chg") is not None]
        if not live:
            continue
        chg = float(np.mean([m["chg"] for m in live]))
        last = db.q1("SELECT close FROM board_bar WHERE code=? AND date<? ORDER BY date DESC LIMIT 1", (c, str(market.today())))
        prev = last["close"] if last else None
        price = prev * (1 + chg / 100) if prev else None
        # 开盘价按成分股开盘涨跌等权估算（等权指数开盘那一刻就是这个值）；最高 / 最低拿不到，只取开盘和现价，
        # 不编上下影线，免得 K 线描述把每天都说成“十字星”
        ops = [m["open_chg"] for m in live if m.get("open_chg") is not None]
        opn = prev * (1 + float(np.mean(ops)) / 100) if prev and ops else price
        lead = max(live, key=lambda m: m["chg"])
        out[c] = {"price": price, "chg": round(chg, 2), "open": opn,
                  "high": max(opn, price) if opn and price else price, "low": min(opn, price) if opn and price else price,
                  "prev_close": prev,
                  "amount": sum(m.get("amount") or 0 for m in live) or None,
                  "up": sum(1 for m in live if m["chg"] > 0), "down": sum(1 for m in live if m["chg"] < 0),
                  "lead_name": lead["name"], "lead_code": lead["symbol"][:6], "lead_chg": lead["chg"], "vol_ratio": None,
                  "main_net": None, "est": True}
    return out


def quotes(codes):
    """{code: {...}}，盘中实时，收盘后是当天收盘。缓存 20 秒。东方财富断连时用成分股估算。"""
    codes = [c for c in codes if c]
    if not codes:
        return {}
    try:
        r = _quotes_em(codes)
        health.mark("board_quote", "ok")
        return r
    except SectorError as e:
        log.warning("板块行情失败，改用成分股估算：%s", e)
        health.mark("board_quote", "est", f"按成分股等权估算（{str(e)[:60]}）")
        return _cached("qf:" + ",".join(sorted(codes)), 60, lambda: _quotes_fallback(codes))


def _quotes_em(codes):

    def go():
        d = _get(EM, "/api/qt/ulist.np/get", {"fltt": 2, "invt": 2, "secids": ",".join(f"90.{c}" for c in codes),
                                               "fields": "f12,f14,f2,f3,f4,f5,f6,f15,f16,f17,f18,f104,f105,f128,f140,f136,f10,f62"})
        out = {}
        for x in d.get("diff") or []:
            out[str(x.get("f12"))] = {
                "price": _num(x.get("f2")), "chg": _num(x.get("f3")), "open": _num(x.get("f17")), "high": _num(x.get("f15")),
                "low": _num(x.get("f16")), "prev_close": _num(x.get("f18")), "amount": _num(x.get("f6")),
                "up": int(x.get("f104") or 0), "down": int(x.get("f105") or 0), "lead_name": x.get("f128") or "",
                "lead_code": str(x.get("f140") or ""), "lead_chg": _num(x.get("f136")), "vol_ratio": _num(x.get("f10")),
                "main_net": _num(x.get("f62"))}
        return out
    return _cached("q:" + ",".join(sorted(codes)), 20, go)


def members(code, limit=300):
    """成分股（按今日涨幅排序）。缓存 60 秒。push2 断连时用数据中心成分 + 腾讯实时行情。"""
    try:
        r = _members_em(code, limit)
        health.mark("board_members", "ok")
        return r
    except SectorError as e:
        log.warning("成分股失败，改用数据中心：%s", e)
        try:
            r = _cached("mf:" + code, 60, lambda: _members_fallback(code))
            health.mark("board_members", "fallback", "东方财富行情断连，用数据中心成分 + 腾讯行情")
            return r
        except SectorError as e2:
            health.mark("board_members", "missing", str(e2)[:80])
            raise


def _members_em(code, limit=300):
    def go():
        rows, pn = [], 1
        while True:                                  # 每页最多 100 只
            d = _get(EM, "/api/qt/clist/get", {"pn": pn, "pz": 100, "po": 1, "np": 1, "fltt": 2, "invt": 2, "fid": "f3",
                                                "fs": f"b:{code}", "fields": "f12,f13,f14,f2,f3,f6,f8,f20,f62"})
            diff, total = d.get("diff") or [], d.get("total") or 0
            rows += diff
            if not diff or pn * 100 >= min(total, limit):
                break
            pn += 1
            time.sleep(0.15)
        out = []
        for x in rows:
            c = str(x.get("f12", ""))
            if len(c) != 6:
                continue
            out.append({"symbol": f"{c}.{'SH' if int(x.get('f13') or 0) == 1 else ('BJ' if c[0] in '48' else 'SZ')}",
                        "name": x.get("f14") or "", "price": _num(x.get("f2")), "chg": _num(x.get("f3")),
                        "amount": _num(x.get("f6")), "turnover": _num(x.get("f8")), "mcap": _num(x.get("f20")),
                        "main_net": _num(x.get("f62"))})
        return out
    return _cached("m:" + code, 60, go)


# ---------------- 分析 ----------------
def _with_live(g, q):
    """盘中把实时行情拼成今天的K线（日期是今天、库里还没有时）。"""
    if not q or q.get("price") is None or g.empty:
        return g
    today = str(market.today())
    if str(g.date.iat[-1]) >= today or not market.is_trading_day(market.today()):
        return g
    frac = market.elapsed_trading_fraction()        # 盘中成交额按已交易时间折算成全天，量比才可比
    amt = (q["amount"] / frac) if q.get("amount") and 0 < frac < 1 else (q["amount"] or np.nan)
    row = {"date": today, "open": q["open"] or q["price"], "high": q["high"] or q["price"], "low": q["low"] or q["price"],
           "close": q["price"], "vol": np.nan, "amount": amt}
    return pd.concat([g, pd.DataFrame([row])], ignore_index=True)


def _ret(c, n):
    return (c[-1] / c[-1 - n] - 1) * 100 if len(c) > n and c[-1 - n] else None


def _r(x, n=1):
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), n)


def analyze(code, q=None, hs=None):
    """一个板块的走势分析 + 热度分 + 分类。"""
    g = _with_live(bars(code), q)
    name, kind = name_of(code)
    if len(g) < 30:
        return {"code": code, "name": name, "kind": kind, "error": "日K不足"}
    c, h, l, a = (g[k].to_numpy(float) for k in ("close", "high", "low", "amount"))
    o = g["open"].to_numpy(float)
    ma = {n: pd.Series(c).rolling(n).mean().to_numpy() for n in (5, 10, 20, 60)}
    chg1, r5, r20, r60 = _ret(c, 1), _ret(c, 5), _ret(c, 20), _ret(c, 60)
    # 相对沪深300
    rs1 = rs5 = rs20 = None
    if hs is not None and len(hs) > 25:
        hc = hs.set_index("date")["close"]
        hcl = hc.reindex(g.date).ffill().to_numpy(float)
        if np.isfinite(hcl[-1]):
            rs1 = chg1 - _ret(hcl, 1) if chg1 is not None else None
            rs5 = r5 - _ret(hcl, 5) if r5 is not None else None
            rs20 = r20 - _ret(hcl, 20) if r20 is not None else None
    a20 = np.nanmean(a[-21:-1]) if len(a) > 21 else np.nan
    vr20 = a[-1] / a20 if np.isfinite(a[-1]) and a20 > 0 else None
    hi60, lo60 = h[-60:].max(), l[-60:].min()
    pos60 = (c[-1] - lo60) / (hi60 - lo60) * 100 if hi60 > lo60 else None
    up_ma = all(np.isfinite(ma[n][-1]) for n in (5, 10, 20))
    bull = up_ma and ma[5][-1] > ma[10][-1] > ma[20][-1]
    bear = up_ma and ma[5][-1] < ma[10][-1] < ma[20][-1]
    above = [n for n in (5, 10, 20, 60) if np.isfinite(ma[n][-1]) and c[-1] >= ma[n][-1]]
    new_hi20 = h[-1] >= h[-20:].max()
    breadth = None
    if q and (q.get("up", 0) + q.get("down", 0)) > 0:
        breadth = q["up"] / (q["up"] + q["down"]) * 100

    # 热度分：近 5 日相对强弱 30、今天相对强弱 15、近 20 日相对强弱 15、成交放大 20、上涨家数占比 10、均线多头 10
    def cl(x, s):
        return 0.0 if x is None else float(np.clip(x / s, -1, 1))
    parts = {"5日强弱": (cl(rs5, 8), 30), "今日强弱": (cl(rs1, 3), 15), "20日强弱": (cl(rs20, 15), 15),
             "成交放大": (cl(None if vr20 is None else vr20 - 1, 1.0), 20),
             "上涨家数": (cl(None if breadth is None else breadth - 50, 40), 10), "均线": (1.0 if bull else -1.0 if bear else 0.0, 10)}
    heat = 50 + 50 * sum(x * w for x, w in parts.values()) / sum(w for _, w in parts.values())
    heat_tier = next(t for th, t in TIERS if heat >= th)
    plus = [k for k, (x, w) in sorted(parts.items(), key=lambda kv: -kv[1][0] * kv[1][1]) if x * w >= 4][:3]
    minus = [k for k, (x, w) in sorted(parts.items(), key=lambda kv: kv[1][0] * kv[1][1]) if x * w <= -4][:2]

    # 阶段
    crossed_dn = [n for n in (5, 10) if len(c) > n + 1 and np.isfinite(ma[n][-2]) and c[-2] >= ma[n][-2] and c[-1] < ma[n][-1]]
    if bull and new_hi20 and (vr20 or 0) >= 1.3:
        stage = "主升加速"
    elif bull and crossed_dn:
        stage = "高位回调"
    elif bull:
        stage = "上升趋势"
    elif bear and 20 not in above:
        stage = "下跌趋势"
    elif 20 in above and len(c) > 22 and c[-2] < ma[20][-2]:
        stage = "站上 20 日线、止跌回升"
    else:
        stage = "震荡整理"

    # 今天的K线
    body, rng = abs(c[-1] - o[-1]), max(h[-1] - l[-1], 1e-9)
    up_sh, dn_sh = h[-1] - max(c[-1], o[-1]), min(c[-1], o[-1]) - l[-1]
    if body <= 0.1 * rng:
        k = "十字星"
    elif up_sh >= 2 * body and up_sh >= 0.4 * rng:
        k = "长上影（冲高回落）"
    elif dn_sh >= 2 * body and dn_sh >= 0.4 * rng:
        k = "长下影（探底回升）"
    else:
        k = ("大" if abs(chg1 or 0) >= 3 else "中" if abs(chg1 or 0) >= 1 else "小") + ("阳线" if c[-1] >= o[-1] else "阴线")
    vol_word = "" if vr20 is None else "放量" if vr20 >= 1.5 else "缩量" if vr20 <= 0.7 else ""
    lines = [
        f"今天{vol_word}{k}（{chg1:+.2f}%）" + (f"，跌破{'、'.join(f'{n} 日线' for n in crossed_dn)}" if crossed_dn else "")
        + ("，创 20 日新高" if new_hi20 else f"，距 60 日高点 {(c[-1] / hi60 - 1) * 100:+.1f}%") + "。",
        f"均线{'多头排列' if bull else '空头排列' if bear else '缠绕'}，站在{'、'.join(f'{n}日' for n in above) or '各条均线下方'}"
        + ("线上方" if above else "") + f"；60 日区间位置 {pos60:.0f}%。" if pos60 is not None else "",
        (f"近 5 日 {r5:+.1f}%、20 日 {r20:+.1f}%" if r5 is not None and r20 is not None else "")
        + (f"，相对沪深300 分别 {rs5:+.1f}% / {rs20:+.1f}%" if rs5 is not None and rs20 is not None else "") + "。",
        (f"成交额是近 20 日均额的 {vr20:.2f} 倍" if vr20 is not None else "")
        + (f"；上涨 {q['up']} 家、下跌 {q['down']} 家" if q and (q.get("up") or q.get("down")) else "")
        + (f"；领涨 {q['lead_name']}（{q['lead_chg']:+.1f}%）" if q and q.get("lead_name") and q.get("lead_chg") is not None else "") + "。",
    ]
    lines = [x for x in lines if x and x != "。"]
    return {"code": code, "name": name, "kind": kind, "date": str(g.date.iat[-1]), "close": _r(c[-1], 2), "chg": _r(chg1, 2),
            "r5": _r(r5), "r20": _r(r20), "r60": _r(r60), "rs1": _r(rs1), "rs5": _r(rs5), "rs20": _r(rs20),
            "vr20": _r(vr20, 2), "pos60": _r(pos60, 0), "breadth": _r(breadth, 0),
            "up": q.get("up") if q else None, "down": q.get("down") if q else None,
            "lead": {"name": q.get("lead_name"), "code": q.get("lead_code"), "chg": q.get("lead_chg")} if q and q.get("lead_name") else None,
            "main_net": _r((q or {}).get("main_net") / 1e8, 2) if q and q.get("main_net") is not None else None,
            "ma": {str(n): _r(ma[n][-1], 2) for n in (5, 10, 20, 60) if np.isfinite(ma[n][-1])},
            "heat": _r(heat, 0), "heat_tier": heat_tier, "plus": plus, "minus": minus, "stage": stage, "lines": lines,
            "est_quote": bool(q and q.get("est"))}


def hs300(live=True):
    """沪深300 日K。盘中（live）把腾讯实时点位拼成今天一行，板块的“今日强弱”“5 日强弱”才是和今天的沪深300比。"""
    try:
        hs = bars(HS300)
    except SectorError:
        return None
    if not live or hs.empty or not market.is_trading_day(market.today()):
        return hs
    today = str(market.today())
    if str(hs.date.iat[-1]) >= today:
        return hs
    from . import quotes as tq
    q = tq.get(["000300.SH"]).get("000300.SH") or {}
    if q.get("halted") or not q.get("price") or not str(q.get("time", "")).startswith(today):
        return hs                                   # 开盘前腾讯给的还是昨天的点位
    row = {"date": today, "open": q.get("open") or q["price"], "high": q.get("high") or q["price"],
           "low": q.get("low") or q["price"], "close": q["price"], "vol": np.nan, "amount": np.nan}
    return pd.concat([hs, pd.DataFrame([row])], ignore_index=True)


def watched(user_id):
    return [r["code"] for r in db.q("SELECT code FROM sector_watch WHERE user_id=? ORDER BY added_at", (user_id,))]


def tiers_of(user_id=None):
    """{code: 分类}。不指定用户时取所有人里最热的那个分类（导出给 Claude 用）。"""
    if user_id is None:
        return {r["code"]: r["t"] for r in db.q("SELECT code, MIN(tier) t FROM sector_watch GROUP BY code")}
    return {r["code"]: r["tier"] for r in db.q("SELECT code, tier FROM sector_watch WHERE user_id=?", (user_id,))}


def all_watched():
    return [r["code"] for r in db.q("SELECT DISTINCT code FROM sector_watch")]


def overview(codes, tiers=None):
    """多个板块的分析。tiers：用户手动定的分类；按分类、再按热度从高到低。"""
    q = {}
    try:
        q = quotes(codes)
    except SectorError as e:
        log.warning("板块行情失败：%s", e)
    hs = hs300()
    out = []
    for code in codes:
        try:
            out.append(analyze(code, q.get(code), hs))
        except SectorError as e:
            n, k = name_of(code)
            out.append({"code": code, "name": n, "kind": k, "error": str(e)})
    for x in out:
        x["tier"] = (tiers or {}).get(x["code"], x.get("heat_tier") or 3)
    out.sort(key=lambda x: (x.get("tier", 9), -(x.get("heat") or 0)))
    return out


def snapshot():
    """收盘任务调用：把所有人跟踪的板块和沪深300 的日K补到最新。返回 (成功数, 总数)。"""
    codes = all_watched()
    ok = 0
    for code in [HS300] + codes:
        try:
            fetch_bars(code, lmt=60)
            ok += code != HS300
        except SectorError as e:
            log.warning("板块日K失败 %s：%s", code, e)
            if code != HS300 and not estimate_today(code, str(e)[:60]):
                health.mark("board_bar", "missing", f"{code}：{str(e)[:80]}")
    return ok, len(codes)


# ---------------- Claude 点评（经 GitHub 同步过来的文件） ----------------
def notes_dir():
    return Path(config.S.review_dir) / "sectors"


def note_dates(limit=60):
    d = notes_dir()
    if not d.is_dir():
        return []
    import re
    return sorted((p.stem for p in d.iterdir() if re.match(r"^\d{4}-\d{2}-\d{2}\.md$", p.name)), reverse=True)[:limit]


def load_note(date=None):
    """Claude 写的板块点评：整篇 HTML + 按板块拆开的段落（小标题里含板块名）。"""
    from . import reviews
    ds = note_dates()
    if not ds:
        return None
    date = date if date in ds else ds[0]
    text = (notes_dir() / f"{date}.md").read_text(encoding="utf-8", errors="replace")
    title, body = reviews.parse(text)
    secs, cur, buf = {}, None, []
    for line in body:
        s = line.strip()
        if s.startswith("▍"):
            if cur:
                secs[cur] = buf
            cur, buf = s[1:].strip(), []
        elif cur is not None:
            buf.append(line)
    if cur:
        secs[cur] = buf
    return {"date": date, "dates": ds, "title": title, "html": reviews.render(body),
            "sections": {k: reviews.render(v) for k, v in secs.items()}}


def export(path=None):
    """导出给 Claude 写点评用的数据（所有人跟踪的板块）：GitHub 工作流取走后放到 reviews 分支 sectors/watch.json。"""
    codes = all_watched()
    items = overview(codes, tiers_of())
    for it in items:
        try:
            it["top"] = [{"name": m["name"], "chg": m["chg"], "amount_yi": _r((m["amount"] or 0) / 1e8, 2)}
                         for m in sorted(members(it["code"]), key=lambda m: -(m["amount"] or 0))[:5]]
        except SectorError:
            it["top"] = []
    data = {"date": str(market.today()), "generated_at": f"{market.now():%Y-%m-%d %H:%M}", "sectors": items}
    path = Path(path or notes_dir() / "watch.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return path, len(items)
