"""本地证券列表：添加自选时按代码、名称、拼音首字母联想。

列表来自东方财富全市场行情列表（A 股 + ETF），拼音首字母用 pypinyin 生成。
保存在 instrument 表；为空或超过 7 天未更新时，在后台线程里刷新，不阻塞请求。
"""
import datetime as dt
import logging
import threading

import httpx

from . import db, market

log = logging.getLogger("tsignal.instruments")

EM_URL = "https://82.push2.eastmoney.com/api/qt/clist/get"
UNIVERSES = {
    "stock": "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23,m:0+t:81+s:2048",   # 沪深京 A 股
    "etf": "b:MK0021,b:MK0022,b:MK0023,b:MK0024",                     # ETF
}
STALE_DAYS = 7
_lock = threading.Lock()
_refreshing = False


def _abbr(name):
    """拼音首字母（小写）。多音字取常用读音；字母数字原样保留。"""
    from pypinyin import Style, lazy_pinyin
    out = []
    for p in lazy_pinyin(name, style=Style.FIRST_LETTER, errors="default"):
        out.append(p.lower())
    return "".join(ch for ch in "".join(out) if ch.isalnum())


def _symbol(code, market_flag):
    if code.startswith(("92", "4", "8")):
        return f"{code}.BJ"
    return f"{code}.SH" if int(market_flag) == 1 else f"{code}.SZ"


def fetch_all(http=None, page_size=100):
    """从东方财富拉全部 A 股和 ETF。返回 [(symbol, code, name, kind)]。"""
    http = http or httpx.Client(timeout=20, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"})
    out = {}
    for kind, fs in UNIVERSES.items():
        pn, total = 1, None
        while True:
            r = http.get(EM_URL, params={"pn": pn, "pz": page_size, "po": 1, "np": 1, "fltt": 2, "invt": 2,
                                         "fid": "f12", "fs": fs, "fields": "f12,f13,f14"})
            r.raise_for_status()
            data = (r.json() or {}).get("data") or {}
            rows = data.get("diff") or []
            total = data.get("total") or 0
            for x in rows:
                code, name = str(x.get("f12", "")), str(x.get("f14", "")).strip()
                if len(code) == 6 and code.isdigit() and name and name != "-":
                    out.setdefault(_symbol(code, x.get("f13", 0)), (code, name, kind))
            if not rows or pn * page_size >= total:
                break
            pn += 1
    return [(s, c, n, k) for s, (c, n, k) in out.items()]


def save(items):
    now = market.now().isoformat(timespec="seconds")
    rows = [(s, c, n, _abbr(n), k, now) for s, c, n, k in items]
    with db.tx() as c:
        c.execute("DELETE FROM instrument")
        c.executemany("INSERT INTO instrument(symbol,code,name,abbr,kind,updated_at) VALUES(?,?,?,?,?,?)", rows)
    db.put_setting("instruments_updated", now)
    return len(rows)


def refresh():
    items = fetch_all()
    if len(items) < 1000:          # 明显不完整就不覆盖旧列表
        raise RuntimeError(f"证券列表不完整（{len(items)} 条）")
    n = save(items)
    log.info("证券列表已更新：%d 条", n)
    return n


def is_stale():
    last = db.get_setting("instruments_updated")
    if not last or not db.q1("SELECT 1 FROM instrument LIMIT 1"):
        return True
    try:
        return market.now() - dt.datetime.fromisoformat(last) > dt.timedelta(days=STALE_DAYS)
    except ValueError:
        return True


def refresh_in_background():
    """列表为空或过期时后台刷新（同一时间只跑一个）。"""
    global _refreshing
    with _lock:
        if _refreshing or not is_stale():
            return False
        _refreshing = True

    def run():
        global _refreshing
        try:
            refresh()
        except Exception as e:
            log.warning("证券列表刷新失败：%s", e)
        finally:
            _refreshing = False

    threading.Thread(target=run, name="instruments-refresh", daemon=True).start()
    return True


def count():
    r = db.q1("SELECT COUNT(*) n FROM instrument")
    return r["n"] if r else 0


def search(q, limit=12):
    """代码 / 名称 / 拼音首字母联想。排序：代码完全相同 > 代码前缀 > 首字母前缀 > 名称前缀 > 名称包含 > 首字母包含；同档股票在 ETF 前。"""
    q = q.strip()
    if not q:
        return []
    ql = q.lower().replace("%", "").replace("_", "")
    cols = "symbol, code, name, abbr, kind"
    if ql.isdigit():                                   # 纯数字：按代码前缀
        rows = db.q(f"SELECT {cols} FROM instrument WHERE code LIKE ? "
                    "ORDER BY code<>?, kind<>'stock', code LIMIT ?", (ql + "%", ql, limit))
    elif market.to_symbol(q) and any(ch.isdigit() for ch in q):   # sh600519 / 600519.SH
        rows = db.q(f"SELECT {cols} FROM instrument WHERE symbol=?", (market.to_symbol(q),))
    else:                                              # 名称 / 拼音首字母
        like = f"%{ql}%"
        rows = db.q(f"SELECT {cols} FROM instrument WHERE abbr LIKE ? OR lower(name) LIKE ? LIMIT 500", (like, like))

        def rank(r):
            name = r["name"].lower()
            tier = (0 if r["abbr"] == ql or name == ql else
                    1 if r["abbr"].startswith(ql) else
                    2 if name.startswith(ql) else
                    3 if ql in name else 4)
            return (tier, r["kind"] != "stock", len(r["name"]), r["code"])

        rows = sorted(rows, key=rank)[:limit]
    return [{"symbol": r["symbol"], "code": r["code"], "name": r["name"], "abbr": r["abbr"], "kind": r["kind"]}
            for r in rows]


def name_of(symbol):
    r = db.q1("SELECT name FROM instrument WHERE symbol=?", (symbol,))
    return r["name"] if r else ""
