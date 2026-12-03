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
    try:
        v = fn()
    except Exception as e:      # noqa: BLE001
        log.info("背景数据没取到 %s：%s", key, e)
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

    def go():
        r = _client().get("https://np-anotice-stock.eastmoney.com/api/security/ann",
                          params={"sr": -1, "page_size": 30, "page_index": 1, "ann_type": "A", "client_source": "web",
                                  "stock_list": symbol[:6], "f_node": 0, "s_node": 0})
        return ((r.json() or {}).get("data") or {}).get("list") or []
    rows = _cached(f"ann:{symbol}", 600, go) or []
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
