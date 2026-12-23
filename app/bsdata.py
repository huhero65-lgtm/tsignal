"""BaoStock 5 分钟历史线（2026-12-21 起，研究日内做T用；用户同意接入，免费公开数据，不用账号）。

腾讯分钟线只给最近 320 根，攒到现在只有 20 来天，回测样本太少。BaoStock 能给 A 股多年的 5 分钟线（不复权，量是股），
这里下自选 + 持仓 + 一批中证 500 成分股过去一年左右的 5 分钟线，存 data/b5/{symbol}.parquet——不进主库（主库每天备份，放不下）。
回测时 intraday.stored(symbol, "b5") 读这里；前半段定规则、后半段检验。
"""
import datetime as dt
import json
import logging
import threading
import time
from pathlib import Path

from . import config, market, store

log = logging.getLogger("tsignal.bsdata")
state = {"running": False, "phase": "", "done": 0, "total": 0, "rows": 0, "errors": [], "started": None, "finished": None, "msg": ""}
_lock = threading.Lock()


def folder(name="b5"):
    """b5 = 一年数据（2026-12-21 下的）；b5h = 多年数据（2026-12-23 起，app/b5hist.py 下，研究日内模型跨行情用）。"""
    d = Path(config.S.db_path).parent / name
    d.mkdir(parents=True, exist_ok=True)
    return d


def code_of(symbol):
    c, ex = symbol.split(".")
    return f"{ex.lower()}.{c}"


def symbol_of(code):
    ex, c = code.split(".")
    return f"{c}.{ex.upper()}"


def parse_rows(raw):
    """BaoStock 一行：date, time(YYYYMMDDHHMMSSsss), open, high, low, close, volume, amount → dict（时间 = 这根K线结束的时刻）。"""
    out = []
    for r in raw:
        d, t, o, h, lo, c, v, a = r[:8]
        try:
            if min(float(o), float(h), float(lo), float(c)) <= 0:     # 停牌 / 缺数据的K线价格是 0
                continue
        except ValueError:
            continue
        out.append({"dt": f"{d} {t[8:10]}:{t[10:12]}", "open": float(o), "high": float(h), "low": float(lo), "close": float(c),
                    "vol": float(v or 0), "amt": float(a or 0)})
    return out


def fetch(bs, symbol, start, end):
    rs = bs.query_history_k_data_plus(code_of(symbol), "date,time,open,high,low,close,volume,amount",
                                      start_date=start, end_date=end, frequency="5", adjustflag="3")
    if rs.error_code != "0":
        raise RuntimeError(f"{rs.error_code} {rs.error_msg}")
    raw = []
    while rs.next():
        raw.append(rs.get_row_data())
    return parse_rows(raw)


def save(symbol, rows, name="b5"):
    import pandas as pd
    if not rows:
        return 0
    pd.DataFrame(rows).to_parquet(folder(name) / f"{symbol}.parquet", index=False)
    return len(rows)


def load(symbol, name="b5"):
    import pandas as pd
    p = folder(name) / f"{symbol}.parquet"
    if not p.exists():
        return []
    df = pd.read_parquet(p)
    df = df[(df.open > 0) & (df.high > 0) & (df.low > 0) & (df.close > 0)]
    return [{"dt": r.dt, "open": r.open, "high": r.high, "low": r.low, "close": r.close, "vol": r.vol}
            for r in df.itertuples(index=False)]


def symbols(name="b5"):
    return sorted(p.stem for p in folder(name).glob("*.parquet"))


def zz500_sample(bs, n):
    """中证 500 成分股里均匀抽 n 只（按代码排序后等间隔取，结果固定）。"""
    rs = bs.query_zz500_stocks()
    codes = []
    while rs.error_code == "0" and rs.next():
        codes.append(rs.get_row_data()[1])
    codes = sorted(codes)
    if not codes or n <= 0:
        return []
    step = max(1, len(codes) // n)
    return [symbol_of(c) for c in codes[::step][:n]]


def download(days=370, extra=100, bs=None, sleep=time.sleep, only=None):
    """下自选 + 持仓（store.universe）+ 中证 500 抽 extra 只，过去 days 天的 5 分钟线。在后台线程里跑，进度在 state。"""
    if bs is None:
        import baostock as bs      # noqa: PLC0415
    with _lock:
        state.update(running=True, phase="登录", done=0, total=0, rows=0, errors=[], started=market.now().isoformat(timespec="seconds"),
                     finished=None, msg="")
    try:
        lg = bs.login()
        if lg.error_code != "0":
            raise RuntimeError(f"BaoStock 登录失败：{lg.error_msg}")
        syms = list(only) if only else list(dict.fromkeys(store.universe() + zz500_sample(bs, extra)))
        end = str(market.today())
        start = str(market.today() - dt.timedelta(days=days))
        state.update(phase="下载", total=len(syms))
        for s in syms:
            try:
                n = save(s, fetch(bs, s, start, end))
                state["rows"] += n
            except Exception as e:      # noqa: BLE001
                state["errors"].append(f"{s}：{type(e).__name__} {e}"[:120])
            state["done"] += 1
            sleep(0.05)
        state["msg"] = f"{state['done'] - len(state['errors'])} 只，{state['rows']} 根 5 分钟K（{start} ~ {end}）"
    except Exception as e:      # noqa: BLE001
        log.exception("BaoStock 下载失败")
        state["msg"] = f"失败：{type(e).__name__} {e}"[:200]
    finally:
        try:
            bs.logout()
        except Exception:      # noqa: BLE001
            pass
        state.update(running=False, phase="完成", finished=market.now().isoformat(timespec="seconds"))
    return dict(state)


def start_download(days=370, extra=100, only=None):
    if state["running"]:
        return {"ok": False, "msg": "已经在下载了"}
    threading.Thread(target=download, kwargs={"days": days, "extra": extra, "only": only}, daemon=True).start()
    return {"ok": True, "msg": "开始下载"}


# ---------------- 用 BaoStock 一年数据回测（后台跑，结果存 data/b5/backtest.json） ----------------
bt_state = {"running": False, "msg": "", "started": None, "finished": None}


def run_backtest(variants=None):
    from . import intraday
    bt_state.update(running=True, msg="回测中", started=market.now().isoformat(timespec="seconds"), finished=None)
    try:
        syms = symbols()
        keys = variants or [k for k in intraday.VARIANTS if not (intraday.VARIANTS[k][1] or {}).get("_freq")]
        res = intraday.backtest(syms, variants=keys, freq="b5")
        out = {k: {"summary": v["summary"], "by_month": _by_month(v["rows"])} for k, v in res.items()}
        out["_meta"] = {"symbols": len(syms), "at": market.now().isoformat(timespec="seconds")}
        (folder() / "backtest.json").write_text(json.dumps(out, ensure_ascii=False))
        bt_state["msg"] = f"完成：{len(syms)} 只、{len(keys)} 个版本"
    except Exception as e:      # noqa: BLE001
        log.exception("BaoStock 回测失败")
        bt_state["msg"] = f"失败：{type(e).__name__} {e}"[:200]
    finally:
        bt_state.update(running=False, finished=market.now().isoformat(timespec="seconds"))


def _by_month(rows, t_share=1 / 3):
    m = {}
    for r in rows:
        g = m.setdefault(r["day"][:7], {"rounds": 0, "pnl": 0.0, "wins": 0})
        g["rounds"] += r["rounds"]; g["pnl"] += r["pnl_t"]; g["wins"] += r["wins"]
    return [{"month": k, "rounds": g["rounds"], "avg_round": g["pnl"] / g["rounds"] if g["rounds"] else None,
             "win_rate": g["wins"] / g["rounds"] if g["rounds"] else None} for k, g in sorted(m.items())]


def start_backtest():
    if bt_state["running"]:
        return {"ok": False, "msg": "已经在回测了"}
    threading.Thread(target=run_backtest, daemon=True).start()
    return {"ok": True, "msg": "开始回测（一年数据，大约十几分钟）"}


def backtest_result():
    p = folder() / "backtest.json"
    return {"state": bt_state, "result": json.loads(p.read_text()) if p.exists() else None}
