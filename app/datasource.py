"""行情来源。线上默认用腾讯行情（免 Key）；也可切到 TSP 开放接口；开发和测试用本地 parquet。"""
import datetime as dt
import functools
import logging
import time

import httpx
import pandas as pd

from . import config, market

log = logging.getLogger("tsignal.datasource")

COLS = ["date", "open", "high", "low", "close", "amount"]


class SourceError(Exception):
    pass


class TSPSource:
    """tick-stock-panel 开放接口。日K已是前复权；交易时段会注入当日实时蜡烛（is_live=True）。"""

    def __init__(self, base_url, token, timeout=30):
        self.base = base_url
        self.http = httpx.Client(timeout=timeout, headers={"Authorization": f"Bearer {token}"} if token else {})

    def _get(self, path, **params):
        try:
            r = self.http.get(self.base + path, params=params)
        except httpx.HTTPError as e:
            raise SourceError(f"TSP 连接失败：{type(e).__name__}") from None
        if r.status_code == 401 or r.status_code == 403:
            raise SourceError("TSP Token 无效或权限不足（需要 read:market）")
        if r.status_code >= 400:
            raise SourceError(f"TSP 返回 {r.status_code}")
        return r.json()

    def daily(self, symbol, start, end=None):
        """返回 (bars DataFrame, meta)。bars 含 is_live 列；meta 含 name、list_date。"""
        p = {"symbol": symbol, "start_date": str(start)}
        if end:
            p["end_date"] = str(end)
        js = self._get("/api/kline/daily", **p)
        rows = js.get("rows") or []
        df = pd.DataFrame(rows)
        if df.empty:
            df = pd.DataFrame(columns=COLS + ["is_live"])
        for k in COLS:
            if k not in df.columns:
                df[k] = None
        df["is_live"] = df["is_live"].fillna(False).astype(bool) if "is_live" in df.columns else False
        df["date"] = df["date"].astype(str).str[:10]
        df = df[COLS + ["is_live"]].dropna(subset=["close"]).sort_values("date").drop_duplicates("date", keep="last")
        info = js.get("stock_info") or {}
        meta = {"name": js.get("name") or info.get("name") or "",
                "list_date": _date_str(info.get("list_date") or info.get("listing_date"))}
        return df.reset_index(drop=True), meta

    def search(self, q, limit=20):
        js = self._get("/api/kline/instruments/search", q=q, limit=limit, asset_types="stock,etf")
        return [{"symbol": r["symbol"], "name": r.get("name", ""), "code": r.get("code", "")}
                for r in js.get("results", [])]


class TencentSource:
    """腾讯行情（web.ifzq.gtimg.cn）前复权日K，免 Key。交易时段最后一根是当天实时蜡烛。

    单次最多返回区间内最近 640 根，更早的往前翻页。没有成交额字段，用 成交量×均价 近似
    （指标里成交额只用于 60 日内的相对比较，近似足够）。
    """
    URL = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
    PAGE = 640

    def __init__(self, timeout=20):
        self.http = httpx.Client(timeout=timeout, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"})

    @staticmethod
    def _key(symbol):
        code, ex = symbol.split(".")
        return ex.lower() + code

    def _page(self, key, start, end):
        last = None
        for attempt in range(2):                 # 失败重试一次（2026-12-22：添加持仓遇到过偶发 HTTP 错误）
            try:
                r = self.http.get(self.URL, params={"param": f"{key},day,{start},{end or ''},{self.PAGE},qfq"})
                r.raise_for_status()
                js = r.json()
                break
            except httpx.HTTPStatusError as e:
                last = f"HTTP {e.response.status_code}"
            except (httpx.HTTPError, ValueError) as e:
                last = type(e).__name__
            if attempt == 0:
                time.sleep(1)
        else:
            raise SourceError(f"腾讯行情连接失败（{key}，{last}）")
        d = ((js or {}).get("data") or {}).get(key)
        if not isinstance(d, dict):
            raise SourceError(f"腾讯行情没有 {key} 的数据")
        rows = d.get("qfqday") or d.get("day") or []
        qt = (d.get("qt") or {}).get(key) or []
        return rows, (qt[1] if len(qt) > 1 else "")

    def daily(self, symbol, start, end=None):
        try:
            return self._daily(symbol, start, end)
        except SourceError as e:
            log.warning("腾讯日K取不到 %s：%s，改用 BaoStock", symbol, e)
            try:
                return baostock_daily(symbol, start, end)
            except Exception as e2:      # noqa: BLE001
                raise SourceError(f"{e}；BaoStock 也没取到（{type(e2).__name__}: {e2}）"[:200]) from None

    def _daily(self, symbol, start, end=None):
        key, start = self._key(symbol), str(start)
        rows, name = self._page(key, start, end)
        allrows = list(rows)
        for _ in range(20):                      # 往前翻页直到覆盖 start
            if len(rows) < self.PAGE or not rows or rows[0][0] <= start:
                break
            prev_end = str(dt.date.fromisoformat(rows[0][0]) - dt.timedelta(days=1))
            rows, _n = self._page(key, start, prev_end)
            allrows = list(rows) + allrows
        # 腾讯日K成交量：沪深主板 / 创业板单位是“手”（100 股），科创板（688/689）是“股”
        lot = 1 if symbol[:3] in ("688", "689") else 100
        recs = []
        for x in allrows:
            try:
                o, c, h, l, vol = (float(x[i]) for i in range(1, 6))
            except (TypeError, ValueError, IndexError):
                continue
            recs.append({"date": str(x[0])[:10], "open": o, "high": h, "low": l, "close": c,
                         "amount": vol * lot * (o + h + l + c) / 4})
        df = pd.DataFrame(recs, columns=COLS)
        df = df[df.date >= start].sort_values("date").drop_duplicates("date", keep="last").reset_index(drop=True)
        now = market.now()
        live = (len(df) > 0 and df["date"].iloc[-1] == str(now.date()) and now.time() < dt.time(15, 0))
        df["is_live"] = False
        if live:
            df.loc[df.index[-1], "is_live"] = True
        meta = {"name": name, "list_date": None}
        if end is None:
            df, meta["today_from_quote"] = self._today_from_quote(symbol, df, now)
        return df, meta

    @staticmethod
    def _today_from_quote(symbol, df, now):
        """备用来源：收盘后（15:05 起）腾讯日K还没有今天这根时，用收盘后的实时行情补上今天的日K。
        只在这些条件都满足时补：今天是交易日、日K最后一根正好是上一个交易日、行情时间是今天且没停牌、
        行情的昨收和日K最后收盘一致（不一致说明今天除权、前复权历史还没更新，补上去会多出一个假缺口）。
        补的这根不标实时；下次取数腾讯有了正式日K会整段覆盖。"""
        today = now.date()
        if (now.time() < dt.time(15, 5) or not market.is_trading_day(today) or df.empty
                or df["date"].iloc[-1] != str(market.prev_trading_day(today))):
            return df, False
        try:
            from . import quotes
            q = quotes.get([symbol]).get(symbol)
        except Exception:      # noqa: BLE001  备用来源取不到就当没有
            return df, False
        if not q or q.get("halted") or str(q.get("time", ""))[:10] != str(today):
            return df, False
        o, h, l, c, pc = (q.get(k) for k in ("open", "high", "low", "price", "prev_close"))
        if not all(isinstance(x, (int, float)) and x > 0 for x in (o, h, l, c, pc)):
            return df, False
        if abs(pc / float(df["close"].iloc[-1]) - 1) > 0.002:
            return df, False
        amt = q.get("amount") or 0.0
        row = {"date": str(today), "open": o, "high": max(h, o, c), "low": min(l, o, c), "close": c,
               "amount": float(amt), "is_live": False}
        return pd.concat([df, pd.DataFrame([row])], ignore_index=True), True

    def search(self, q, limit=20):
        from . import instruments
        return instruments.search(q, limit)


class ParquetSource:
    """研究面板（astock-data 前复权价）。只在开发 / 测试 / 历史重放时使用，没有实时行情。"""

    def __init__(self, path):
        self.path = path

    @functools.cached_property
    def panel(self):
        p = pd.read_parquet(self.path, columns=["date", "code", "aopen", "ahigh", "alow", "aclose", "amount"])
        p = p.rename(columns={"aopen": "open", "ahigh": "high", "alow": "low", "aclose": "close"})
        p["date"] = p["date"].dt.strftime("%Y-%m-%d")
        return p

    def daily(self, symbol, start, end=None):
        end = str(end or market.today())
        g = self.panel[(self.panel.code == symbol) & (self.panel.date >= str(start)) & (self.panel.date <= end)]
        df = g[COLS].copy().reset_index(drop=True)
        df["is_live"] = False
        return df, {"name": symbol.split(".")[0], "list_date": None}

    def search(self, q, limit=20):
        q = q.strip().upper()
        codes = sorted(self.panel.code.unique())
        return [{"symbol": c, "name": c.split(".")[0], "code": c.split(".")[0]} for c in codes if q in c][:limit]


def _date_str(v):
    if not v:
        return None
    s = str(v)
    if len(s) == 8 and s.isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:]}"
    return s[:10]


_SRC = None


def get():
    global _SRC
    if _SRC is None:
        S = config.S
        if S.data_source == "parquet":
            _SRC = ParquetSource(S.parquet_path)
        elif S.data_source == "tsp":
            _SRC = TSPSource(S.tsp_base_url, S.tsp_token)
        else:
            _SRC = TencentSource()
    return _SRC


def set_source(src):
    global _SRC
    _SRC = src


def fetch_start(anchor_date, warmup_days=160):
    """回放起点再往前留足预热（MA60 + 斜率 + 60 日区间至少要 70 根）。"""
    d = dt.date.fromisoformat(anchor_date)
    return market.trading_days_back(d, warmup_days)



def baostock_daily(symbol, start, end=None, bs=None):
    """备用日K来源（2026-12-22）：BaoStock 前复权日K（腾讯日K接口出错时用）。返回和 TencentSource.daily 一样的 (df, meta)。"""
    if bs is None:
        import baostock as bs      # noqa: PLC0415
    code, ex = symbol.split(".")
    bcode = f"{ex.lower()}.{code}"
    lg = bs.login()
    if lg.error_code != "0":
        raise SourceError(f"BaoStock 登录失败：{lg.error_msg}")
    try:
        rs = bs.query_history_k_data_plus(bcode, "date,open,high,low,close,amount", start_date=str(start),
                                          end_date=str(end or market.today()), frequency="d", adjustflag="2")
        if rs.error_code != "0":
            raise SourceError(f"BaoStock：{rs.error_msg}")
        recs = []
        while rs.next():
            d, o, h, lo, c, a = rs.get_row_data()[:6]
            try:
                recs.append({"date": d, "open": float(o), "high": float(h), "low": float(lo), "close": float(c), "amount": float(a or 0)})
            except ValueError:
                continue
        name = ""
        try:
            rb = bs.query_stock_basic(code=bcode)
            if rb.error_code == "0" and rb.next():
                name = rb.get_row_data()[1]
        except Exception:      # noqa: BLE001
            pass
    finally:
        try:
            bs.logout()
        except Exception:      # noqa: BLE001
            pass
    if not recs:
        raise SourceError(f"BaoStock 没有 {symbol} 的日K")
    df = pd.DataFrame(recs, columns=COLS)
    df = df[df.date >= str(start)].sort_values("date").drop_duplicates("date", keep="last").reset_index(drop=True)
    df["is_live"] = False
    return df, {"name": name, "list_date": None, "source": "baostock"}


def tencent_probe(symbols):
    """管理员诊断：直接请求腾讯日K接口，返回每只的 HTTP 状态和有没有数据（不写库）。"""
    src = TencentSource(timeout=10)
    out = []
    start = str(market.today() - dt.timedelta(days=30))
    for s_ in symbols:
        key = src._key(s_)
        try:
            r = src.http.get(src.URL, params={"param": f"{key},day,{start},,10,qfq"})
            js = r.json() if r.status_code == 200 else None
            d = ((js or {}).get("data") or {}).get(key)
            out.append({"symbol": s_, "status": r.status_code, "has_data": isinstance(d, dict) and bool(d.get("qfqday") or d.get("day")),
                        "body": r.text[:120] if r.status_code != 200 else ""})
        except Exception as e:      # noqa: BLE001
            out.append({"symbol": s_, "error": f"{type(e).__name__}: {e}"[:160]})
    return out
