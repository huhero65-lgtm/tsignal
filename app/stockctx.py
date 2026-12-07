"""个股分析的“当天背景”：大盘指数涨跌、所属概念（东方财富数据中心，含入选理由）和概念当天涨跌、公司公告（东方财富公告）。
只在生成日报时取一次，存进日报（旧日报没有这部分就不显示）。每样都可能取不到，取不到就省略，不影响日报。"""
import datetime as dt
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

from . import config

log = logging.getLogger("tsignal.stockctx")
_http = None
_lock = threading.Lock()
_cache = {}
INDEXES = {"000001.SH": "上证指数", "000300.SH": "沪深300", "399006.SZ": "创业板指", "000688.SH": "科创50"}
# 不是“题材”的概念（指数成分、资金通道、机构持仓之类），归因时不算
META = ("富时罗素", "MSCI", "标准普尔", "融资融券", "深股通", "沪股通", "机构重仓", "QFII", "社保重仓", "基金重仓", "创业板综",
        "深成500", "中证500", "上证180", "上证380", "HS300", "央视50", "预盈预增", "预亏预减", "转债标的", "破净股", "低价股",
        "AH股", "GDR", "百元股", "昨日", "近期新高", "专精特新")


def _client():
    global _http
    if _http is None:
        _http = httpx.Client(timeout=10, headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36",
                                                  "Referer": "https://data.eastmoney.com/"})
    return _http


def _cached(key, ttl, fn):
    now = time.time()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < ttl:
            return hit[1]
    from . import health
    try:
        v = fn()
        health.mark("stockctx", "ok")
    except Exception as e:      # noqa: BLE001
        log.info("背景数据没取到 %s：%s", key, e)
        health.mark("stockctx", "missing", f"{key.split(':')[0]}：{type(e).__name__}")
        v = None
    with _lock:
        _cache[key] = (now if v is not None else now - ttl + 60, v)     # 没取到的 1 分钟后再试
    return v


def offline():
    return config.S.data_source == "parquet"          # 测试 / 离线：不联网


# ---------------- 大盘 ----------------
def index_changes(date):
    """{指数名: 当天涨跌%}（腾讯日K）。"""
    if offline():
        return {}

    def go():
        out = {}
        for s, name in INDEXES.items():
            k = ("sh" if s.endswith(".SH") else "sz") + s[:6]
            r = _client().get("https://web.ifzq.gtimg.cn/appstock/app/kline/kline", params={"param": f"{k},day,,,40"})
            rows = ((r.json().get("data") or {}).get(k) or {}).get("day") or []
            ds = [x[0] for x in rows]
            if date in ds:
                i = ds.index(date)
                if i > 0:
                    out[name] = round((float(rows[i][2]) / float(rows[i - 1][2]) - 1) * 100, 2)
        return out
    return _cached(f"idx:{date}", 600, go) or {}


def market_line(chg_map, symbol):
    """大盘那一句：上证、沪深300，再加这只票所在板块的指数（创业板 / 科创板）。"""
    names = ["上证指数", "沪深300"]
    code = symbol[:3]
    if code in ("300", "301"):
        names.append("创业板指")
    elif code in ("688", "689"):
        names.append("科创50")
    return {n: chg_map[n] for n in names if n in chg_map}


# ---------------- 概念 ----------------
def concepts_of(symbol):
    """[{code, name, reason}]：东方财富数据中心“核心题材”，只要明确的题材（IS_PRECISE=1），去掉指数成分之类。缓存 12 小时。"""
    if offline():
        return []

    def go():
        r = _client().get("https://datacenter-web.eastmoney.com/api/data/v1/get",
                          params={"reportName": "RPT_F10_CORETHEME_BOARDTYPE", "filter": f'(SECUCODE="{symbol}")', "pageSize": 100,
                                  "pageNumber": 1, "columns": "NEW_BOARD_CODE,BOARD_NAME,SELECTED_BOARD_REASON,IS_PRECISE"})
        rows = ((r.json() or {}).get("result") or {}).get("data") or []
        out = []
        for x in rows:
            name = str(x.get("BOARD_NAME") or "").strip()
            if str(x.get("IS_PRECISE")) != "1" or not name or any(m in name for m in META):
                continue
            out.append({"code": x.get("NEW_BOARD_CODE") or "", "name": name, "reason": (x.get("SELECTED_BOARD_REASON") or "").strip()})
        return out
    return _cached(f"cp:{symbol}", 43200, go) or []


def concept_changes(date, codes=()):
    """({板块代码: 当天涨跌%}, 说明, 是否估算)。先用“板块热点”的全部概念列表（东方财富实时，或当天收盘后的快照）；
    取不到的、而且是今天的，按成分股实时行情等权估算（东方财富数据中心成分 + 腾讯行情）。"""
    if offline():
        return {}, None, False

    def go():
        from . import sectors
        meta = {}
        items = sectors.catalog(None, meta)
        asof = meta.get("asof")
        if asof == "" or (asof and (asof[:10] != date or asof[11:16] < "15:00")):
            return {}, None                       # 只有名称，或者快照不是当天收盘后的
        return {x["code"]: x["chg"] for x in items if x.get("chg") is not None}, asof
    chg, asof = _cached(f"cc:{date}", 300, go) or ({}, None)
    chg = dict(chg)
    from . import market
    miss = [c for c in codes if c and c not in chg]
    est = False
    if miss and date == str(market.today()):
        got = _est_concepts(miss)
        chg.update(got)
        est = bool(got)
    return chg, asof, est


def _est_concepts(codes):
    """概念当天涨跌的估算：成分股实时涨跌等权平均（停牌的不算）。每个概念缓存 30 分钟。"""
    from . import quotes as tq
    from . import sectors
    out, need = {}, []
    now = time.time()
    with _lock:
        for c in codes:
            hit = _cache.get("ce:" + c)
            if hit and now - hit[0] < 1800:
                if hit[1] is not None:
                    out[c] = hit[1]
            else:
                need.append(c)
    if not need:
        return out
    def one(c):
        try:
            return c, [x for x, _ in sectors._dc_members(c)]
        except Exception as e:      # noqa: BLE001
            log.info("概念成分没取到 %s：%s", c, e)
            return c, []
    with ThreadPoolExecutor(6) as ex:
        mem = dict(ex.map(one, need))
    syms = sorted({x for v in mem.values() for x in v})
    qs = tq.get(syms) if syms else {}
    for c in need:
        xs = [qs[x]["chg"] * 100 for x in mem[c] if x in qs and qs[x].get("chg") is not None and not qs[x].get("halted")]
        v = round(sum(xs) / len(xs), 2) if len(xs) >= 5 else None
        with _lock:
            _cache["ce:" + c] = (now, v)
        if v is not None:
            out[c] = v
    return out


# ---------------- 公告 ----------------
def announcements(symbol, since, until):
    """东方财富公告：发布时间在 (since, until] 之间的 [{time, title, type}]，最多 6 条。时间是 'YYYY-MM-DD HH:MM'。"""
    if offline():
        return []

    rows = _cached(f"ann:{symbol}", 600, lambda: _ann_rows(symbol)) or []
    out = []
    for x in rows:
        t = str(x.get("display_time") or x.get("notice_date") or "")[:16]
        if not t or not (since < t <= until):
            continue
        title = str(x.get("title_ch") or x.get("title") or "")
        if "：" in title[:12] or ":" in title[:12]:
            title = title.split(":", 1)[-1].split("：", 1)[-1]
        cols = [c.get("column_name") for c in (x.get("columns") or []) if c.get("column_name")]
        out.append({"time": t, "title": title.strip(), "type": "、".join(cols[:2])})
    return out[:6]


def prev_trading_close(date, prev_date):
    """公告窗口：上一个交易日 15:00 到当天 15:00（影响当天走势的）。"""
    return f"{prev_date} 15:00", f"{date} 15:00"


def prefetch(symbols):
    """生成日报前一次性预取：各股票的概念、公告（并行），以及所有概念当天的涨跌（东方财富或成分股估算），后面逐只生成时直接用缓存。"""
    if offline() or not symbols:
        return
    from . import market
    with ThreadPoolExecutor(6) as ex:
        cps = list(ex.map(concepts_of, symbols))
        list(ex.map(lambda s: announcements(s, "", "9999"), symbols))
    codes = sorted({x["code"] for c in cps for x in c if x.get("code")})
    if codes:
        concept_changes(str(market.today()), codes)


# ---------------- 基本面、股东增减持、解禁、分时 ----------------
def _dc(report, flt, sort, n=5, columns="ALL"):
    r = _client().get("https://datacenter-web.eastmoney.com/api/data/v1/get",
                      params={"reportName": report, "columns": columns, "filter": flt, "sortColumns": sort, "sortTypes": "-1",
                              "pageSize": n, "pageNumber": 1})
    return ((r.json() or {}).get("result") or {}).get("data") or []


def fundamentals(symbol):
    """最近一期业绩（东方财富业绩报表）+ 市盈率 / 总市值（腾讯行情）。缓存 6 小时（行情部分每次现取）。"""
    if offline():
        return None

    def go():
        rows = _dc("RPT_LICO_FN_CPD", f'(SECUCODE="{symbol}")', "REPORTDATE", 1)
        if not rows:
            return None
        x = rows[0]
        return {"period": str(x.get("DATATYPE") or "").replace(" ", ""), "eps": x.get("BASIC_EPS"), "np": x.get("PARENT_NETPROFIT"),
                "np_yoy": x.get("SJLTZ"), "rev": x.get("TOTAL_OPERATE_INCOME"), "rev_yoy": x.get("YSTZ"),
                "roe": x.get("WEIGHTAVG_ROE"), "q": str(x.get("QDATE") or "")}
    out = dict(_cached(f"fin:{symbol}", 21600, go) or {})
    try:
        from . import quotes
        q = quotes.get([symbol]).get(symbol) or {}
        out.update({k: q.get(k) for k in ("pe", "mcap", "pb")})
    except Exception:              # noqa: BLE001
        pass
    return out or None


def holder_changes(symbol, since):
    """近一年重要股东二级市场增减持（东方财富），最近的在前，最多 6 条。"""
    if offline():
        return []

    def go():
        rows = _dc("RPT_SHARE_HOLDER_INCREASE", f'(SECURITY_CODE="{symbol[:6]}")', "END_DATE", 20)
        return [{"date": str(x.get("END_DATE") or "")[:10], "start": str(x.get("START_DATE") or "")[:10], "holder": x.get("HOLDER_NAME") or "",
                 "dir": x.get("DIRECTION") or "", "num": x.get("CHANGE_NUM"), "price": x.get("TRADE_AVERAGE_PRICE"),
                 "after_ratio": x.get("HOLD_RATIO"), "free_ratio": x.get("CHANGE_FREE_RATIO")} for x in rows]
    return [x for x in (_cached(f"hc:{symbol}", 21600, go) or []) if x["date"] >= since][:6]


def lifts(symbol, today):
    """限售股解禁：未来 90 天内的和过去 20 天内的（东方财富）。"""
    if offline():
        return []

    def go():
        rows = _dc("RPT_LIFT_STAGE", f'(SECURITY_CODE="{symbol[:6]}")', "FREE_DATE", 6)
        return [{"date": str(x.get("FREE_DATE") or "")[:10], "shares": x.get("CURRENT_FREE_SHARES"), "cap": x.get("LIFT_MARKET_CAP"),
                 "type": x.get("FREE_SHARES_TYPE") or "", "ratio": x.get("TOTAL_RATIO")} for x in rows]
    d0 = (dt.date.fromisoformat(today) - dt.timedelta(days=20)).isoformat()
    d1 = (dt.date.fromisoformat(today) + dt.timedelta(days=90)).isoformat()
    return [x for x in (_cached(f"lf:{symbol}", 21600, go) or []) if d0 <= x["date"] <= d1]


def recent_announcements(symbol, days, today):
    """近 days 天里和股价关系大的公告（减持、解禁、定增、回购、增持、业绩预告、问询、立案等），最近的在前。"""
    if offline():
        return []
    rows = _cached(f"ann:{symbol}", 600, lambda: _ann_rows(symbol)) or []
    since = (dt.date.fromisoformat(today) - dt.timedelta(days=days)).isoformat()
    keys = ("减持", "解禁", "向特定对象发行", "非公开发行", "定增", "回购", "增持", "业绩预告", "业绩快报", "问询", "立案", "风险提示",
            "异常波动", "停牌", "重大资产", "收购", "中标", "合同")
    out = []
    for x in rows:
        t = str(x.get("display_time") or x.get("notice_date") or "")[:10]
        title = str(x.get("title_ch") or x.get("title") or "")
        title = title.split(":", 1)[-1].split("：", 1)[-1].strip()
        if t >= since and any(k in title for k in keys):
            out.append({"date": t, "title": title})
    seen, uniq = set(), []
    for x in out:
        k = x["title"][:18]
        if k not in seen:
            seen.add(k); uniq.append(x)
    return uniq[:6]


def _ann_rows(symbol):
    r = _client().get("https://np-anotice-stock.eastmoney.com/api/security/ann",
                      params={"sr": -1, "page_size": 50, "page_index": 1, "ann_type": "A", "client_source": "web",
                              "stock_list": symbol[:6], "f_node": 0, "s_node": 0})
    return ((r.json() or {}).get("data") or {}).get("list") or []


def intraday(symbol, date, prev_close):
    """当天分时的几个特征（腾讯 5 分钟线）：开盘、有没有回到过昨收上方、最高 / 最低出现的时间、尾盘半小时的量和走法。"""
    if offline():
        return None

    def go():
        from . import minutes
        code, ex = symbol.split(".")
        r = _client().get(minutes.URL, params={"param": f"{ex.lower()}{code},m5,,320"})
        return [x for x in minutes.parse(symbol, "m5", r.json()) if x[2][:10] == date]
    rows = _cached(f"m5:{symbol}:{date}", 600, go) or []
    if len(rows) < 40 or not prev_close:
        return None
    o = rows[0][3]
    hi = max(x[4] for x in rows); lo = min(x[5] for x in rows); c = rows[-1][6]
    t_hi = next(x[2][11:] for x in rows if x[4] == hi); t_lo = next(x[2][11:] for x in rows if x[5] == lo)
    vol = [x[7] for x in rows]
    blocks = [sum(vol[i:i + 6]) for i in range(0, len(vol), 6)]          # 每半小时
    last = blocks[-1]
    rank = 1 + sum(1 for b in blocks if b > last)
    p_1430 = rows[-7][6] if len(rows) >= 7 else o
    return {"open": o, "high": hi, "low": lo, "close": c, "t_high": t_hi[:5], "t_low": t_lo[:5],
            "above_prev": bool(hi > prev_close), "below_prev": bool(lo < prev_close),
            "last30_rank": rank, "last30_share": round(last / max(sum(blocks), 1) * 100, 1), "last30_chg": round((c / p_1430 - 1) * 100, 2),
            "first30_chg": round((rows[5][6] / prev_close - 1) * 100, 2), "close_at_low": bool(c <= lo * 1.003), "close_at_high": bool(c >= hi * 0.997)}


def index_history(symbol, n=40):
    """所在板块指数（创业板 / 科创板用对应指数，其他用沪深300）近 n 天每天涨跌 {日期: %}，以及指数名。"""
    if offline():
        return None, {}
    code = symbol[:3]
    sym, name = ("sz399006", "创业板指") if code in ("300", "301") else ("sh000688", "科创50") if code in ("688", "689") else ("sh000300", "沪深300")

    def go():
        r = _client().get("https://web.ifzq.gtimg.cn/appstock/app/kline/kline", params={"param": f"{sym},day,,,{n}"})
        rows = ((r.json().get("data") or {}).get(sym) or {}).get("day") or []
        return {rows[i][0]: round((float(rows[i][2]) / float(rows[i - 1][2]) - 1) * 100, 2) for i in range(1, len(rows))}
    return name, _cached(f"ih:{sym}", 600, go) or {}
