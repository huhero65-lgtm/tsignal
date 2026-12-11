"""每日涨停池 / 跌停池 / 炸板池 / 昨日涨停股今日表现（东方财富 push2ex），板块情绪周期用（2026-12-11 起）。

每天一份：{"v": 2, "zt": [[代码, 名称, 连板数, 首次封板时间 HHMMSS, 成交额(亿)], ...], "dt": [代码...], "zb": [代码...],
"zbx": [[代码, 今日涨跌%], ...], "yz": [[代码, 今日涨跌%], ...]}
代码是 6 位数字。“yz”是前一个交易日涨停的股票今天的涨跌，“zbx”是炸板股今天的涨跌。
2026-12-11 之前存的是 v1（zt 只有前三项，没有 zbx），读到 v1 的定稿会再取一次升级。

来源：先直连东方财富；连不上时读 Supabase 表 market_pool（Supabase 自己在工作日 15:05 / 15:35 / 17:00 各取一份，
历史从 2026-11-23 起），用公开密钥只读。
缓存：存进本地 market_pool 表；过去的日子和今天 15:10 以后取到的算定稿，以后不再取；盘中的 60 秒内复用。
"""
import json
import logging
import time

import httpx

from . import db, feed, health, market

log = logging.getLogger("tsignal.pools")

URL = "https://push2ex.eastmoney.com/"
Q = {"ut": "7eea3edcaed734bea9cbfc24409ed989", "dpt": "wz.ztzt", "Pageindex": 0, "pagesize": 500}
EPS = {"zt": ("getTopicZTPool", "fbt:asc"), "dt": ("getTopicDTPool", "fund:asc"),
       "zb": ("getTopicZBPool", "fbt:asc"), "yz": ("getYesterdayZTPool", "zs:desc")}
_mem = {}
_down = {"until": 0.0}


class PoolError(Exception):
    pass


def _one(name, sort, ds):
    from .sectors import _client
    last = None
    for _ in (0, 1):
        try:
            r = _client().get(URL + name, params={**Q, "sort": sort, "date": ds})
            r.raise_for_status()
            return (r.json() or {}).get("data")
        except (httpx.HTTPError, ValueError) as e:
            last = e
            time.sleep(0.3)
    raise PoolError(f"东方财富涨停池取不到：{type(last).__name__}")


def _from_em(date):
    """None = 那天没有数据（休市，或还没开盘）。注意接口返回的 qdate 是查询当天，不是数据日期，不能拿来判断。"""
    if time.time() < _down["until"]:
        raise PoolError("东方财富涨停池最近断连")
    ds = date.replace("-", "")
    try:
        zt = _one(*EPS["zt"], ds)
        if not zt or not zt.get("tc"):
            return None
        out = {"v": 2, "zt": [[str(x.get("c", "")), x.get("n") or "", int(x.get("lbc") or 1), int(x.get("fbt") or 0),
                               round(float(x.get("amount") or 0) / 1e8, 2)] for x in zt.get("pool") or []]}
        for k in ("dt", "zb"):
            d = _one(*EPS[k], ds)
            out[k] = [str(x.get("c", "")) for x in (d or {}).get("pool") or []]
            if k == "zb":
                out["zbx"] = [[str(x.get("c", "")), round(float(x.get("zdp") or 0), 2)] for x in (d or {}).get("pool") or []]
        d = _one(*EPS["yz"], ds)
        out["yz"] = [[str(x.get("c", "")), round(float(x.get("zdp") or 0), 2)] for x in (d or {}).get("pool") or []]
        return out
    except PoolError:
        _down["until"] = time.time() + 300
        raise


def _from_supabase(date):
    if not feed.configured():
        raise PoolError("没有配置 Supabase")
    try:
        with feed._client() as c:
            r = c.get("/market_pool", params={"select": "date,data", "date": f"eq.{date}"})
    except httpx.HTTPError as e:
        raise PoolError(f"连不上 Supabase：{type(e).__name__}") from e
    if r.status_code >= 300:
        raise PoolError(f"Supabase 返回 HTTP {r.status_code}")
    rows = r.json() or []
    d = rows[0].get("data") if rows else None
    return d if d and d.get("zt") else None


def _final(date):
    today = str(market.today())
    if date < today:
        return True
    n = market.now()
    return date == today and n.hour * 60 + n.minute >= 15 * 60 + 10


def get(date):
    """某一天的明细（dict），没有数据返回 None。date 是 YYYY-MM-DD。"""
    date = str(date)
    row = db.q1("SELECT data, final FROM market_pool WHERE date=?", (date,))
    if row and row["final"]:
        old = json.loads(row["data"])
        if old.get("v", 1) >= 2:
            return old
    hit = _mem.get(date)
    if hit and time.time() - hit[0] < 60:
        return hit[1]
    data, src, err = None, None, ""
    try:
        data, src = _from_em(date), "ok"
    except PoolError as e:
        err = str(e)
        try:
            data, src = _from_supabase(date), "fallback"
        except (PoolError, ValueError) as e2:
            err += f"；{e2}"
    if data is not None:
        final = _final(date)
        db.ex("INSERT OR REPLACE INTO market_pool(date, data, final, src, updated_at) VALUES(?,?,?,?,datetime('now','localtime'))",
              (date, json.dumps(data, ensure_ascii=False), int(final), src))
        health.mark("market_pool", src, "" if src == "ok" else f"东方财富连不上，用 Supabase 的（{err[:60]}）")
    elif row:
        data = json.loads(row["data"])
    elif err and date == str(market.today()) and _final(date):
        health.mark("market_pool", "missing", err[:80])     # 盘中取不到时板块情绪按成分股估算，不算缺失
    _mem[date] = (time.time(), data)
    return data
