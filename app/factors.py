"""因子分（2026-12-20 起；研究见 docs/strategy.md 4.37–4.39，模型见 app/models/fx_model.json）。

每天收盘后给全市场打一个分（0–100%，股票池内的百分位），分越低，之后几天越容易跑输。先只标注、不拦截任何账户的买入。
- 数据：同花顺全市场日K数据包（最近 10 个交易日增量；本地没有或落后太多时下全量 10 年包，只留最近 330 个交易日）
  + 复权事件包；当天数据包还没出来时，用腾讯收盘行情补当天，第二天数据包出来后覆盖。
  存在 data/fx/（Parquet，不进主库、不备份，随时能从数据包重建）。
- 复权：窗口里的除权除息事件，按除权前一天的不复权收盘算除权参考价 (P − 每股分红 + 配股比例 × 配股价) / (1 + 送转比例 + 配股比例)，
  之前的价格乘这个比例（前复权）；窗口外的事件只是整体缩放，因子对价格整体缩放不敏感（研究里核对过）。
- 换手率 = 成交量 ÷ 现在的流通股本（腾讯行情）。成交额用数据包里的 turnover（元）。
- 股票池：非 ST、非北交所、至少 121 根日K、当天有成交。
- 打分：49 个因子各自在股票池里排名 → 等权合成（按样本内方向）和 LightGBM（2016–2020 训练），都换成股票池内百分位。
  页面上的“因子分”用 LightGBM 的；≤ 20% 标“偏弱”（研究里最低 20% 之后平均跑输）。
- 跟踪：三个量化账户每天的买入，记下买入前一个交易日的因子分（fx_tag），之后算 5 日 / 10 日涨跌，比较偏弱的和其他的。
"""
import datetime as dt
import json
import logging
import threading
import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import config, db, hithink, market

log = logging.getLogger(__name__)
MODEL = Path(__file__).parent / "models"
KEEP = 330
LOOK = 300
AGE = 120
LOW = 0.2
ACCOUNTS = {"quant": ("q_trade", "热点主线"), "dbl": ("dbl_trade", "双涨停"), "bvol": ("bv_trade", "底部放量")}

SCHEMA = """
CREATE TABLE IF NOT EXISTS fx_score (           -- 因子分（股票池内百分位 0–1）：ew 等权合成、lgb LightGBM
  date TEXT NOT NULL, symbol TEXT NOT NULL, ew REAL, lgb REAL, PRIMARY KEY (date, symbol)
);
CREATE TABLE IF NOT EXISTS fx_tag (             -- 量化账户的买入当时的因子分（用买入前一个交易日的分）
  account TEXT NOT NULL, symbol TEXT NOT NULL, date TEXT NOT NULL, name TEXT NOT NULL DEFAULT '',
  ref_date TEXT, ew REAL, lgb REAL, price REAL, PRIMARY KEY (account, symbol, date)
);
"""
state = {"running": False, "step": "", "error": None, "started": None, "finished": None, "last": None}
_lock = threading.Lock()


def init():
    with db.tx() as cx:
        cx.executescript(SCHEMA)


def fx_dir():
    return Path(config.S.db_path).parent / "fx"


def _f(name):
    return fx_dir() / name


# ---------------- 数据 ----------------
def _read_dump(path, since=None):
    """读数据包（流式过滤，免得 10 年全量一次进内存）。返回 symbol, date, open, high, low, close, vol, amt。"""
    import pyarrow.dataset as ds
    cols = ["thscode", "date_ms", "open_price", "high_price", "low_price", "close_price", "volume", "turnover"]
    d = ds.dataset(str(path), format="parquet")
    flt = None
    if since:
        ms = int(pd.Timestamp(since, tz="Asia/Shanghai").timestamp() * 1000)
        flt = ds.field("date_ms") >= ms
    parts = [b.to_pandas() for b in d.scanner(columns=cols, filter=flt, batch_size=200_000).to_batches() if b.num_rows]
    if not parts:
        return pd.DataFrame(columns=["symbol", "date", "open", "high", "low", "close", "vol", "amt"])
    df = pd.concat(parts, ignore_index=True)
    df["date"] = pd.to_datetime(df.date_ms, unit="ms", utc=True).dt.tz_convert("Asia/Shanghai").dt.strftime("%Y-%m-%d")
    df = df.rename(columns={"thscode": "symbol", "open_price": "open", "high_price": "high", "low_price": "low",
                            "close_price": "close", "volume": "vol", "turnover": "amt"})
    df = df[df.symbol.str.match(r"^\d{6}\.(SH|SZ|BJ)$") & (df.close > 0)]
    return df[["symbol", "date", "open", "high", "low", "close", "vol", "amt"]].assign(src="ths")


def _names():
    return {r["symbol"]: r["name"] for r in db.q("SELECT symbol, name FROM instrument WHERE kind='stock'")}


def _tencent_today(T, names):
    """腾讯收盘行情：当天的日K（数据包还没出来时用）和全部股票现在的流通股本。"""
    from . import quotes
    syms = sorted(s for s in names if s.split(".")[-1] in ("SH", "SZ"))
    qs = quotes.get(syms)
    rows, fl = [], []
    for s, q in qs.items():
        if q.get("float_shares"):
            fl.append((s, q["float_shares"]))
        if q.get("halted") or not q.get("price") or not (q.get("time") or "").startswith(T):
            continue
        o, h, lo, c, a = q.get("open"), q.get("high"), q.get("low"), q["price"], q.get("amount")
        if not (o and h and lo and a):
            continue
        fs, to = q.get("float_shares"), q.get("turnover")
        vol = to / 100 * fs if (to and fs) else a / ((o + h + lo + c) / 4)
        rows.append((s, T, o, h, lo, c, vol, a, "tx"))
    return (pd.DataFrame(rows, columns=["symbol", "date", "open", "high", "low", "close", "vol", "amt", "src"]),
            pd.DataFrame(fl, columns=["symbol", "float_shares"]))


def refresh(T=None, full=False):
    """更新本地日K：同花顺数据包（增量或全量）+ 复权事件 + 腾讯补当天。返回摘要。"""
    T = str(T or market.today())
    fx_dir().mkdir(parents=True, exist_ok=True)
    old = pd.read_parquet(_f("bars.parquet")) if _f("bars.parquet").exists() else None
    if old is not None and len(old):
        last = dt.date.fromisoformat(str(old.date.max()))
        lag = sum(1 for k in range(1, (dt.date.fromisoformat(T) - last).days + 1)
                  if market.is_trading_day(last + dt.timedelta(days=k)))
        full = full or lag > 7                          # 10 日包只保留 3 天重叠：落后 7 个交易日以上就下全量
    else:
        full = True
    out = {"full": full}
    new = []
    if hithink.configured():
        kind = "daily-k" if full else "daily-k-10d"
        state["step"] = f"下载同花顺{'全量' if full else '近 10 日'}日K"
        p, size = hithink.dump(kind, _f(f"{kind}.parquet"))
        since = str(dt.date.fromisoformat(T) - dt.timedelta(days=int(KEEP * 1.6))) if full else None
        new.append(_read_dump(p, since))
        p.unlink(missing_ok=True)
        out["ths_rows"], out["ths_last"] = len(new[-1]), (new[-1].date.max() if len(new[-1]) else None)
        state["step"] = "下载复权事件"
        try:
            pa, _ = hithink.dump("adjustment-factors", _f("adj-dl.parquet"))
            adj = pd.read_parquet(pa)
            adj["ex_date"] = pd.to_datetime(adj.ex_date_ms, unit="ms", utc=True).dt.tz_convert("Asia/Shanghai").dt.strftime("%Y-%m-%d")
            adj = adj.rename(columns={"thscode": "symbol"})[["symbol", "ex_date", "dividend_per_share", "per_share_bonus", "allotment_ratio", "allotment_price"]]
            adj.to_parquet(_f("adj.parquet"), index=False)
            pa.unlink(missing_ok=True)
            out["adj_events"] = len(adj)
        except hithink.HithinkError as e:
            out["adj_error"] = str(e)
    elif old is None:
        raise hithink.HithinkError("没有配置同花顺 API Key，也没有本地日K")
    state["step"] = "腾讯补当天、取流通股本"
    names = _names()
    if market.is_trading_day(dt.date.fromisoformat(T)):
        tx, fl = _tencent_today(T, names)
        if len(fl):
            fl.to_parquet(_f("float.parquet"), index=False)
        have_today = any(len(n) and (n.date == T).any() for n in new)
        if len(tx) and not have_today:
            new.append(tx)
            out["tx_today"] = len(tx)
    bars = pd.concat(([old] if old is not None and not full else []) + new, ignore_index=True)
    bars = bars.drop_duplicates(["symbol", "date"], keep="last")
    keep = sorted(bars.date.unique())[-KEEP:]
    bars = bars[bars.date.isin(keep)].sort_values(["date", "symbol"]).reset_index(drop=True)
    bars.to_parquet(_f("bars.parquet"), index=False)
    out.update(rows=len(bars), days=len(keep), first=keep[0] if keep else None, last=keep[-1] if keep else None,
               symbols=int(bars.symbol.nunique()))
    return out


# ---------------- 面板 ----------------
def _limit_pct(sym, name):
    if "ST" in (name or "").upper():
        return 0.05
    if sym[:3] in ("300", "301", "688", "689"):
        return 0.2
    if sym.endswith(".BJ"):
        return 0.3
    return 0.1


class FxPanel:
    """factorlib 要的面板：T×N 数组 + 按股票排的一维视图（py-alpha-lib 用）。"""

    def __init__(self, upto=None):
        bars = pd.read_parquet(_f("bars.parquet"))
        alld = sorted(bars.date.unique())
        if upto:
            alld = [d for d in alld if d <= upto]
        dates = alld[-LOOK:]
        b = bars[bars.date.isin(dates)]
        self.dates = np.array(dates)
        self.syms = np.array(sorted(b.symbol.unique()))
        self.T, self.N = len(self.dates), len(self.syms)
        piv = {k: b.pivot(index="date", columns="symbol", values=k).reindex(index=dates, columns=self.syms).to_numpy(float)
               for k in ("open", "high", "low", "close", "vol", "amt")}
        names = _names()
        self.names = names
        c_raw = piv["close"]
        k = np.ones_like(c_raw)
        if _f("adj.parquet").exists():
            adj = pd.read_parquet(_f("adj.parquet"))
            adj = adj[(adj.ex_date > dates[0]) & (adj.ex_date <= dates[-1]) & adj.symbol.isin(set(self.syms))]
            col = {s: j for j, s in enumerate(self.syms)}
            for e in adj.itertuples():
                j = col[e.symbol]
                i = int(np.searchsorted(self.dates, e.ex_date))
                prev = c_raw[:i, j]
                prev = prev[np.isfinite(prev)]
                if not len(prev):
                    continue
                pc = prev[-1]
                d, bo, ar, ap = (np.nan_to_num(x) for x in (e.dividend_per_share, e.per_share_bonus, e.allotment_ratio, e.allotment_price))
                pex = (pc - d + ar * ap) / (1 + bo + ar)
                r = pex / pc
                if 0.2 < r < 1.0001:
                    k[:i, j] *= r
        self.k = k
        self.raw_close = c_raw
        self.open, self.high, self.low, self.close = (piv[x] * k for x in ("open", "high", "low", "close"))
        self.amt = np.where(piv["amt"] > 0, piv["amt"], np.nan)
        fl = pd.read_parquet(_f("float.parquet")).set_index("symbol").float_shares if _f("float.parquet").exists() else pd.Series(dtype=float)
        fs = fl.reindex(self.syms).to_numpy(float)
        self.to = np.where(piv["vol"] > 0, piv["vol"] / fs[None, :] * 100, np.nan)
        self.vwap = (self.open + self.high + self.low + self.close) / 4
        pc = np.vstack([np.full((1, self.N), np.nan), self.close[:-1]])
        lim = np.array([_limit_pct(s, names.get(s)) for s in self.syms])
        self.upc = np.nan_to_num(self.close / pc - 1) >= lim[None, :] - 0.003
        self.uph = np.nan_to_num(self.high / pc - 1) >= lim[None, :] - 0.003
        cnt = bars[bars.date <= dates[-1]].groupby("symbol").date.apply(lambda s: np.searchsorted(np.sort(s.to_numpy()), self.dates, side="right"))
        age = np.vstack([cnt.get(s, np.zeros(self.T, int)) for s in self.syms]).T
        st = np.array(["ST" in (names.get(s) or "").upper() or "退" in (names.get(s) or "") for s in self.syms])
        bj = np.array([s.endswith(".BJ") or s[:1] in ("4", "8") for s in self.syms])
        traded = np.isfinite(self.close) & np.isfinite(self.open) & np.isfinite(self.amt)
        self.U = traded & ~st[None, :] & ~bj[None, :] & (age > AGE)
        self.size = np.full((self.T, self.N), np.nan)
        self._sm = {}

    def sm(self, k):
        if k not in self._sm:
            self._sm[k] = np.ascontiguousarray(getattr(self, k).T).ravel()
        return self._sm[k]

    def from_sm(self, flat):
        return np.ascontiguousarray(np.asarray(flat, dtype=np.float64).reshape(self.N, self.T).T)

    def to_sm(self, a):
        return np.ascontiguousarray(a.T).ravel()

    def bench(self):
        pc = np.vstack([np.full((1, self.N), np.nan), self.close[:-1]])
        r = np.where(self.U, np.clip(self.close / pc - 1, -0.3, 0.3), np.nan)
        on = np.where(self.U, np.clip(self.open / pc - 1, -0.3, 0.3), np.nan)
        bc = 1000 * np.cumprod(1 + np.nan_to_num(np.nanmean(r, axis=1)))
        bo = np.r_[1000, bc[:-1]] * (1 + np.nan_to_num(np.nanmean(on, axis=1)))
        return bc, bo


# ---------------- 打分 ----------------
def _model():
    return json.loads((MODEL / "fx_model.json").read_text())


def _rank_u(P, x):
    import alpha
    x = np.where(P.U & np.isfinite(x), x, np.nan)
    alpha.set_ctx(groups=P.N, flags=0)
    r = P.from_sm(alpha.CC_RANK(P.to_sm(x)))
    r[~np.isfinite(x)] = np.nan
    return r


def compute(P, rows):
    """返回 rows（行号）那些天的 (等权, LightGBM) 百分位，形状 (len(rows), N)。"""
    import lightgbm as lgb
    from . import factorlib
    cfg = _model()
    feats, signs = cfg["features"], cfg["signs"]
    fac = {k: fn for k, _, _, fn in factorlib.all_factors() if k in feats}
    R = {}
    try:
        for k in feats:
            R[k] = _rank_u(P, fac[k](P))[rows]
    finally:
        factorlib._CTX.clear()
        factorlib.Ctx._seq.clear()
    U = P.U[rows]
    s = np.zeros(U.shape)
    n = np.zeros(U.shape)
    for k in feats:
        x = (R[k] - 0.5) * signs[k]
        s += np.where(np.isfinite(x), x, 0)
        n += np.isfinite(x)
    s[(n < len(feats) / 2) | ~U] = np.nan
    ew = pd.DataFrame(s).rank(axis=1, pct=True).to_numpy()
    X = np.stack([R[k] for k in feats], axis=-1)          # (rows, N, F)
    m = U & np.isfinite(s)
    pred = np.full(U.shape, np.nan)
    if m.any():
        bst = lgb.Booster(model_file=str(MODEL / "fx_lgb.txt"))
        pred[m] = bst.predict(X[m].astype(np.float32))
    lg = pd.DataFrame(pred).rank(axis=1, pct=True).to_numpy()
    return ew, lg


def score(dates=None, P=None):
    """给指定日期（默认本地最新一天）打分，存 fx_score。返回打了几只。"""
    init()
    P = P or FxPanel()
    want = dates or [P.dates[-1]]
    rows = [i for i, d in enumerate(P.dates) if d in set(want)]
    if not rows:
        return 0
    ew, lg = compute(P, rows)
    out = []
    for r, i in enumerate(rows):
        for j in np.where(np.isfinite(lg[r]))[0]:
            out.append((P.dates[i], P.syms[j], round(float(ew[r, j]), 4), round(float(lg[r, j]), 4)))
    with db.tx() as cx:
        cx.executemany("INSERT OR REPLACE INTO fx_score(date,symbol,ew,lgb) VALUES(?,?,?,?)", out)
    return len(out)


# ---------------- 跟踪 ----------------
def tag(T, days=30):
    """把三个量化账户 days 天内的买入记下买入前一个交易日的因子分（已经记过的不动）。返回新记的条数。"""
    init()
    cut = str(dt.date.fromisoformat(T) - dt.timedelta(days=days))
    names = _names()
    n = 0
    for acc, (tbl, _) in ACCOUNTS.items():
        try:
            buys = db.q(f"SELECT date, symbol, MIN(price) price FROM {tbl} WHERE side='buy' AND date>=? AND date<=? GROUP BY date, symbol", (cut, T))
        except Exception:       # noqa: BLE001 —— 账户还没建表
            continue
        for b in buys:
            if db.q1("SELECT 1 FROM fx_tag WHERE account=? AND symbol=? AND date=?", (acc, b["symbol"], b["date"])):
                continue
            ref = db.q1("SELECT MAX(date) d FROM fx_score WHERE date<?", (b["date"],))["d"]
            if not ref:
                continue
            s = db.q1("SELECT ew, lgb FROM fx_score WHERE date=? AND symbol=?", (ref, b["symbol"]))
            db.ex("INSERT OR IGNORE INTO fx_tag(account,symbol,date,name,ref_date,ew,lgb,price) VALUES(?,?,?,?,?,?,?,?)",
                  (acc, b["symbol"], b["date"], names.get(b["symbol"], b["symbol"][:6]), ref,
                   s["ew"] if s else None, s["lgb"] if s else None, b["price"]))
            n += 1
    return n


def track_all(P=None):
    """算每条跟踪记录买入后 5 / 10 个交易日的涨跌（复权收盘 ÷ 买入价）和同期股票池平均，存 fx/track.json。"""
    init()
    P = P or FxPanel()
    col = {s: j for j, s in enumerate(P.syms)}
    pos = {d: i for i, d in enumerate(P.dates)}
    pc = np.vstack([np.full((1, P.N), np.nan), P.close[:-1]])
    mret = np.nanmean(np.where(P.U, P.close / pc - 1, np.nan), axis=1)
    mcum = np.concatenate([[1.0], np.cumprod(1 + np.nan_to_num(mret))])
    out = {}
    for acc in ACCOUNTS:
        rows = []
        for t in db.q("SELECT * FROM fx_tag WHERE account=? ORDER BY date DESC, symbol", (acc,)):
            r = {k: t[k] for k in ("symbol", "name", "date", "ref_date", "ew", "lgb", "price")}
            r["low"] = t["lgb"] is not None and t["lgb"] <= LOW
            i, j = pos.get(t["date"]), col.get(t["symbol"])
            for h in (5, 10):
                r[f"r{h}"] = r[f"ex{h}"] = None
                if i is not None and j is not None and i + h < P.T and t["price"]:
                    c = P.close[i + h, j]
                    if np.isfinite(c):
                        r[f"r{h}"] = round(float(c / (t["price"] * P.k[i, j]) - 1), 4)
                        r[f"ex{h}"] = round(r[f"r{h}"] - float(mcum[i + h + 1] / mcum[i + 1] - 1), 4)
            rows.append(r)
        summ = {}
        for g, sel in (("偏弱", [x for x in rows if x["low"]]), ("其他", [x for x in rows if x["lgb"] is not None and not x["low"]])):
            d = {"n": len(sel)}
            for h in (5, 10):
                v = [x[f"r{h}"] for x in sel if x[f"r{h}"] is not None]
                e = [x[f"ex{h}"] for x in sel if x[f"ex{h}"] is not None]
                d[f"n{h}"], d[f"r{h}"], d[f"ex{h}"] = len(v), (float(np.mean(v)) if v else None), (float(np.mean(e)) if e else None)
            summ[g] = d
        out[acc] = {"rows": rows, "summary": summ}
    (_f("track.json")).write_text(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "accounts": out}, ensure_ascii=False))
    return out


# ---------------- 入口 ----------------
def daily(T=None, full=False, back=1):
    """15:35 市场任务调用：更新日K → 打分（最新 back 天）→ 记账户买入 → 跟踪。"""
    with _lock:
        init()
        T = str(T or market.today())
        state.update(running=True, error=None, started=time.strftime("%Y-%m-%d %H:%M:%S"))
        try:
            r = refresh(T, full=full)
            state["step"] = "算因子、打分"
            P = FxPanel()
            n = score(list(P.dates[-back:]), P)
            state["step"] = "记账户买入、跟踪"
            last_td = dt.date.fromisoformat(T)
            while not market.is_trading_day(last_td):
                last_td -= dt.timedelta(days=1)
            r.update(scored=n, score_date=str(P.dates[-1]), tagged=tag(T), stale=str(P.dates[-1]) < str(last_td))
            track_all(P)
            cut = P.dates[max(0, P.T - 120)]
            db.ex("DELETE FROM fx_score WHERE date<?", (str(cut),))
            state["last"] = r
            return r
        except Exception as e:
            state["error"] = f"{type(e).__name__}: {e}"[:200]
            raise
        finally:
            state.update(running=False, step="", finished=time.strftime("%Y-%m-%d %H:%M:%S"))


def rebuild_async():
    """管理员：重下全量日K、给最近 20 个交易日打分（后台跑，几分钟）。"""
    if state["running"]:
        return False

    def run():
        try:
            daily(full=True, back=20)
        except Exception:       # noqa: BLE001
            log.exception("因子分重建失败")
    threading.Thread(target=run, daemon=True).start()
    return True


def check(symbol, lmt=120):
    """管理员核对复权：本地（同花顺不复权 + 复权事件）算出的前复权收盘，和腾讯前复权收盘比（都按最后一天归一）。"""
    import pyarrow.dataset as ds
    from . import quant
    b = ds.dataset(str(_f("bars.parquet"))).to_table(filter=ds.field("symbol") == symbol, columns=["date", "close"]).to_pandas()
    b = b.sort_values("date").tail(lmt).reset_index(drop=True)
    if b.empty:
        return {"symbol": symbol, "rows": []}
    k = np.ones(len(b))
    ev = []
    if _f("adj.parquet").exists():
        adj = pd.read_parquet(_f("adj.parquet"))
        for e in adj[(adj.symbol == symbol) & (adj.ex_date > b.date.iloc[0]) & (adj.ex_date <= b.date.iloc[-1])].itertuples():
            i = int(np.searchsorted(b.date.to_numpy(), e.ex_date))
            pc = b.close.iloc[i - 1]
            d, bo, ar, ap = (float(np.nan_to_num(x)) for x in (e.dividend_per_share, e.per_share_bonus, e.allotment_ratio, e.allotment_price))
            r = (pc - d + ar * ap) / (1 + bo + ar) / pc
            ev.append({"ex_date": e.ex_date, "dividend": d, "bonus": bo, "allot": ar, "allot_px": ap, "ratio": round(r, 6)})
            if 0.2 < r < 1.0001:
                k[:i] *= r
    adj_c = b.close.to_numpy() * k
    tx = {d: c for d, _, c, _, _, _, _ in quant._tx_kline(quant._secid(symbol), 1, lmt + 5)}
    rows = []
    for d, raw, a in zip(b.date, b.close, adj_c):
        rows.append({"date": d, "raw": raw, "ours": round(a / adj_c[-1], 6), "tencent": round(tx[d] / tx[b.date.iloc[-1]], 6) if d in tx and b.date.iloc[-1] in tx else None})
    diffs = [abs(r["ours"] - r["tencent"]) for r in rows if r["tencent"] is not None]
    return {"symbol": symbol, "events": ev, "max_diff": max(diffs) if diffs else None, "n": len(diffs), "rows": rows[-5:] + rows[:3]}


def bonus_events(limit=20):
    """管理员：本地窗口里有送转 / 配股的复权事件（核对口径用）。"""
    if not _f("adj.parquet").exists() or not _f("bars.parquet").exists():
        return []
    import pyarrow.parquet as pq
    dates = pq.read_table(_f("bars.parquet"), columns=["date"]).column("date").to_pandas()
    adj = pd.read_parquet(_f("adj.parquet"))
    adj = adj[(adj.ex_date > dates.min()) & (adj.ex_date <= dates.max()) & ((adj.per_share_bonus.fillna(0) > 0) | (adj.allotment_ratio.fillna(0) > 0))]
    return adj.sort_values("ex_date", ascending=False).head(limit).to_dict("records")


# ---------------- 读 ----------------
def latest(symbols):
    """{symbol: {"date", "ew", "lgb", "low"}}，用最新一天的分。"""
    syms = [s for s in dict.fromkeys(symbols) if s]
    if not syms:
        return {}
    try:
        d = db.q1("SELECT MAX(date) d FROM fx_score")["d"]
    except Exception:       # noqa: BLE001
        return {}
    if not d:
        return {}
    out = {}
    for i in range(0, len(syms), 500):
        part = syms[i:i + 500]
        for r in db.q(f"SELECT symbol, ew, lgb FROM fx_score WHERE date=? AND symbol IN ({','.join('?' * len(part))})", (d, *part)):
            out[r["symbol"]] = {"date": d, "ew": r["ew"], "lgb": r["lgb"], "low": r["lgb"] is not None and r["lgb"] <= LOW}
    return out


def attach(rows, key="symbol"):
    """给一组字典加上 fx 字段（页面显示用）。"""
    fx = latest([r.get(key) for r in rows])
    for r in rows:
        r["fx"] = fx.get(r.get(key))
    return rows


def track(account):
    p = _f("track.json")
    if not p.exists():
        return {"at": None, "rows": [], "summary": {}}
    js = json.loads(p.read_text())
    a = js["accounts"].get(account) or {"rows": [], "summary": {}}
    return {"at": js["at"], **a, "low": LOW}


def status():
    init()
    d = db.q1("SELECT MAX(date) d, COUNT(DISTINCT date) n FROM fx_score")
    bars = None
    if _f("bars.parquet").exists():
        try:
            import pyarrow.parquet as pq
            md = pq.ParquetFile(_f("bars.parquet")).metadata
            bars = {"rows": md.num_rows}
        except Exception:       # noqa: BLE001
            pass
    return {"configured": hithink.configured(), "score_date": d["d"], "score_days": d["n"], "bars": bars,
            "state": dict(state), "model": {k: v for k, v in _model().items() if k in ("version", "train", "rounds")},
            "n_features": len(_model()["features"])}
