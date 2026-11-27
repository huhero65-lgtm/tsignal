"""本地证券列表：添加自选时按代码、名称、拼音首字母联想。

列表来自新浪（失败时东方财富）全市场行情列表（A 股 + ETF），拼音首字母用 pypinyin 生成。
保存在 instrument 表；为空或超过 7 天未更新时，在后台线程里刷新，不阻塞请求。
"""
import datetime as dt
import logging
import re
import threading

import httpx

from . import db, market

log = logging.getLogger("tsignal.instruments")

SINA_URL = "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData"
SINA_NODES = {"stock": "hs_a", "etf": "etf_hq_fund"}
EM_HOSTS = ["push2.eastmoney.com", "82.push2.eastmoney.com", "17.push2.eastmoney.com"]
EM_UNIVERSES = {
    "stock": "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23,m:0+t:81+s:2048",   # 沪深京 A 股
    "etf": "b:MK0021,b:MK0022,b:MK0023,b:MK0024",                     # ETF
}
SMARTBOX_URL = "https://smartbox.gtimg.cn/s3/"
STALE_DAYS = 7
VERSION = "3"         # 首字母格式变了就加一，部署后自动重新下载
MIN_ITEMS = 1000      # 少于这个数说明下载不完整，不覆盖旧列表
_lock = threading.Lock()
_refreshing = False


# 股票名称里常见、确实有两种读法的字。只给这些字补第二种首字母，其余字只用词组判断出的主读音，
# 避免“信(shen)”“地(de)”这类生僻读音让筛选结果变杂。
HETERONYMS = {"长": "cz", "重": "cz", "行": "hx", "乐": "ly", "厦": "xs", "藏": "zc", "盛": "sc", "传": "cz",
              "调": "dt", "曾": "zc", "单": "ds", "朝": "cz", "解": "jx", "石": "sd", "省": "sx", "屯": "tz",
              "宿": "sx", "覃": "qt", "仇": "cq", "区": "qo", "查": "cz", "参": "cs", "柏": "bb", "沈": "s",
              "会": "hk", "降": "jx", "茄": "qj", "伺": "sc", "车": "cj", "露": "ll", "薄": "bb", "差": "cc"}


def _abbr(name, max_variants=8):
    """拼音首字母（小写）。返回 "主读音|其他读音…"：主读音按词组判断（长江→cj、银行→yh），
    再给常见多音字补另一种读法（长信 → zx|cx），避免词库没收录时搜不到。字母数字原样保留。"""
    from pypinyin import Style, lazy_pinyin
    letters = lazy_pinyin(name, style=Style.FIRST_LETTER, errors="default")
    keep = lambda t: "".join(ch for ch in t.lower() if ch.isalnum())
    # lazy_pinyin 对连续的非汉字会合成一段，按字符对齐时逐个展开
    per_char, i = [], 0
    for seg in letters:
        if len(seg) > 1 and not ("\u4e00" <= name[i] <= "\u9fff"):
            for ch in seg:
                per_char.append((name[i] if i < len(name) else ch, keep(ch)))
                i += 1
        else:
            per_char.append((name[i] if i < len(name) else "", keep(seg)))
            i += 1
    primary = "".join(l for _, l in per_char)
    variants = [""]
    for ch, l in per_char:
        opts = list(dict.fromkeys([l] + [x for x in HETERONYMS.get(ch, "") if x != l])) if l else [""]
        variants = [v + o for v in variants for o in opts][: max_variants * 2]
    out = [primary] + [v for v in dict.fromkeys(variants) if v != primary]
    return "|".join(out[:max_variants])


def _symbol(code, market_flag):
    if code.startswith(("92", "4", "8")):
        return f"{code}.BJ"
    return f"{code}.SH" if int(market_flag) == 1 else f"{code}.SZ"


def _client():
    return httpx.Client(timeout=20, headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"})


def _from_sina(http, page_size=100):
    out = {}
    for kind, node in SINA_NODES.items():
        for page in range(1, 200):
            r = http.get(SINA_URL, params={"page": page, "num": page_size, "sort": "symbol", "asc": 1, "node": node},
                         headers={"Referer": "https://vip.stock.finance.sina.com.cn/"})
            r.raise_for_status()
            rows = r.json() if r.text.strip() not in ("", "null") else []
            for x in rows or []:
                sym, name = str(x.get("symbol", "")), str(x.get("name", "")).strip()
                code, ex = sym[2:], sym[:2].upper()
                if ex in ("SH", "SZ", "BJ") and len(code) == 6 and code.isdigit() and name:
                    out.setdefault(f"{code}.{ex}", (code, name, kind))
            if not rows or len(rows) < page_size:
                break
    return out


def _from_eastmoney(http, page_size=100):
    last = None
    for host in EM_HOSTS:
        try:
            out = {}
            for kind, fs in EM_UNIVERSES.items():
                pn = 1
                while True:
                    r = http.get(f"https://{host}/api/qt/clist/get",
                                 params={"pn": pn, "pz": page_size, "po": 1, "np": 1, "fltt": 2, "invt": 2,
                                         "fid": "f12", "fs": fs, "fields": "f12,f13,f14"},
                                 headers={"Referer": "https://quote.eastmoney.com/"})
                    r.raise_for_status()
                    data = (r.json() or {}).get("data") or {}
                    rows, total = data.get("diff") or [], data.get("total") or 0
                    for x in rows:
                        code, name = str(x.get("f12", "")), str(x.get("f14", "")).strip()
                        if len(code) == 6 and code.isdigit() and name and name != "-":
                            out.setdefault(_symbol(code, x.get("f13", 0)), (code, name, kind))
                    if not rows or pn * page_size >= total:
                        break
                    pn += 1
            return out
        except (httpx.HTTPError, ValueError) as e:
            last = e
    raise last or RuntimeError("东方财富不可用")


def fetch_all(http=None, page_size=100):
    """拉全部 A 股和 ETF：先新浪，失败或不完整再东方财富。返回 [(symbol, code, name, kind)]。"""
    http = http or _client()
    errors = []
    for name, fn in (("新浪", _from_sina), ("东方财富", _from_eastmoney)):
        try:
            out = fn(http, page_size)
            if len(out) >= MIN_ITEMS:
                return [(s, c, n, k) for s, (c, n, k) in out.items()]
            errors.append(f"{name}只有 {len(out)} 条")
        except Exception as e:
            errors.append(f"{name}：{type(e).__name__} {e}"[:120])
    raise RuntimeError("证券列表下载失败（" + "；".join(errors) + "）")


def smartbox(q, limit=12, http=None):
    """腾讯联想接口（证券列表还没下载好时的后备）。只保留沪深京 A 股和 ETF/LOF。"""
    http = http or _client()
    try:
        r = http.get(SMARTBOX_URL, params={"v": 2, "t": "all", "q": q}, timeout=5)
        r.raise_for_status()
    except httpx.HTTPError:
        return []
    m = re.search(r'v_hint="(.*)"', r.text, re.S)
    if not m or m.group(1) in ("", "N"):
        return []
    raw = m.group(1).encode("latin-1", "backslashreplace").decode("unicode_escape")
    out = []
    for e in raw.split("^"):
        f = e.split("~")
        if len(f) < 5:
            continue
        ex, code, name, abbr, typ = f[0].upper(), f[1], f[2], f[3], f[4]
        if ex in ("SH", "SZ", "BJ") and len(code) == 6 and (typ.startswith("GP-A") or typ in ("ETF", "LOF")):
            out.append({"symbol": f"{code}.{ex}", "code": code, "name": name, "abbr": abbr.lower(),
                        "kind": "stock" if typ.startswith("GP") else "etf"})
    return out[:limit]


def save(items):
    now = market.now().isoformat(timespec="seconds")
    rows = [(s, c, n, _abbr(n), k, now) for s, c, n, k in items]
    with db.tx() as c:
        c.execute("DELETE FROM instrument")
        c.executemany("INSERT INTO instrument(symbol,code,name,abbr,kind,updated_at) VALUES(?,?,?,?,?,?)", rows)
    db.put_setting("instruments_updated", now)
    db.put_setting("instruments_version", VERSION)
    return len(rows)


def refresh():
    n = save(fetch_all())
    log.info("证券列表已更新：%d 条", n)
    return n


def is_stale():
    last = db.get_setting("instruments_updated")
    if not last or db.get_setting("instruments_version") != VERSION or not db.q1("SELECT 1 FROM instrument LIMIT 1"):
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
            name, vs = r["name"].lower(), r["abbr"].split("|")
            tier = (0 if ql in vs or name == ql else
                    1 if vs[0].startswith(ql) else
                    2 if any(v.startswith(ql) for v in vs) or name.startswith(ql) else
                    3 if ql in name or ql in vs[0] else 4)
            return (tier, r["kind"] != "stock", len(r["name"]), r["code"])

        rows = sorted(rows, key=rank)[:limit]

    def shown(r):                                      # 返回命中的那个读音，前端据此高亮
        vs = r["abbr"].split("|")
        return next((v for v in vs if ql in v), vs[0])
    return [{"symbol": r["symbol"], "code": r["code"], "name": r["name"], "abbr": shown(r), "kind": r["kind"]}
            for r in rows]


def name_of(symbol):
    r = db.q1("SELECT name FROM instrument WHERE symbol=?", (symbol,))
    return r["name"] if r else ""


_abbr_cache = {}


def abbrs(pairs):
    """[(symbol, name)] → {symbol: "主读音|其他读音"}。优先用证券列表，没有就按名称现算。"""
    pairs = [(s, n) for s, n in pairs if s]
    if not pairs:
        return {}
    syms = list({s for s, _ in pairs})
    found = {}
    for i in range(0, len(syms), 500):
        chunk = syms[i:i + 500]
        for r in db.q(f"SELECT symbol, abbr FROM instrument WHERE symbol IN ({','.join('?' * len(chunk))})", chunk):
            found[r["symbol"]] = r["abbr"]
    for s, n in pairs:
        if s not in found and n:
            if n not in _abbr_cache:
                _abbr_cache[n] = _abbr(n)
            found[s] = _abbr_cache[n]
    return found


def fill_abbr(rows, sym_key="symbol", name_key="name"):
    """给每行加上 abbr（列表页按简拼筛选用），原地修改并返回。"""
    m = abbrs([(r.get(sym_key), r.get(name_key, "")) for r in rows])
    for r in rows:
        r["abbr"] = m.get(r.get(sym_key), "")
    return rows


def text_abbr(text):
    """任意文字（如用户显示名）的简拼。"""
    if not text:
        return ""
    if text not in _abbr_cache:
        _abbr_cache[text] = _abbr(text)
    return _abbr_cache[text]


def matches(row, q):
    """列表筛选：代码 / 名称 / 简拼（任一读音）包含 q 即命中。与前端 T.match 规则一致。"""
    q = (q or "").strip().lower()
    if not q:
        return True
    sym = str(row.get("symbol", "")).lower()
    name = str(row.get("name", "")).lower()
    return q in sym or q in name or any(q in v for v in str(row.get("abbr", "")).split("|") if v)
