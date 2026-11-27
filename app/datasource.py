"""行情来源。线上用 TSP 开放接口（只读 read:market），开发和测试用本地 parquet。"""
import datetime as dt
import functools

import httpx
import pandas as pd

from . import config, market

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
        _SRC = ParquetSource(S.parquet_path) if S.data_source == "parquet" else TSPSource(S.tsp_base_url, S.tsp_token)
    return _SRC


def set_source(src):
    global _SRC
    _SRC = src


def fetch_start(anchor_date, warmup_days=160):
    """回放起点再往前留足预热（MA60 + 斜率 + 60 日区间至少要 70 根）。"""
    d = dt.date.fromisoformat(anchor_date)
    return market.trading_days_back(d, warmup_days)
