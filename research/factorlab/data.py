"""数据层：全市场日线面板。

来源 exp_hot.load_panel：2015-07 ~ 2023 本地数据（含退市股），2024 ~ 2026-11 腾讯（只有现在还在上市的，小盘偏乐观）。
价格是复权价；成交量用成交额代替（送转后股数会跳，成交额不会）；VWAP 没有可靠的复权值，用 (开 + 高 + 低 + 收) / 4 近似。
股票池（每天）：非 ST、非北交所、上市满 120 个交易日、当天有成交。能买 = 第二天有开盘价且不是开盘一字涨停。
标签 y_h：t 日收盘出信号，t+1 开盘买、t+1+h 开盘卖（h = 1 / 5 / 20），不能买的为空。
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import exp_hot as H  # noqa: E402

LOC, FET = "/home/claude/data", "/home/claude/hot_p"
CACHE = Path("/home/claude/flab")
START, IS_END, OOS_START = "2016-01-01", "2021-12-31", "2022-01-01"
HS = (1, 5, 20)
ARR = ("open", "high", "low", "close", "amt", "to", "vwap", "size", "y_1", "y_5", "y_20")
BOOL = ("U", "buy_ok", "upo", "dno", "upc", "uph")


def shift(a, k):
    out = np.full(a.shape, np.nan, dtype=np.float64)
    if k > 0:
        out[k:] = a[:-k]
    elif k < 0:
        out[:k] = a[-k:]
    else:
        out[:] = a
    return out


def build():
    W = H.load_panel(LOC, FET)
    dates = np.array(W["close"].index)
    syms = np.array(W["close"].columns)
    o, h, l, c, amt, to = (W[k].to_numpy(np.float64, copy=True) for k in ("open", "high", "low", "close", "amt", "to"))
    upo, dno, upc, uph, st = (W[k].to_numpy() for k in ("up_open", "dn_open", "up_close", "up_hit", "st"))
    del W
    T, N = c.shape
    bj = np.array([s.endswith(".BJ") or s[:1] in ("4", "8") for s in syms])
    age = np.cumsum(np.isfinite(c), axis=0)
    traded = np.isfinite(c) & np.isfinite(o) & (amt > 0)
    U = ~st & ~bj[None, :] & traded & (age > 120)
    for a in (o, h, l, c):
        a[~traded] = np.nan
    amt = np.where(amt > 0, amt, np.nan)
    to = np.where(to > 0, to, np.nan)
    vwap = (o + h + l + c) / 4
    mcap = amt / (to / 100)                                   # 流通市值 ≈ 成交额 ÷ 换手率
    size = np.log(pd.DataFrame(mcap).rolling(20, min_periods=10).median().to_numpy())
    fo1 = shift(o, -1)
    buy_ok = np.isfinite(fo1) & ~np.vstack([upo[1:], np.zeros((1, N), bool)])
    Y = {}
    for hh in HS:
        y = np.clip(shift(o, -(1 + hh)) / fo1 - 1, -0.8, 3.0)
        y[~(U & buy_ok)] = np.nan
        Y[hh] = y
    ind = pd.read_parquet(Path(LOC) / "stocks.parquet").set_index("code").industry
    codes = {k: i for i, k in enumerate(sorted(ind.dropna().unique()))}
    ind_id = np.array([codes.get(ind.get(s), len(codes)) for s in syms], dtype=np.int16)   # 没有行业的（2024 年后上市）单独一组
    CACHE.mkdir(exist_ok=True)
    np.save(CACHE / "dates.npy", dates)
    np.save(CACHE / "syms.npy", syms)
    np.save(CACHE / "ind.npy", ind_id)
    vals = {"open": o, "high": h, "low": l, "close": c, "amt": amt, "to": to, "vwap": vwap, "size": size,
            "y_1": Y[1], "y_5": Y[5], "y_20": Y[20]}
    for k, v in vals.items():
        np.save(CACHE / f"{k}.npy", np.where(np.isfinite(v), v, np.nan).astype(np.float32))
    for k, v in (("U", U), ("buy_ok", buy_ok), ("upo", upo), ("dno", dno), ("upc", upc), ("uph", uph)):
        np.save(CACHE / f"{k}.npy", v.astype(bool))
    return T, N


class Panel:
    """按需读缓存；p.close 是 T×N float64；p.sm("close") 是按股票排的一维数组（py-alpha-lib 用）。"""

    def __init__(self):
        if not (CACHE / "y_20.npy").exists():
            build()
        self.dates = np.load(CACHE / "dates.npy", allow_pickle=True)
        self.syms = np.load(CACHE / "syms.npy", allow_pickle=True)
        self.ind = np.load(CACHE / "ind.npy").astype(np.int64)
        self.T, self.N = len(self.dates), len(self.syms)
        self._c = {}
        self.is_rows = (self.dates >= START) & (self.dates <= IS_END)
        self.oos_rows = self.dates >= OOS_START
        self.years = np.array([d[:4] for d in self.dates])

    def __getattr__(self, k):
        if k.startswith("_") or k not in ARR + BOOL:
            raise AttributeError(k)
        if k not in self._c:
            a = np.load(CACHE / f"{k}.npy")
            self._c[k] = a if a.dtype == bool else a.astype(np.float64)
        return self._c[k]

    def y(self, h):
        return getattr(self, f"y_{h}")

    def drop(self, *ks):
        for k in ks:
            self._c.pop(k, None)
            self._c.pop(f"sm_{k}", None)

    def sm(self, k):
        key = f"sm_{k}"
        if key not in self._c:
            self._c[key] = np.ascontiguousarray(getattr(self, k).T).ravel()
        return self._c[key]

    def from_sm(self, flat):
        return np.ascontiguousarray(np.asarray(flat, dtype=np.float64).reshape(self.N, self.T).T)

    def to_sm(self, a):
        return np.ascontiguousarray(a.T).ravel()

    def bench(self):
        """股票池等权指数（收盘、开盘），给需要“大盘”的 Alpha191 因子用。"""
        if "bench" not in self._c:
            c, o, U = self.close, self.open, self.U
            pc = shift(c, 1)
            r = np.where(U, np.clip(c / pc - 1, -0.3, 0.3), np.nan)
            on = np.where(U, np.clip(o / pc - 1, -0.3, 0.3), np.nan)
            rc = np.nan_to_num(np.nanmean(r, axis=1))
            ro = np.nan_to_num(np.nanmean(on, axis=1))
            bc = 1000 * np.cumprod(1 + rc)
            bo = np.r_[1000, bc[:-1]] * (1 + ro)
            self._c["bench"] = (bc, bo)
        return self._c["bench"]
