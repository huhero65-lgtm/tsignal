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
import math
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
    # 之前用成分股合成过的一段（点位基准不同）：东方财富恢复后整段换成真数据，不新旧混着
    if code != HS300 and db.q1("SELECT 1 FROM board_bar WHERE code=? AND est=2 LIMIT 1", (code,)):
        db.ex("DELETE FROM board_bar WHERE code=? AND est>0", (code,))     # 合成的点位基准和真数据不一样，一根不留
        if lmt < 320:
            return fetch_bars(code, 320)
    if code == HS300:
        health.mark("hs300", src, "东方财富断连，用腾讯" if src == "fallback" else "")
    elif out[-1][1] >= exp:
        health.mark("board_bar", "ok")
    return len(out)


SYNTH_MAX = 150


def synth_history(code, days=250, why=""):
    """新加的板块库里一根日K都没有、东方财富日K又取不到时：用成分股（数据中心）各自的日K（腾讯前复权）
    等权合成一段板块日K（est=2，起点 1000 点），先让页面能用；东方财富恢复后 fetch_bars 会整段换成真数据。返回根数。"""
    from concurrent.futures import ThreadPoolExecutor
    from . import datasource
    mem = [s for s, _ in _dc_members(code)][:SYNTH_MAX]
    if not mem:
        raise SectorError("取不到成分股，没法合成板块日K")
    start = str(market.trading_days_back(market.today(), days))
    srcs = [datasource.get()]
    if not isinstance(srcs[0], datasource.TencentSource):
        srcs.append(datasource.TencentSource())      # 主数据源取不到就再试腾讯
    errs = []

    lmt = days + 10

    def one(sym):
        try:                                     # 先试新浪 / 腾讯直连日K（和后复权选股用的同一套备用源）
            from . import quant
            code6, ex = sym.split(".")
            rows = quant._fallback_kline(("1." if ex == "SH" else "0.") + code6, 1, lmt)
            out = {str(d)[:10]: (o, h, lo, c, a or 0) for d, o, c, h, lo, _v, a in rows if c and str(d)[:10] >= start}
            if len(out) > 5:
                return out
        except Exception as e:                   # noqa: BLE001
            if len(errs) < 3:
                errs.append(f"{sym}:新浪/腾讯:{type(e).__name__}:{str(e)[:50]}")
        for src in srcs:
            try:
                df, _ = src.daily(sym, start)
                if "is_live" in df:
                    df = df[~df["is_live"].astype(bool)]
                out = {str(r.date)[:10]: (float(r.open), float(r.high), float(r.low), float(r.close), float(r.amount or 0))
                       for r in df.itertuples() if r.close}
                if len(out) > 5:
                    return out
            except Exception as e:        # noqa: BLE001  个别成分取不到就少算一只
                if len(errs) < 3:
                    errs.append(f"{sym}:{type(e).__name__}:{str(e)[:60]}")
        return {}
    with ThreadPoolExecutor(4) as ex:
        series = [x for x in ex.map(one, mem) if len(x) > 5]
    if len(series) < max(3, len(mem) // 5):
        log.warning("合成板块日K失败 %s：%s", code, errs)
        raise SectorError(f"成分股日K只取到 {len(series)} / {len(mem)} 只，没法合成板块日K（{'；'.join(errs)[:160]}）")
    exp = _expected_date()
    dates = sorted({d for x in series for d in x if d <= exp})
    out, lvl = [], 1000.0
    for i, d in enumerate(dates[1:], 1):
        p = dates[i - 1]
        rs = []
        for x in series:
            if d in x and p in x and x[p][3]:
                pc = x[p][3]
                o, h, l, c, a = x[d]
                rs.append((o / pc - 1, h / pc - 1, l / pc - 1, c / pc - 1, a or 0))
        rs = [r for r in rs if abs(r[3]) < 0.35]          # 去掉复牌 / 新股首日这类异常
        if len(rs) < 3:
            continue
        n = len(rs)
        ro, rh, rl, rc = (sum(r[k] for r in rs) / n for k in range(4))
        prev = lvl
        lvl = prev * (1 + rc)
        out.append((code, d, prev * (1 + ro), prev * (1 + max(rh, ro, rc)), prev * (1 + min(rl, ro, rc)), lvl, None, sum(r[4] for r in rs)))
    if len(out) < 20:
        raise SectorError("成分股日K太少，没法合成板块日K")
    with db.tx() as c:
        c.executemany("INSERT OR REPLACE INTO board_bar(code, date, open, high, low, close, vol, amount, est) VALUES(?,?,?,?,?,?,?,?,2)", out)
    health.mark("board_bar", "est", f"{code} 东方财富日K取不到，用 {len(series)} 只成分股等权合成了 {len(out)} 天（{why or '东方财富不可用'}）")
    log.warning("板块日K %s 用 %d 只成分股合成 %d 天", code, len(series), len(out))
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
                if code == HS300:
                    raise
                try:
                    synth_history(code, why=str(e)[:60])
                except SectorError as e2:
                    raise SectorError(f"{e}；用成分股合成也失败：{e2}") from e
            else:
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



# ---------------- 情绪周期（2026-12-11 起） ----------------
# 按炒股养家的六个阶段，用板块成分股里的涨停、跌停、最高连板、炸板率、昨日涨停股今日表现给每天打一个情绪温度（0–100），
# 再看温度比前一天升还是降，定阶段。阈值是经验值，不是养家原话；成分股用当前名单（历史上的调入调出不追溯）。
STAGES = ("冰点", "启动", "发酵", "高潮", "分歧", "退潮")
ADVICE = {"冰点": "涨停寥寥、亏钱效应还在；不急着重仓，用一两成仓位试错，盯有没有新的首板冒头。",
          "启动": "冰点后第一次修复：有人开始赚钱；盯最先涨停、最硬的那只，小仓位试错，确认后加仓。",
          "发酵": "梯队完整、龙头连板、赚钱效应扩散；主攻龙头和中军，分歧回落时加仓，不碰后排。",
          "高潮": "涨停爆表、人人看多，场外的钱基本进完；只卖不买，把仓位降下来。",
          "分歧": "高位开始炸板、昨日涨停股表现转弱；砍掉弱的，只留最强的一只，新开仓只做分歧转一致。",
          "退潮": "跌停增多、高度被打下来、追进去的人亏钱；空仓或极轻仓，别抄底，等下一个冰点。"}
MOOD_DAYS = 10
MOOD_WARM = 6       # 多往前算几天，让“按顺序走”的阶段从一个稳定的起点开始


# 阶段按顺序走：冰点 → 启动 → 发酵 → 高潮 → 分歧 → 退潮 → 冰点。每天只能留在原阶段或走到相邻阶段。
# 高潮、冰点是两头的极端，不是每一波都到得了：发酵后直接转弱记“分歧”，退潮后直接回暖记“启动”。
# 往回走只有两种：启动失败回到冰点；分歧后资金回流、分歧转一致，回到发酵 / 高潮。
# 键是（前一天的阶段, 当天数据单看像哪个阶段）→ 当天记的阶段和说明。
_FLOW = {
    "冰点": {"启动": "启动", "发酵": "启动", "高潮": "启动", "分歧": "冰点", "退潮": "冰点"},
    "启动": {"发酵": "发酵", "高潮": "发酵", "分歧": "启动", "冰点": "冰点", "退潮": "冰点"},
    "发酵": {"启动": "发酵", "冰点": "分歧", "退潮": "分歧"},
    "高潮": {"启动": "分歧", "发酵": "分歧", "冰点": "分歧", "退潮": "分歧"},
    "分歧": {"启动": "退潮", "冰点": "退潮"},
    "退潮": {"发酵": "启动", "高潮": "启动", "分歧": "退潮"},
}
_NOTE = {("启动", "冰点"): "启动失败，回到冰点", ("分歧", "发酵"): "分歧后回流", ("分歧", "高潮"): "分歧转一致",
         ("发酵", "分歧"): "没到高潮就转弱", ("退潮", "启动"): "退潮后直接回暖"}


def _next(prev, raw):
    """前一天的阶段 + 当天数据单看像的阶段 → 当天记的阶段（按顺序走，不跳）。"""
    if prev is None:
        return raw
    return _FLOW[prev].get(raw, raw)


def _lim(code, name=""):
    """涨跌停幅度（%）：ST 5%，创业板 / 科创板 20%，北交所 30%，其余 10%。"""
    if "ST" in (name or "").upper():
        return 5.0
    if code.startswith(("30", "68")):
        return 20.0
    if code.startswith(("4", "8", "92")):
        return 30.0
    return 10.0


def member_list(code):
    """当前成分股 [(6 位代码, 名称)]：一天取一次，存进 cache 表（服务重启也不用重取）。"""
    key, today = f"members:{code}", str(market.today())
    hit = db.get_cache(key)
    if hit and hit.get("date") == today and hit.get("m"):
        return [tuple(x) for x in hit["m"]]
    try:
        m = [(x["symbol"][:6], x["name"]) for x in members(code)]
    except SectorError:
        if hit and hit.get("m"):
            return [tuple(x) for x in hit["m"]]
        raise
    if m:
        db.put_cache(key, {"date": today, "m": m})
    return m


def _zt(x):
    """涨停池一行 → (代码, 名称, 连板数, 首次封板时间, 成交额亿)；兼容 v1（只有前三项）。"""
    return (x[0], x[1], int(x[2] or 1), int(x[3] or 0) if len(x) > 3 else 0, x[4] if len(x) > 4 else None)


def _day(codes, names, p):
    """一天的板块情绪数字（p 是那天的涨停 / 跌停 / 炸板 / 昨日涨停明细）。"_x" 是给认定龙头用的明细，不输出。"""
    zt = [_zt(x) for x in p.get("zt") or [] if x[0] in codes]
    dt_ = [c for c in p.get("dt") or [] if c in codes]
    zb = [c for c in p.get("zb") or [] if c in codes] if p.get("zb") is not None else None
    yz = {c: v for c, v in p.get("yz") or [] if c in codes}
    lb = max((x[2] for x in zt), default=0)
    return {"zt": len(zt), "dt": len(dt_), "lb": lb, "lb_names": [names.get(x[0]) or x[1] for x in zt if x[2] == lb][:3] if lb else [],
            "zb": None if zb is None else len(zb),
            "zbr": None if zb is None or not (len(zt) + len(zb)) else round(len(zb) * 100 / (len(zt) + len(zb)), 1),
            "prem": round(float(np.mean(list(yz.values()))), 2) if yz else None, "n_yz": len(yz),
            "mkt_lb": max((int(z[2] or 1) for z in p.get("zt") or []), default=0),
            "_x": {"zt": {x[0]: (names.get(x[0]) or x[1], x[2], x[3], x[4]) for x in zt}, "dt": set(dt_),
                   "zbx": {c: v for c, v in p.get("zbx") or [] if c in codes}, "yz": yz, "chg": {}}}


def _day_live(mem, prev_p):
    """盘中取不到涨停池时：按成分股实时涨跌数涨停、跌停；连板按昨天的连板数 +1 推；炸板率取不到。"""
    live = {x["symbol"][:6]: x for x in mem if x.get("chg") is not None}
    prev_zt = {x[0]: x[2] for x in ((prev_p or {}).get("zt") or [])}
    zt, dt_ = [], set()
    for c, x in live.items():
        lim = _lim(c, x.get("name"))
        if x["chg"] >= lim - 0.15:
            zt.append((c, x.get("name") or "", prev_zt.get(c, 0) + 1, 0, round((x.get("amount") or 0) / 1e8, 2)))
        elif x["chg"] <= -lim + 0.15:
            dt_.add(c)
    yz = {c: live[c]["chg"] for c in prev_zt if c in live}
    lb = max((x[2] for x in zt), default=0)
    return {"zt": len(zt), "dt": len(dt_), "lb": lb, "lb_names": [x[1] for x in zt if x[2] == lb][:3] if lb else [],
            "zb": None, "zbr": None, "prem": round(float(np.mean(list(yz.values()))), 2) if yz else None, "n_yz": len(yz), "est": True,
            "mkt_lb": max((int(z[2] or 1) for z in (prev_p or {}).get("zt") or []), default=0) or None,   # 盘中不知道全市场最高板，按昨天的
            "_x": {"zt": {x[0]: (x[1], x[2], x[3], x[4]) for x in zt}, "dt": dt_, "zbx": {}, "yz": yz,
                   "chg": {c: x["chg"] for c, x in live.items()}}}


# ---------------- 龙头和中军（2026-12-11 起） ----------------
# 龙头：这一波里连板最高的那只（同样高度先看谁先封板，再看成交额），认定后每天跟着它走，直到别的成分股连板超过它、
# 或它断板后板块里出现新的 2 板以上，或断板超过 3 天。龙头前一天还在连板、当天就跌停或大跌，按转弱算；
# 已经断板的老龙头再跌停是“补跌”，老一波快走完，不压阶段，只写说明。中军：今天成交额前 5 的成分股里近 20 日涨得最多的那只。
LEAD_DROP = -5.0        # 龙头当天跌这么多算“大跌”


def _sbars(code):
    """个股最近约 30 个交易日收盘价 {日期: 收盘}。过去的日子存 cache 表；盘中 2 分钟内复用。"""
    sym = market.to_symbol(code)
    if not sym:
        return {}
    key, today = f"sbar:{code}", str(market.today())
    hit = db.get_cache(key)
    if hit and hit.get("day") == today and hit.get("final"):
        return hit["c"]

    def go():
        from . import datasource
        df, _ = datasource.get().daily(sym, str(market.trading_days_back(market.today(), 30)))
        return {str(r.date)[:10]: float(r.close) for r in df.itertuples() if r.close}
    c = _cached("sb:" + code, 120, go)
    db.put_cache(key, {"day": today, "final": _final_today() or not market.is_trading_day(market.today()), "c": c})
    return c


def _stock_chg(code, d):
    """个股某天涨跌（%），取不到返回 None。"""
    try:
        hit = db.get_cache(f"sbar:{code}")
        c = hit["c"] if hit and d in hit.get("c", {}) and d < str(market.today()) else _sbars(code)
    except Exception as e:      # noqa: BLE001  个股日K取不到不影响板块情绪
        log.warning("个股日K取不到 %s：%s", code, e)
        return None
    ds = sorted(c)
    if d not in c or ds.index(d) == 0:
        return None
    p = c[ds[ds.index(d) - 1]]
    return round((c[d] / p - 1) * 100, 2) if p else None


def _manual_start(manual, days):
    """手动指定的龙头从哪一天（days 的下标）开始算：指定那天之前它最近一轮连板的第一天；之前没涨停过就从指定那天起。"""
    c, at = manual
    at = at or days[-1][0]
    idx = [i for i, (d, m) in enumerate(days) if d <= at] or [len(days) - 1]
    for i in reversed(range(idx[-1] + 1)):
        z = days[i][1]["_x"]["zt"].get(c)
        if z:
            return max(0, i - (z[1] - 1))
    nxt = [i for i, (d, m) in enumerate(days) if d >= at]
    return nxt[0] if nxt else len(days) - 1


def _pick(zts, exclude=()):
    """当天成分股里连板最高的一只（排除 exclude）：同样高度先看谁先封板，再看成交额。"""
    zts = {c: v for c, v in zts.items() if c not in exclude}
    if not zts:
        return None
    c, (n, lb, fbt, amt) = min(zts.items(), key=lambda kv: (-kv[1][1], kv[1][2] or 999999, -(kv[1][3] or 0)))
    return {"code": c, "name": n, "lb": lb}


def _lead_step(L, x, d, exclude=()):
    """龙头往前走一天。返回 (新的 L, 当天原龙头的状态 old, 当天显示的龙头 ld)。
    exclude：龙二、龙三认定时排除排在前面的龙头（和你手动指定的），被排除的那只已经升到前面去了，这一位重新认定。"""
    zts, old = x["zt"], None
    if L and not L.get("manual") and L["code"] in exclude:
        L = None
    if L:
        c = L["code"]
        held_prev = L["held"]
        if c in zts:
            lb = zts[c][1]
            st, chg = ("反包" if L["off"] > 0 and lb == 1 else "连板"), None     # 断板后又涨停 = 反包
            L["top"], L["off"] = max(L["top"], lb), 0
        else:
            lb = None
            if c in x["dt"]:
                st, chg = "跌停", -_lim(c, L["name"])
            else:
                chg = x["zbx"].get(c, x["chg"].get(c, x["yz"].get(c)))
                if chg is None:
                    chg = _stock_chg(c, d)
                st = "炸板" if c in x["zbx"] else ("未涨停" if not L["top"] else ("断板" if L["off"] == 0 else ("大跌" if chg is not None and chg <= LEAD_DROP else "调整")))
            L["off"] += 1
        L["held"] = st in ("连板", "反包")
        old = {"code": c, "name": L["name"], "status": st, "chg": chg, "lb": lb, "top": L["top"], "since": L["since"],
               "fell": held_prev and (st == "跌停" or (chg is not None and chg <= LEAD_DROP)),    # 还在连板的龙头当天就倒了
               "bu": not held_prev and L["top"] > 0 and (st == "跌停" or (chg is not None and chg <= LEAD_DROP)),     # 已经断板的老龙头补跌
               "held": st in ("连板", "反包"), "held_prev": held_prev, "manual": bool(L.get("manual"))}
        if L.get("manual"):             # 你指定的龙头：一直跟着它，不自动换
            return L, old, old
    cand = _pick(zts, exclude)
    if cand and cand["lb"] >= 2 and (L is None or (cand["code"] != L["code"] and (not old["held"] or cand["lb"] > old["lb"]))):
        L = {"code": cand["code"], "name": cand["name"], "since": d, "top": cand["lb"], "off": 0, "held": True}
        ld = {"code": L["code"], "name": L["name"], "status": "连板", "chg": None, "lb": cand["lb"], "top": cand["lb"], "since": d,
              "new": True, "prev": {k: old[k] for k in ("name", "status", "chg", "top")} if old else None}
        return L, old, ld
    if L and L["off"] > 3:
        return None, old, old
    return L, old, old


def _decide(prev_st, raw, old):
    """前一天的阶段 + 当天数字单看像的阶段 + 龙头当天的状态 → (当天记的阶段, 说明)。"""
    st = _next(prev_st, "退潮" if old and old["fell"] else raw)
    lead_note = ""
    if old and old["fell"]:
        lead_note = f"龙头{old['name']}" + ("跌停" if old["status"] == "跌停" else f"大跌 {old['chg']}%")
    elif old and old["held"] and prev_st == "分歧":
        if old["held_prev"]:
            st, lead_note = ("高潮" if raw == "高潮" else "发酵"), f"分歧转一致：龙头{old['name']}扛住分歧继续连板"
        elif st == "退潮":
            st, lead_note = "分歧", f"龙头{old['name']}还在连板，先不算退潮"
    elif old and old.get("bu"):
        lead_note = f"原龙头{old['name']}补跌（" + ("跌停" if old["status"] == "跌停" else f"{old['chg']}%") + "），老一波快走完了"
        return st, "；".join(x for x in (lead_note, _NOTE.get((prev_st, st)), f"单看当天数字像{raw}，按顺序记{st}" if st != raw else "") if x)
    note = "；".join(x for x in (lead_note, "" if lead_note else _NOTE.get((prev_st, st)),
                                 f"单看当天数字像{raw}，按顺序记{st}" if st != raw and not lead_note else "") if x)
    return st, note


def zhongjun(code):
    """中军：今天成交额前 5 的成分股里，近 20 日涨得最多的那只。"""
    def go():
        top = sorted([x for x in members(code) if x.get("amount")], key=lambda x: -x["amount"])[:5]
        best = None
        for x in top:
            try:
                c = _sbars(x["symbol"][:6])
            except Exception as e:      # noqa: BLE001
                log.warning("中军日K取不到 %s：%s", x["symbol"], e)
                continue
            cl = [c[k] for k in sorted(c)]
            r20 = round((cl[-1] / cl[-21] - 1) * 100, 1) if len(cl) > 20 and cl[-21] else None
            if r20 is not None and (best is None or r20 > best["r20"]):
                best = {"code": x["symbol"][:6], "name": x["name"], "chg": x.get("chg"), "amount": round(x["amount"] / 1e8, 1), "r20": r20}
        return best
    return _cached("zj:" + code, 300, go)


TEMP_PARTS = ("龙头", "涨停", "梯队", "接力", "炸板", "成交", "涨跌", "跌停", "龙头倒下")
SLOTS = ("龙一", "龙二", "龙三")
SLOT_W = (17, 5, 3)            # 龙头 25 分怎么分给龙一、龙二、龙三
SLOT_FALL = (10, 3, 2)         # 连板中途倒下各扣几分
SLOT_DIR = (15, 6, 4)          # 方向里各占的权重
LEAD_PTS = {"反包": 10.0, "炸板": 5.0, "断板": None, "调整": 3.0, "大跌": 0.0, "跌停": 0.0, "未涨停": 3.0}


def _lead_pts(old, ld, mkt_lb):
    """龙头分 0–25：今天连板按高度给分（2 板 8.6、3 板 13.7、4 板 17.2、5 板 20，再往上每板 +1.5，是全市场最高板 +3，封顶 25）；
    反包涨停 10、断板收红 8、断板收绿 5、炸板 5、调整 3、大跌 / 跌停 0；还没有 2 板以上的龙头 0。"""
    x = ld if ld and ld.get("status") == "连板" else old
    if not x:
        return 0.0
    st = x.get("status")
    if st == "连板":
        b = x.get("lb") or 1
        pts = 20 * float(np.clip(math.log2(b) / math.log2(5), 0, 1)) + max(0, b - 5) * 1.5
        if mkt_lb and b >= mkt_lb:
            pts += 3
        return min(25.0, pts)
    if st == "断板":
        return 8.0 if (x.get("chg") or 0) >= 0 else 5.0 if (x.get("chg") or 0) > LEAD_DROP else 0.0
    return LEAD_PTS.get(st, 3.0) or 0.0


def _lead_dir(old, ld):
    """龙头和前一天比：继续连板 +1；连板中途断板 / 炸板 / 大跌 -1；换上新龙头 +1；断板后的调整日 0；没有龙头 None。"""
    if old and old.get("fell"):
        return -1
    if old and old.get("held"):
        return 1
    if ld and ld.get("new"):
        return 1
    if old:
        return -1 if old.get("held_prev") else 0
    return None


def _temp(m, n):
    """板块情绪温度 0–100（2026-12-12 第三版，和大盘同一套结构，加上板块独有的龙头）。加分满分 100：
    龙头 25（龙一 17、龙二 5、龙三 3，各自按 _lead_pts 的状态打分）；涨停 15（涨停家数 ÷ √成分股数，0.8 拿满，20cm / 30cm 算 1.5 家）；
    梯队 10（龙一龙二龙三以外 2 板以上的只数 5，4 只满 + 有几层高度 5，3 层满）；
    接力 20（昨日涨停股今天平均涨跌 8，-3% 0 分、+5% 满 + 晋级率 7，40% 满 + 大面少 5；只数少时往中性收）；
    炸板 5（10% 以下满，60% 以上 0）；成交 10（板块成交额比近 20 日均额，0.8 倍 0 分、1.5 倍满）；涨跌 15（板块指数 -3% 0 分、+3% 满）。
    扣分：跌停（占成分股 4% 扣满 20）；龙头倒下（前一天还在连板、今天大跌或跌停：龙一扣 10、龙二 3、龙三 2）。分项存进 m["parts"]。"""
    n = max(n, 1)
    x = m.get("_x") or {}
    zts = list((x.get("zt") or {}).items())                 # [(代码, (名称, 连板, 首封时间, 成交额))]
    yz = x.get("yz") or {}
    leads = m.get("_leads") or [m.get("_lead") or (None, None)]            # [(old, ld)] 龙一、龙二、龙三
    old, ld = leads[0]
    lead_codes = {(b or a or {}).get("code") for a, b in leads} - {None}
    chg = m.get("chg")
    c01 = lambda v: float(np.clip(v, 0, 1))
    p = {}
    p["龙头"] = sum(wt * _lead_pts(a, b, m.get("mkt_lb")) / 25 for wt, (a, b) in zip(SLOT_W, leads))
    w = sum(1.5 if _lim(c, v[0]) > 10 else 1.0 for c, v in zts)
    p["涨停"] = 15 * c01(w / math.sqrt(n) / 0.8)
    lbs = [v[1] for c, v in zts if v[1] >= 2 and c not in lead_codes]
    p["梯队"] = 5 * c01(len(lbs) / 4) + 5 * c01(len(set(lbs)) / 3)
    k, today = len(yz), {c for c, v in zts}
    if k:
        r = sum(1 for c in yz if c in today) / (k + 2)
        pm = float(np.mean(list(yz.values()))) * k / (k + 2)
        big = sum(1 for v in yz.values() if v <= -5)
        p["接力"] = 8 * c01((pm + 3) / 8) + 7 * c01(r / 0.4) + (5 * (1 - c01(big / k / 0.4)) if k >= 2 else 2.5)
    else:
        p["接力"] = 0.0
    p["炸板"] = (5 * c01((60 - m["zbr"]) / 50) if m.get("zbr") is not None else 2.5) if zts else 0.0
    p["成交"] = 10 * c01((m["vr"] - 0.8) / 0.7) if m.get("vr") is not None else 5.0
    p["涨跌"] = 15 * c01((chg + 3) / 6) if chg is not None else 7.5
    p["跌停"] = -20 * c01(m.get("dt", 0) / n / 0.04)
    p["龙头倒下"] = -float(sum(f for f, (a, b) in zip(SLOT_FALL, leads) if a and a.get("fell")))
    m["parts"] = {kk: round(v, 1) for kk, v in p.items()}
    zb = m.get("zb")
    m["_d"] = {"w": w, "c2": len(lbs), "dt": m.get("dt", 0), "chg": chg, "amt_d": m.get("amt_d"),
               **{f"lead{i}": _lead_dir(a, b) for i, (a, b) in enumerate(leads)},
               "prem": float(np.mean(list(yz.values()))) if k >= 2 else None,
               "promo": sum(1 for c in yz if c in today) * 100 / k if k >= 2 else None,
               "zbr": m.get("zbr") if zb is not None and len(zts) + zb >= 3 else None}
    return int(round(float(np.clip(sum(p.values()), 0, 100))))


# 板块的方向：各项和前一天比（养家看情绪重在变化），变好 +1、变差 -1、持平 0、没数据 None；按权重加权成 -100～100。
# 和大盘同一套，多一项龙头（权重最大）；板块涨停家数少，门槛按“家数差 + 比例”两头卡；板块指数当天涨跌本身就是和前一天比。
SDIR = (
    ("龙一", SLOT_DIR[0], lambda a, b: a.get("lead0")),
    ("龙二", SLOT_DIR[1], lambda a, b: a.get("lead1")),
    ("龙三", SLOT_DIR[2], lambda a, b: a.get("lead2")),
    ("涨停", 15, lambda a, b: 1 if a["w"] - b["w"] >= 2 and a["w"] >= b["w"] * 1.2 else -1 if b["w"] - a["w"] >= 2 and a["w"] <= b["w"] * 0.8 else 0),
    ("梯队", 10, lambda a, b: _sgn(a["c2"] - b["c2"], 1)),
    ("接力", 10, lambda a, b: None if a["prem"] is None or b["prem"] is None else _sgn(a["prem"] - b["prem"], 1.5)),
    ("晋级率", 10, lambda a, b: None if a["promo"] is None or b["promo"] is None else _sgn(a["promo"] - b["promo"], 10)),
    ("炸板", 5, lambda a, b: None if a["zbr"] is None or b["zbr"] is None else -_sgn(a["zbr"] - b["zbr"], 10)),
    ("成交", 10, lambda a, b: None if a["amt_d"] is None else _sgn(a["amt_d"] - 1, 0.1)),
    ("涨跌", 10, lambda a, b: None if a["chg"] is None else _sgn(a["chg"], 1.5)),
    ("跌停", 5, lambda a, b: -_sgn(a["dt"] - b["dt"], 2) if max(a["dt"], b["dt"]) >= 3 else 0),
)


def _sgn(x, th):
    return 1 if x >= th else -1 if x <= -th else 0


def _sdir(m, prev_m):
    """(方向分 -100～100 或 None, {指标: +1/0/-1})"""
    a, b = m.get("_d"), (prev_m or {}).get("_d")
    if not a or not b:
        return None, {}
    ch, num, den = {}, 0, 0
    for k, w, f in SDIR:
        v = f(a, b)
        if v is None:
            continue
        ch[k] = v
        num += w * v
        den += w
    return (round(num * 100 / den) if den else None), ch


def _stage(sc, prev, m, n, dirv=None):
    """温度 + 比前一天升还是降 → 六个阶段之一。升降先看各项和前一天比的方向（dirv，高于 15 升温、低于 -15 降温），
    方向持平或没有时看温度比前一天高还是低。"""
    chg = m.get("chg")
    if dirv is not None and abs(dirv) > 15:
        up = dirv > 15
    else:
        up = prev is None or sc >= prev - 3
    up = up and not (chg is not None and chg <= -2)                                  # 板块当天跌 2% 以上不算升温
    if chg is not None and chg >= 3 and prev is not None:
        up = True
    if m["dt"] >= 3 and m["dt"] > m["zt"] and m["dt"] / max(n, 1) >= 0.03:
        return "退潮"
    if sc < 15:
        return "冰点"
    if sc < 40:
        return "启动" if up else "退潮"
    if sc < 70:
        return "发酵" if up else "分歧"
    if m["lb"] < 3:
        return "发酵" if up else "分歧"
    return "高潮" if up else "分歧"


def _mood_dates(code):
    """最近 MOOD_DAYS 个交易日（多取一天做比较）；盘中再加上今天。"""
    exp = _expected_date()
    rows = db.q("SELECT date FROM board_bar WHERE code IN (?, ?) AND date<=? GROUP BY date ORDER BY date DESC LIMIT ?",
                (code, HS300, exp, MOOD_DAYS + MOOD_WARM))
    ds = sorted(r["date"] for r in rows)
    today = str(market.today())
    n = market.now()
    if market.is_trading_day(market.today()) and (not ds or ds[-1] < today) and n.hour * 60 + n.minute >= 9 * 60 + 30:
        ds.append(today)
    return ds[-(MOOD_DAYS + MOOD_WARM):]


def mood(code, manual=None):
    if manual and isinstance(manual[0], str):
        manual = ([c for c in manual[0].split(",") if c][:3], manual[1])
    """板块情绪周期：今天（盘中是实时）和最近 10 个交易日的阶段、温度和数字。
    manual = ([龙一, 龙二, 龙三 的代码], 指定日期)：用户手动指定的龙头（最多 3 只），每只从它这一轮连板的第一天起
    （没涨停过就从指定那天起）占住那一位，不再自动换；没指定的位置系统自动认定（排除指定的那几只）。"""
    from . import pools
    mem_list = member_list(code)
    codes, names = {c for c, _ in mem_list}, dict(mem_list)
    n = len(codes)
    if not n:
        raise SectorError("没有成分股")
    today = str(market.today())
    rows = db.q("SELECT date, close, amount FROM board_bar WHERE code=? ORDER BY date DESC LIMIT ?", (code, MOOD_DAYS + MOOD_WARM + 22))[::-1]
    chg = {r["date"]: round((r["close"] / p["close"] - 1) * 100, 2) for p, r in zip(rows, rows[1:]) if p["close"]}
    amt = {r["date"]: r["amount"] for r in rows if r["amount"]}
    if today not in chg:
        try:
            q = quotes([code]).get(code) or {}
            if q.get("chg") is not None:
                chg[today] = q["chg"]
            frac = market.elapsed_trading_fraction()
            if q.get("amount") and today not in amt:
                amt[today] = q["amount"] / frac if 0 < frac < 1 else q["amount"]     # 盘中按已交易时间折算成全天
        except SectorError:
            pass
    ads = sorted(amt)

    def amt_ratio(d):
        """(成交额 ÷ 前 20 个交易日平均, 成交额 ÷ 昨天)；数据不够返回 None。"""
        if d not in amt or ads.index(d) < 5:
            return None, None
        i = ads.index(d)
        prev = [amt[x] for x in ads[max(0, i - 20):i]]
        return round(amt[d] / float(np.mean(prev)), 2), round(amt[d] / amt[ads[i - 1]], 2)
    days, prev_p = [], None
    for d in _mood_dates(code):
        p = pools.get(d)
        if p is None and d == today:
            try:
                m = _day_live(members(code), prev_p)
            except SectorError:
                continue
        elif p is None:
            continue
        else:
            m = _day(codes, names, p)
        m["chg"] = chg.get(d)
        m["vr"], m["amt_d"] = amt_ratio(d)
        days.append((d, m))
        prev_p = p
    mcodes = list(manual[0]) if manual else []
    starts = [_manual_start((c, manual[1]), days) if c in codes else None for c in mcodes]
    out, prev_sc, prev_st, prev_m = [], None, None, None
    Ls = [None, None, None]
    for i, (d, m) in enumerate(days):
        leads, taken = [], set()
        for k in range(3):
            mine = k < len(mcodes) and starts[k] is not None and i >= starts[k]     # 这一位是你指定的、而且已经开始算
            if mine and i == starts[k] and (Ls[k] is None or Ls[k]["code"] != mcodes[k]):
                Ls[k] = {"code": mcodes[k], "name": names.get(mcodes[k]) or mcodes[k], "since": d, "top": 0, "off": 0, "held": False, "manual": True}
            Ls[k], o, l = _lead_step(Ls[k], m["_x"], d, () if mine else taken | set(mcodes))
            leads.append((o, l))
            if Ls[k]:
                taken.add(Ls[k]["code"])
        auto = [k for k in range(3) if not (k < len(mcodes) and starts[k] is not None and i >= starts[k])]
        filled = [k for k in auto if Ls[k] or leads[k] != (None, None)]
        for dst, src in zip(auto, filled):          # 自动认定的位置有空位时，后面的往前补（龙二升龙一后，龙三补成龙二）
            if dst != src:
                Ls[dst], leads[dst] = Ls[src], leads[src]
        for k in auto[len(filled):]:
            Ls[k], leads[k] = None, (None, None)
        old, ld = leads[0]
        m["_lead"], m["_leads"] = leads[0], leads
        sc = _temp(m, n)
        dirv, ch = _sdir(m, prev_m)
        m["dir"], m["ch"] = dirv, ch
        raw = _stage(sc, prev_sc, m, n, dirv)
        st, note = _decide(prev_st, raw, old)
        clean = lambda z, k: ({kk: v for kk, v in z.items() if kk not in ("fell", "bu", "held", "held_prev")} | {"slot": SLOTS[k]}) if z else None
        lds = [clean(l, k) for k, (o, l) in enumerate(leads)]
        m.pop("_x"), m.pop("_lead"), m.pop("_leads")
        out.append({"date": d, "stage": st, "raw": raw, "note": note, "temp": sc, "lead": lds[0], "leads": lds, **m})
        prev_sc, prev_st, prev_m = sc, st, m
    for x in out:
        x.pop("_d", None)
    if not out:
        raise SectorError("涨停池数据取不到")
    hist = out[-MOOD_DAYS:]
    cur = hist[-1]
    return {"stage": cur["stage"], "temp": cur["temp"], "date": cur["date"], "live": cur["date"] == today and not _final_today(),
            "est": bool(cur.get("est")), "n": n, "today": cur, "prev": hist[-2] if len(hist) > 1 else None,
            "advice": ADVICE[cur["stage"]], "note": cur.get("note") or "",
            "manual": {"codes": mcodes, "names": [names.get(c) or c for c in mcodes], "at": manual[1], "ok": [x is not None for x in starts]} if mcodes else None, "hist": [{k: x.get(k) for k in ("date", "stage", "raw", "note", "temp", "parts", "dir", "ch", "lead", "leads", "chg", "vr", "zt", "dt", "lb", "mkt_lb", "zbr", "prem")} for x in hist],
            "lead": cur.get("lead"), "leads": cur.get("leads")}


def _final_today():
    n = market.now()
    return n.hour * 60 + n.minute >= 15 * 60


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


def leaders_of(user_id=None):
    """{板块代码: ([龙一, 龙二, 龙三 的代码], 指定日期)}：用户手动指定的龙头（库里存成逗号分隔）。不指定用户时取最近指定的（导出给 Claude 用）。"""
    rows = db.q("SELECT code, leader, leader_at FROM sector_watch WHERE leader IS NOT NULL" + (" AND user_id=?" if user_id else "")
                + " ORDER BY leader_at", (user_id,) if user_id else ())
    return {r["code"]: ([c for c in r["leader"].split(",") if c][:3], r["leader_at"]) for r in rows}


def find_member(code, q):
    """在板块成分股里按 6 位代码、完整名称或名称里的几个字找一只：(代码, 名称)；找不到或对上多只返回 None。"""
    q = (q or "").strip().upper()
    if not q:
        return None
    mem = member_list(code)
    if q[-6:].isdigit():
        hit = [x for x in mem if x[0] == q[-6:]]
    else:
        hit = [x for x in mem if x[1].upper() == q] or [x for x in mem if q in x[1].upper()]
    return hit[0] if len(hit) == 1 else None


def all_watched():
    return [r["code"] for r in db.q("SELECT DISTINCT code FROM sector_watch")]


def overview(codes, tiers=None, leaders=None):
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
        if x.get("error"):
            continue
        try:
            md = mood(x["code"], (leaders or {}).get(x["code"]))
            x["mood"] = {k: md[k] for k in ("stage", "temp", "date", "live", "est")} | {"dir": md["today"].get("dir"),
                "zt": md["today"]["zt"], "lb": md["today"]["lb"], "lead": md["lead"], "leads": md["leads"],
                "trail": [[h["date"], h["stage"], h["note"]] for h in md["hist"]]}
        except SectorError as e:
            x["mood"] = {"error": str(e)[:60]}
        except Exception as e:      # noqa: BLE001  情绪周期出错不影响板块列表
            log.exception("板块情绪周期失败 %s", x["code"])
            x["mood"] = {"error": type(e).__name__}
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
            if code == HS300:
                continue
            have = db.q1("SELECT est FROM board_bar WHERE code=? AND date=?", (code, _expected_date()))
            if have:                # 今天这根之前已经取到了（打开页面时补的），这次没刷新到不算缺
                ok += 0 if have["est"] else 1
                continue
            if not estimate_today(code, str(e)[:60]):
                health.mark("board_bar", "missing", f"{code}：{str(e)[:80]}")
    for code in codes:              # 顺手把情绪周期要用的成分股名单和涨停池缓存好，打开页面时不用等
        try:
            mood(code)
        except Exception as e:      # noqa: BLE001
            log.warning("板块情绪周期没算出来 %s：%s", code, e)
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
    items = overview(codes, tiers_of(), leaders_of())
    for it in items:
        try:
            it["top"] = [{"name": m["name"], "chg": m["chg"], "amount_yi": _r((m["amount"] or 0) / 1e8, 2)}
                         for m in sorted(members(it["code"]), key=lambda m: -(m["amount"] or 0))[:5]]
        except SectorError:
            it["top"] = []
    data = {"date": str(market.today()), "generated_at": f"{market.now():%Y-%m-%d %H:%M}", "sectors": items}
    try:
        from . import marketmood
        mk = marketmood.mood()
        if not mk.get("error"):
            t = mk["today"]
            data["market"] = {"stage": mk["stage"], "temp": mk["temp"], "dir": mk["dir"], "dir_txt": mk["dir_txt"], "date": mk["date"],
                              "trail": mk["trail"], "parts": t["parts"], "changes": t["ch"],
                              **{k: t.get(k) for k in ("zt", "dt", "zbr", "lb", "lb_names", "prem", "promo", "big", "vr", "up")}}
    except Exception as e:      # noqa: BLE001  大盘情绪出错不影响导出
        log.warning("大盘情绪没导出：%s", e)
    path = Path(path or notes_dir() / "watch.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return path, len(items)
