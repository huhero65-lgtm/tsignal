"""页面用的 JSON 接口（前缀 /api，需登录）。普通用户只能看到自己的自选。"""
import csv
import io
import json
import logging
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

import indicators as ind
from indicators import INDICATORS

from . import auth, board, config, datasource, db, evaluate, instruments, jobs, market, params, push, quotes, store
from .signals import DIRECTION_NAMES, REASON_NAMES, STATE_NAMES

log = logging.getLogger("tsignal.api")
r = APIRouter(prefix="/api")
MAX_WATCH = 200


# ---------------- 鉴权 ----------------
def current_user(request: Request):
    u = auth.user_from_token(request.cookies.get(auth.COOKIE))
    if not u:
        raise HTTPException(401, "请先登录")
    return u


def admin_user(u=Depends(current_user)):
    if u["role"] != "admin":
        raise HTTPException(403, "只有管理员可以操作")
    return u


class LoginIn(BaseModel):
    username: str
    password: str
    remember: bool = True


@r.post("/auth/login")
def login(body: LoginIn, response: Response):
    token, u, err = auth.login(body.username, body.password, body.remember)
    if err:
        raise HTTPException(401, err)
    response.set_cookie(auth.COOKIE, token, httponly=True, samesite="lax", secure=config.S.cookie_secure,
                        max_age=(30 if body.remember else 7) * 86400, path="/")
    return {"user": auth.public(u)}


@r.post("/auth/logout")
def logout(request: Request, response: Response):
    auth.logout(request.cookies.get(auth.COOKIE))
    response.delete_cookie(auth.COOKIE, path="/")
    return {"ok": True}


@r.get("/me")
def me(u=Depends(current_user)):
    return {"user": auth.public(u), "watch_count": db.q1("SELECT COUNT(*) n FROM watchlist WHERE user_id=?",
                                                          (u["id"],))["n"]}


class MeIn(BaseModel):
    display_name: str | None = None
    wecom_at: str | None = None
    mention_on: bool | None = None
    crm_user_id: str | None = None


@r.put("/me")
def update_me(body: MeIn, u=Depends(current_user)):
    f = {}
    if body.display_name is not None:
        if not body.display_name.strip() or len(body.display_name) > 20:
            raise HTTPException(400, "显示名 1–20 个字")
        f["display_name"] = body.display_name.strip()
    if body.wecom_at is not None:
        if len(body.wecom_at) > 64:
            raise HTTPException(400, "企业微信 ID 太长")
        f["wecom_at"] = body.wecom_at.strip()
    if body.mention_on is not None:
        f["mention_on"] = int(body.mention_on)
    if body.crm_user_id is not None:
        f["crm_user_id"] = body.crm_user_id.strip()[:64]
    if f:
        db.ex(f"UPDATE users SET {','.join(k + '=?' for k in f)} WHERE id=?", (*f.values(), u["id"]))
    return {"user": auth.public(db.q1("SELECT * FROM users WHERE id=?", (u["id"],)))}


class PwIn(BaseModel):
    old: str
    new: str


@r.post("/me/password")
def change_password(body: PwIn, request: Request, response: Response, u=Depends(current_user)):
    if not auth.check_pw(body.old, u["pw_hash"]):
        raise HTTPException(400, "原密码不对")
    try:
        auth.validate_new_password(body.new)
    except ValueError as e:
        raise HTTPException(400, str(e))
    db.ex("UPDATE users SET pw_hash=?, must_change_pw=0 WHERE id=?", (auth.hash_pw(body.new), u["id"]))
    keep = request.cookies.get(auth.COOKIE)
    db.ex("DELETE FROM sessions WHERE user_id=? AND token_hash!=?", (u["id"], auth._th(keep or "")))
    return {"ok": True}


# ---------------- 公用 ----------------
def _watch_symbols(u):
    return [x["symbol"] for x in db.q("SELECT symbol FROM watchlist WHERE user_id=? ORDER BY added_at", (u["id"],))]


def _hold_symbols(u):
    return [x["symbol"] for x in db.q("SELECT symbol FROM holding WHERE user_id=? ORDER BY added_at", (u["id"],))]


def _my_symbols(u):
    """自选 + 持仓（信号、推送、竞价等“我的股票”都按这个范围）。"""
    w = _watch_symbols(u)
    return w + [s for s in _hold_symbols(u) if s not in set(w)]


def _can_see(u, symbol):
    return u["role"] == "admin" or bool(db.q1("SELECT 1 FROM watchlist WHERE user_id=? AND symbol=? UNION SELECT 1 FROM holding WHERE user_id=? AND symbol=?",
                                              (u["id"], symbol, u["id"], symbol))) or symbol in store.quant_symbols()


@r.post("/admin/quant/ensure-bars")
def quant_ensure_bars(u=Depends(admin_user)):
    """量化三个模拟账户的持仓股：没补过日K的现在补（同加自选：日K、信号回放、历史评估）。"""
    return jobs.ensure_quant_data()


def _quote(symbol):
    rows = db.q("SELECT date,close FROM bars WHERE symbol=? ORDER BY date DESC LIMIT 2", (symbol,))
    if not rows:
        return {"close": None, "chg": None, "date": None}
    chg = rows[0]["close"] / rows[1]["close"] - 1 if len(rows) > 1 else None
    return {"close": rows[0]["close"], "chg": chg, "date": rows[0]["date"]}


def _latest_scores(symbol, basis="close"):
    d = db.q1("SELECT MAX(date) d FROM score WHERE symbol=? AND basis=?", (symbol, basis))["d"]
    if not d:
        return None, {}
    rows = db.q("SELECT indicator,score,label,triggers FROM score WHERE symbol=? AND date=? AND basis=?",
                (symbol, d, basis))
    return d, {x["indicator"]: {"score": x["score"], "label": x["label"], "triggers": json.loads(x["triggers"] or "[]")}
               for x in rows}


def _track_view(t, symbol):
    """一个指标当前的做T状态。state: idle 空闲 | short 正T 等待买回 | long 反T 等待卖出。
    pnl_pct：按现价估算这一轮到目前的价差（正数表示有利，正T 跌了有利、反T 涨了有利）。"""
    if not t or t["state"] not in ("short", "long"):
        return {"state": "idle", "state_name": STATE_NAMES["idle"]}
    q = _quote(symbol)
    d = t["state"]
    v = {"state": d, "state_name": STATE_NAMES[d], "direction": d, "direction_name": DIRECTION_NAMES[d],
         "open_date": t["sell_date"], "base": t["base"], "tp_price": t["tp_price"], "sl_price": t["sl_price"],
         "days_used": t["days_used"], "max_days": t["max_days"],
         "days_left": (t["max_days"] - t["days_used"]) if t["max_days"] is not None else None,
         "close": q["close"], "pending_open": t["base"] is None,
         "since_pct": (q["close"] / t["base"] - 1) if t["base"] and q["close"] else None}
    if v["since_pct"] is not None:
        v["pnl_pct"] = -v["since_pct"] if d == "short" else v["since_pct"]
    return v


def _flags(symbol):
    st = db.q1("SELECT * FROM stocks WHERE symbol=?", (symbol,)) or {}
    return {"unverified": market.unverified_reason(symbol, st.get("list_date")),
            "status": store.stock_status(symbol)}


def _sig_out(s):
    d = dict(s)
    d["name"] = store.name_of(s["symbol"])
    d["title"] = params.signal_name(s["indicator"], s["side"])
    d["short"] = params.short(s["indicator"])
    d["reason_name"] = REASON_NAMES.get(s["reason"], "")
    d["direction_name"] = DIRECTION_NAMES.get(s.get("direction") or "short", "")
    d["role_name"] = "开仓" if (s.get("role") or "open") == "open" else "平仓"
    d["triggers"] = json.loads(s.get("triggers") or "[]")
    return d


# ---------------- 自选 ----------------
@r.get("/overview")
def overview(u=Depends(current_user)):
    syms = _my_symbols(u)
    date = str(store.expected_date())
    # 顶部统计只算会推送的指标（主指标），日期为最近一个有收盘数据的交易日（收盘前是上一交易日）
    ks = params.push_indicators() or [params.main_indicator()]
    cnt = {"sell": 0, "buy": 0, "tracking": 0, "other": 0}
    if syms and ks:
        ph, pk = ",".join("?" * len(syms)), ",".join("?" * len(ks))
        for x in db.q(f"SELECT side, COUNT(*) n FROM signal WHERE date=? AND symbol IN ({ph}) AND indicator IN ({pk}) "
                      "GROUP BY side", (date, *syms, *ks)):
            cnt[x["side"]] = x["n"]
        others = [k for k in params.enabled_indicators() if k not in ks]      # 只展示、不推送的指标，另计
        if others:
            po = ",".join("?" * len(others))
            cnt["other"] = db.q1(f"SELECT COUNT(*) n FROM signal WHERE date=? AND symbol IN ({ph}) AND indicator IN ({po})",
                                 (date, *syms, *others))["n"]
        cnt["tracking"] = db.q1(f"SELECT COUNT(DISTINCT symbol) n FROM track WHERE state IN ('short','long') AND symbol IN ({ph}) "
                                f"AND indicator IN ({pk})", (*syms, *ks))["n"]
    run = db.q1("SELECT * FROM run WHERE task IN ('close','rescore') ORDER BY id DESC LIMIT 1")
    est = db.q1("SELECT * FROM run WHERE task='intraday' AND date=? ORDER BY id DESC LIMIT 1", (str(market.today()),))
    pushed = push.already_sent(date, "close")
    # 14:30 估算：今天盘中预警跑过、今天的收盘算分还没完成时，顶部改看“按 14:30 价格收盘会出的信号”
    today = str(market.today())
    est_view = None
    close_done = db.q1("SELECT 1 x FROM run WHERE task IN ('close','rescore') AND date=? AND status='ok' LIMIT 1", (today,))
    if est and not close_done and syms and ks:
        rows = db.q(f"SELECT * FROM est_signal WHERE date=? AND symbol IN ({ph}) AND indicator IN ({pk}) ORDER BY side DESC, symbol",
                    (today, *syms, *ks))
        est_view = {"date": today, "time": (est["started"] or "")[11:16],
                    "counts": {"sell": sum(1 for x in rows if x["side"] == "sell"), "buy": sum(1 for x in rows if x["side"] == "buy")},
                    "items": [{"symbol": x["symbol"], "name": store.name_of(x["symbol"]), "indicator": x["indicator"],
                               "short": params.short(x["indicator"]), "side": x["side"], "role": x["role"],
                               "direction_name": DIRECTION_NAMES.get(x["direction"], ""),
                               "reason_name": REASON_NAMES.get(x["reason"], "") if x["reason"] else "",
                               "score": x["score"], "price": x["price"]} for x in rows]}
    return {"est": est_view, "date": date, "today": str(market.today()), "trading_day": market.is_trading_day(market.today()),
            "counts": cnt, "close_run": run, "intraday_run": est, "pushed": bool(pushed),
            "params_differ": params.differs_from_backtest(), "main": params.main_indicator(),
            "enabled": params.enabled_indicators(), "counted": ks, "short": {k: params.short(k) for k in INDICATORS}}


@r.get("/watchlist")
def watchlist(u=Depends(current_user)):
    rows = db.q("SELECT * FROM watchlist WHERE user_id=? ORDER BY added_at", (u["id"],))
    held = set(_hold_symbols(u))
    out = _stock_rows(u, [dict(w, held=w["symbol"] in held) for w in rows])
    return {"rows": out["rows"], "date": out["date"], "main": params.main_indicator(), "enabled": out["enabled"], "rl_on": out["rl_on"]}


def _stock_rows(u, rows):
    """自选、持仓共用：每只股票的现价、各指标分数、信号跟踪、今日信号。rows 里的其余字段原样带上。"""
    ks = params.enabled_indicators()
    today = str(market.today())
    date = str(store.expected_date())
    out = []
    for w in rows:
        s = w["symbol"]
        sd, scores = _latest_scores(s)
        _, est = _latest_scores(s, "est")
        est_date = db.q1("SELECT MAX(date) d FROM score WHERE symbol=? AND basis='est'", (s,))["d"]
        tracks = {t["indicator"]: _track_view(t, s) for t in db.q("SELECT * FROM track WHERE symbol=?", (s,))}
        sigs = [_sig_out(x) for x in db.q("SELECT * FROM signal WHERE symbol=? AND date=?", (s, date))
                if x["indicator"] in ks]
        extra = {k: v for k, v in w.items() if k not in ("user_id", "symbol", "group_name")}
        out.append({**extra, "symbol": s, "code": market.code_of(s), "name": store.name_of(s), "group": w.get("group_name", ""),
                    **_quote(s), "score_date": sd, "scores": scores,
                    "est": est if est_date == today else {}, "tracks": {k: tracks.get(k, {"state": "idle", "state_name": STATE_NAMES["idle"]}) for k in ks},
                    "today_signals": sigs, **_flags(s)})
    rl_on = u["role"] == "admin"                  # TRS 股票限制名单只给管理员看
    if rl_on:
        from . import restricted
        lk = restricted.lookup([w["symbol"] for w in out])
        for w in out:
            w["rl"] = lk.get(w["symbol"])
    return {"rows": instruments.fill_abbr(out), "date": date, "enabled": ks, "rl_on": rl_on}


# ---------------- 我的持仓（2026-12-21 起，手动维护，和自选分开） ----------------
MAX_HOLD = 60
T_SHARE = 1 / 3          # 做T仓位不超过持仓的三分之一


def t_cap(symbol, shares):
    """可做T的股数：持仓的三分之一，按 100 股取整（科创板最少 200 股、之后 1 股递增，这里也按 100 股取整，保守）。"""
    if not shares or shares <= 0:
        return 0
    return int(shares * T_SHARE // 100 * 100)


@r.get("/holdings")
def holdings(u=Depends(current_user)):
    rows = db.q("SELECT * FROM holding WHERE user_id=? ORDER BY added_at", (u["id"],))
    watch = set(_watch_symbols(u))
    out = _stock_rows(u, [dict(h, in_watch=h["symbol"] in watch, t_cap=t_cap(h["symbol"], h["shares"])) for h in rows])
    return {"rows": out["rows"], "date": out["date"], "main": params.main_indicator(), "enabled": out["enabled"], "rl_on": out["rl_on"],
            "t_share": T_SHARE}


class HoldIn(BaseModel):
    code: str = ""
    shares: float = 0
    cost: float | None = None
    note: str = ""


def _hold_check(body):
    if body.shares is None or body.shares < 0 or body.shares > 1e10:
        raise HTTPException(400, "持仓股数不对")
    if body.cost is not None and (body.cost < 0 or body.cost > 1e6):
        raise HTTPException(400, "成本价不对")


@r.post("/holdings")
def add_holding(body: HoldIn, u=Depends(current_user)):
    sym = market.to_symbol(body.code)
    if not sym:
        raise HTTPException(400, "代码格式不对，例如 600519 或 600519.SH")
    _hold_check(body)
    if db.q1("SELECT 1 FROM holding WHERE user_id=? AND symbol=?", (u["id"], sym)):
        raise HTTPException(409, "已在你的持仓中")
    if db.q1("SELECT COUNT(*) n FROM holding WHERE user_id=?", (u["id"],))["n"] >= MAX_HOLD:
        raise HTTPException(400, f"持仓最多 {MAX_HOLD} 只")
    try:
        jobs.ensure_data(sym)
    except datasource.SourceError as e:
        raise HTTPException(502, f"补齐日K失败：{e}")
    if not db.q1("SELECT 1 FROM bars WHERE symbol=? LIMIT 1", (sym,)):
        raise HTTPException(404, "没有取到这只股票的日K，请检查代码")
    db.ex("INSERT INTO holding(user_id,symbol,shares,cost,note) VALUES(?,?,?,?,?)",
          (u["id"], sym, body.shares, body.cost, body.note.strip()[:60]))
    return {"symbol": sym, "name": store.name_of(sym), "t_cap": t_cap(sym, body.shares)}


@r.put("/holdings/{symbol}")
def edit_holding(symbol: str, body: HoldIn, u=Depends(current_user)):
    _hold_check(body)
    n = db.ex("UPDATE holding SET shares=?, cost=?, note=?, updated_at=datetime('now','localtime') WHERE user_id=? AND symbol=?",
              (body.shares, body.cost, body.note.strip()[:60], u["id"], symbol)).rowcount
    if not n:
        raise HTTPException(404, "持仓里没有这只股票")
    return {"ok": True, "t_cap": t_cap(symbol, body.shares)}


@r.get("/holdings/intraday")
def holding_intraday(symbol: str, freq: str = "m1", u=Depends(current_user)):
    """持仓票当天分钟K（1 / 5 分钟）+ 做T提示（按 5 分钟K，只用走完的K线）。"""
    from . import intraday
    h = db.q1("SELECT * FROM holding WHERE user_id=? AND symbol=?", (u["id"], symbol))
    if not h and u["role"] != "admin" and symbol not in _my_symbols(u):
        raise HTTPException(404, "自选和持仓里没有这只股票")
    if freq not in intraday.FREQS:
        raise HTTPException(400, "freq 只能是 line（分时）、m1、m5、m15、m30、m60")
    try:
        out = intraday.view(symbol, freq, t_cap=t_cap(symbol, h["shares"]) if h else 0, quote=quotes.get([symbol]).get(symbol))
    except Exception as e:      # noqa: BLE001
        raise HTTPException(502, f"分钟K取不到：{type(e).__name__}")
    out["name"] = store.name_of(symbol)
    try:
        from . import tscore
        out["strength"] = tscore.live(symbol)
    except Exception as e:      # noqa: BLE001
        out["strength"] = {"ok": False, "msg": f"强弱分没算出来：{type(e).__name__}"}
    try:
        from . import vp5
        out["vp"] = vp5.compute(symbol)
    except Exception as e:      # noqa: BLE001
        out["vp"] = {"ok": False, "msg": f"量价分没算出来：{type(e).__name__}"}
    try:
        from . import topdiv
        out["topdiv"] = topdiv.compute(symbol, freq)
    except Exception as e:      # noqa: BLE001
        out["topdiv"] = {"ok": False, "msg": f"顶背离没算出来：{type(e).__name__}"}
    try:
        from . import voltop
        q = quotes.get([symbol]).get(symbol) or {}
        last = (intraday.fetch(symbol, "m5") or [{"dt": ""}])[-1]["dt"][:10]
        out["voltop"] = voltop.compute(symbol, freq, q.get("prev_close") if str(q.get("time") or "")[:10] == last else None)
    except Exception as e:      # noqa: BLE001
        out["voltop"] = {"ok": False, "events": [], "msg": f"放量见顶没算出来：{type(e).__name__}"}
    try:
        out["market"] = intraday.market_line(freq, out.get("days") or [])
    except Exception as e:      # noqa: BLE001
        out["market"] = {"ok": False, "msg": f"大盘线取不到：{type(e).__name__}"}
    return out


@r.get("/orders/plan")
def orders_plan(u=Depends(current_user)):
    """自选 + 持仓里，日K做T（缠论）当天的预信号清单：11:00 / 14:30 两场 + 收盘有没有确认。"""
    from . import orders
    p = orders.plan(_my_symbols(u))
    from . import cgrade
    H = orders.history([x["symbol"] for x in p["rows"]]) if p["rows"] else {}
    GR = cgrade.of(p["date"])
    for x in p["rows"]:
        x["stock"] = store.name_of(x["symbol"])
        last = list(x["slots"].values())[-1] if x["slots"] else x.get("close")
        x["hist"] = H.get((x["symbol"], {"正T": "short", "反T": "long"}.get(x["direction"]))) if x["role"] == "open" else None
        x["grade"] = GR.get((x["symbol"], x["side"])) if x["role"] == "open" else None
        x["round"] = orders.round_now(x["symbol"], last) if x["role"] == "close" else None
    L = orders.ledger(_my_symbols(u))
    p["ledger"] = {k: L.get(k) for k in ("start", "A", "B", "open", "Ao", "Bo")}
    p["ledger"]["grade"] = cgrade.track(L["rounds"])
    return p


@r.get("/orders/ledger")
def orders_ledger(u=Depends(current_user)):
    """模拟记账：14:30 预信号当天做，和收盘确认次日开盘做对比。"""
    from . import orders
    L = orders.ledger(_my_symbols(u))
    for x in L["rounds"]:
        x["stock"] = store.name_of(x["symbol"]); x["direction"] = DIRECTION_NAMES.get(x["direction"], "")
    return L


@r.get("/holdings/tstatus")
def holding_tstatus(u=Depends(current_user)):
    """持仓页每行的做T状态（今天的提示、没还原的那一笔、不做的原因），盘中页面每 30 秒取一次。"""
    from . import talerts, tscore
    syms = _hold_symbols(u)
    st = talerts.status(syms)
    for s in syms:
        try:
            v = tscore.live(s)
            st.setdefault(s, {})["strength"] = {k: v.get(k) for k in ("latest", "refs", "trend_note", "msg", "marks")}
        except Exception as e:      # noqa: BLE001
            st.setdefault(s, {})["strength"] = {"msg": type(e).__name__}
    sent = {(r["symbol"], r["t"], r["kind"]): r["pushed_at"] for r in db.q("SELECT symbol, t, kind, pushed_at FROM t_alert WHERE date=?", (str(market.today()),))}
    for s, v in st.items():
        for x in v.get("hints", []):
            x["pushed_at"] = sent.get((s, x["t"], x["kind"]))
    return {"rows": st, "now": market.now().isoformat(timespec="seconds"), "live": quotes.session_open()}


@r.get("/holdings/trial")
def holding_trial(u=Depends(current_user)):
    """做T提示试运行成绩：全部自选 + 持仓，以及我的持仓（只算 2026-12-22 起）。"""
    from . import intraday
    return {"all": intraday.forward_stats(), "mine": intraday.forward_stats(_hold_symbols(u))}


@r.post("/admin/b5/download")
def b5_download(days: int = 370, extra: int = 100, missing: int = 0, u=Depends(admin_user)):
    """BaoStock 5 分钟历史线：自选 + 持仓 + 中证 500 抽 extra 只，过去 days 天（后台下载）。missing=1 只补自选 / 持仓里还没下的。"""
    from . import bsdata
    only = None
    if missing:
        have = set(bsdata.symbols())
        only = [s for s in store.universe() if s not in have]
        if not only:
            return {"ok": True, "msg": "自选 / 持仓都已经有了"}
    return bsdata.start_download(max(30, min(days, 800)), max(0, min(extra, 500)), only)


@r.get("/admin/b5/status")
def b5_status(u=Depends(admin_user)):
    from . import bsdata
    return {"download": bsdata.state, "files": len(bsdata.symbols()), "backtest": bsdata.bt_state}


@r.post("/admin/b5/backtest")
def b5_backtest(u=Depends(admin_user)):
    from . import bsdata
    return bsdata.start_backtest()


@r.get("/admin/b5/backtest")
def b5_backtest_result(u=Depends(admin_user)):
    from . import bsdata
    return bsdata.backtest_result()


@r.get("/holdings/backtest")
def holding_backtest(u=Depends(current_user)):
    """一年回测成绩（BaoStock 5 分钟线，只给汇总）：持仓页“试运行成绩”下面显示。"""
    from . import bsdata, intraday
    res = bsdata.backtest_result().get("result") or {}
    out = []
    for k, v in res.items():
        if k == "_meta":
            continue
        s, months = v["summary"], v.get("by_month") or []
        out.append({"key": k, "label": intraday.VARIANTS.get(k, (None, None, k))[2], "live": k == "v2_F5",
                    "stock_days": s["stock_days"], "rounds": s["rounds"], "per_day": s["rounds"] / s["stock_days"] if s["stock_days"] else None,
                    "win_rate": s["win_rate"], "avg_round": s["avg_round"], "avg_day_total": s["avg_day_total"],
                    "halves": [{"name": h["name"], "avg_round": h["avg_round"]} for h in s.get("halves") or []],
                    "months_pos": sum(1 for m in months if (m["avg_round"] or 0) > 0), "months": len(months)})
    out.sort(key=lambda x: -(x["avg_round"] if x["avg_round"] is not None else -9))
    return {"meta": res.get("_meta"), "rows": out}


@r.post("/admin/tresearch")
def tresearch_start(u=Depends(admin_user)):
    """买卖点优化（一年 5 分钟线，前半年挑、后半年检验；后台跑）。"""
    from . import tresearch
    return tresearch.start()


@r.get("/admin/tresearch")
def tresearch_result(full: int = 0, u=Depends(admin_user)):
    from . import tresearch
    out = tresearch.result()
    if out.get("result") and not full:
        out["result"] = {k: v for k, v in out["result"].items() if k != "rows"}
    return out


@r.post("/admin/tresearch2")
def tresearch2_start(u=Depends(admin_user)):
    """日内做T新方向：按开盘预判震荡 / 单边日、每只票分开定做法、开盘区间突破（一年数据，前半年定、后半年验）。"""
    from . import tresearch
    return tresearch.start2()


@r.get("/admin/tresearch2")
def tresearch2_result(u=Depends(admin_user)):
    from . import tresearch
    return tresearch.result2()


@r.post("/admin/tmodel")
def tmodel_start(version: str = "v1", u=Depends(admin_user)):
    """盘中高抛低吸评分模型：一年 5 分钟线算特征、前半年训练、后半年检验（后台跑）。"""
    from . import tmodel
    return tmodel.start(version)


@r.get("/admin/tmodel")
def tmodel_result(version: str = "v1", u=Depends(admin_user)):
    from . import tmodel
    return tmodel.result(version)


@r.post("/admin/tresearch3")
def tresearch3_start(u=Depends(admin_user)):
    """MACD 金叉死叉（5 分钟、加大周期定方向、高位死叉 / 低位金叉）和交叉滞后（一年数据）。"""
    from . import tresearch
    return tresearch.start3()


@r.get("/admin/tresearch3")
def tresearch3_result(u=Depends(admin_user)):
    from . import tresearch
    return tresearch.result3()


@r.post("/admin/tresearch4")
def tresearch4_start(u=Depends(admin_user)):
    """高抛 / 低吸参考线：预测当天振幅、碰线时按偏离和量能分组看回头 / 突破（一年数据）。"""
    from . import tresearch
    return tresearch.start4()


@r.get("/admin/tresearch4")
def tresearch4_result(u=Depends(admin_user)):
    from . import tresearch
    return tresearch.result4()


@r.post("/admin/tresearch10")
def tresearch10_start(u=Depends(admin_user)):
    """分时顶、底分开分析（不偷看的对照），低优先级子进程。"""
    from . import tresearch10
    return tresearch10.start()


@r.get("/admin/tresearch10")
def tresearch10_result(u=Depends(admin_user)):
    from . import tresearch10
    return tresearch10.status()


@r.post("/admin/tresearch11")
def tresearch11_start(u=Depends(admin_user)):
    """分时顶、底分开分析（不偷看的对照），低优先级子进程。"""
    from . import tresearch11
    return tresearch11.start()


@r.get("/admin/tresearch11")
def tresearch11_result(u=Depends(admin_user)):
    from . import tresearch11
    return tresearch11.status()


@r.post("/admin/tresearch12")
def tresearch12_start(u=Depends(admin_user)):
    """分时顶、底分开分析（不偷看的对照），低优先级子进程。"""
    from . import tresearch12
    return tresearch12.start()


@r.get("/admin/tresearch12")
def tresearch12_result(u=Depends(admin_user)):
    from . import tresearch12
    return tresearch12.status()


@r.post("/admin/tresearch13")
def tresearch13_start(u=Depends(admin_user)):
    """分时顶、底分开分析（不偷看的对照），低优先级子进程。"""
    from . import tresearch13
    return tresearch13.start()


@r.get("/admin/tresearch13")
def tresearch13_result(u=Depends(admin_user)):
    from . import tresearch13
    return tresearch13.status()


@r.post("/admin/tresearch14")
def tresearch14_start(u=Depends(admin_user)):
    """分时顶、底分开分析（不偷看的对照），低优先级子进程。"""
    from . import tresearch14
    return tresearch14.start()


@r.get("/admin/tresearch14")
def tresearch14_result(u=Depends(admin_user)):
    from . import tresearch14
    return tresearch14.status()


@r.post("/admin/tresearch15")
def tresearch15_start(u=Depends(admin_user)):
    """分时顶、底分开分析（不偷看的对照），低优先级子进程。"""
    from . import tresearch15
    return tresearch15.start()


@r.get("/admin/tresearch15")
def tresearch15_result(u=Depends(admin_user)):
    from . import tresearch15
    return tresearch15.status()


@r.post("/admin/tresearch16")
def tresearch16_start(u=Depends(admin_user)):
    """分时顶、底分开分析（不偷看的对照），低优先级子进程。"""
    from . import tresearch16
    return tresearch16.start()


@r.get("/admin/tresearch16")
def tresearch16_result(u=Depends(admin_user)):
    from . import tresearch16
    return tresearch16.status()


@r.post("/admin/tresearch9")
def tresearch9_start(src: str = "b5h", u=Depends(admin_user)):
    """分时顶背离（价格新高 MACD 没新高 + 死叉 / 金叉失败）事先定好规则的检验，低优先级子进程。src = b5h / b5 / m1。"""
    from . import tresearch9
    if src not in ("b5", "b5h", "m1"):
        raise HTTPException(400, "src 只能是 b5 / b5h / m1")
    return tresearch9.start(src)


@r.get("/admin/tresearch9")
def tresearch9_result(src: str = "b5h", u=Depends(admin_user)):
    from . import tresearch9
    return tresearch9.status(src)


@r.post("/admin/tresearch8")
def tresearch8_start(src: str = "b5", u=Depends(admin_user)):
    """每天先判断今天先买还是先卖、10:00 固定开仓（事先定好规则），低优先级子进程。src=b5h 用多年数据。"""
    from . import tresearch8
    if src not in ("b5", "b5h"):
        raise HTTPException(400, "src 只能是 b5 / b5h")
    return tresearch8.start(src)


@r.get("/admin/tresearch8")
def tresearch8_result(src: str = "b5", u=Depends(admin_user)):
    from . import tresearch8
    return tresearch8.status(src)


@r.get("/admin/b5h/probe")
def b5h_probe(u=Depends(admin_user)):
    """BaoStock 5 分钟K最早能取到哪年 + 磁盘剩余（多年数据下载前先看）。"""
    from . import b5hist
    return b5hist.probe()


@r.post("/admin/b5h/download")
def b5h_download(start: str = "2019-01-01", u=Depends(admin_user)):
    """给研究用的 125 只下多年 5 分钟K（低优先级子进程，存 data/b5h）。"""
    from . import b5hist
    try:
        return b5hist.start(start)
    except ValueError:
        raise HTTPException(400, "start 要是 YYYY-MM-DD")


@r.get("/admin/b5h/status")
def b5h_status(u=Depends(admin_user)):
    from . import b5hist
    return b5hist.status()


@r.post("/admin/tresearch7")
def tresearch7_start(src: str = "b5", u=Depends(admin_user)):
    """量价 v2 的方法用到 5 分钟K（日线模型原样 / 5 分钟重训），低优先级子进程；src=b5h 用多年数据重训。"""
    from . import tresearch7
    if src not in ("b5", "b5h"):
        raise HTTPException(400, "src 只能是 b5 / b5h")
    return tresearch7.start(src)


@r.get("/admin/tresearch7")
def tresearch7_result(src: str = "b5", u=Depends(admin_user)):
    from . import tresearch7
    return tresearch7.status(src)


@r.post("/admin/tresearch6")
def tresearch6_start(u=Depends(admin_user)):
    """固定的高抛 / 低吸线：几种画法比精度和挂单做T效果。"""
    from . import tresearch
    return tresearch.start6()


@r.get("/admin/tresearch6")
def tresearch6_result(u=Depends(admin_user)):
    from . import tresearch
    return tresearch.result6()


@r.post("/admin/tresearch5")
def tresearch5_start(u=Depends(admin_user)):
    """缠论分 / 背驰分用到 5 分钟K上做T（逆着做、顺着做；一年数据）。"""
    from . import tresearch
    return tresearch.start5()


@r.get("/admin/tresearch5")
def tresearch5_result(u=Depends(admin_user)):
    from . import tresearch
    return tresearch.result5()


@r.get("/admin/intraday/backtest")
def intraday_backtest(symbols: str = "", u=Depends(admin_user)):
    """用已存的 5 分钟K回测做T提示规则（默认全部自选 + 持仓）。"""
    from . import intraday
    syms = [market.to_symbol(x) for x in symbols.split(",") if x.strip()] if symbols else store.universe()
    return intraday.backtest([s for s in syms if s])


@r.get("/admin/intraday/cross")
def intraday_cross(symbols: str = "", u=Depends(admin_user)):
    """数据核对 + 单纯 KDJ / MACD 金叉死叉做T回测（1 / 5 分钟，先买后卖 / 先卖后买）。"""
    from . import intraday
    syms = [market.to_symbol(x) for x in symbols.split(",") if x.strip()] if symbols else store.universe()
    syms = [s for s in syms if s]
    return {"data": intraday.data_check(syms),
            "cross": [intraday.cross_backtest(syms, f, i, sd) for f in ("m5", "m1") for i in ("kdj", "macd") for sd in ("long", "short")]}


@r.get("/admin/intraday/events")
def intraday_events(symbols: str = "", u=Depends(admin_user)):
    """见顶分 / 见底分的事件研究：分数越高之后是不是越容易反转。"""
    from . import intraday
    syms = [market.to_symbol(x) for x in symbols.split(",") if x.strip()] if symbols else store.universe()
    return intraday.event_study([s for s in syms if s])


@r.delete("/holdings/{symbol}")
def del_holding(symbol: str, u=Depends(current_user)):
    db.ex("DELETE FROM holding WHERE user_id=? AND symbol=?", (u["id"], symbol))
    return {"ok": True}


class WatchIn(BaseModel):
    code: str
    group: str = ""


@r.post("/watchlist")
def add_watch(body: WatchIn, u=Depends(current_user)):
    sym = market.to_symbol(body.code)
    if not sym:
        raise HTTPException(400, "代码格式不对，例如 600519 或 600519.SH")
    if db.q1("SELECT 1 FROM watchlist WHERE user_id=? AND symbol=?", (u["id"], sym)):
        raise HTTPException(409, "已在你的自选中")
    if db.q1("SELECT COUNT(*) n FROM watchlist WHERE user_id=?", (u["id"],))["n"] >= MAX_WATCH:
        raise HTTPException(400, f"自选最多 {MAX_WATCH} 只")
    try:
        _ensure_group(u["id"], body.group.strip()[:20])
        jobs.add_stock(u["id"], sym, body.group.strip()[:20])
    except datasource.SourceError as e:
        raise HTTPException(502, f"补齐日K失败：{e}")
    if not db.q1("SELECT 1 FROM bars WHERE symbol=? LIMIT 1", (sym,)):
        db.ex("DELETE FROM watchlist WHERE user_id=? AND symbol=?", (u["id"], sym))
        raise HTTPException(404, "没有取到这只股票的日K，请检查代码")
    rl = None
    if u["role"] == "admin":
        from . import restricted
        rl = restricted.lookup([sym]).get(sym)
    return {"symbol": sym, "name": store.name_of(sym), "suitability": evaluate.suitability(sym), "rl": rl}


@r.delete("/watchlist/{symbol}")
def del_watch(symbol: str, u=Depends(current_user)):
    db.ex("DELETE FROM watchlist WHERE user_id=? AND symbol=?", (u["id"], symbol))
    return {"ok": True}


class GroupIn(BaseModel):
    group: str


MAX_GROUPS = 30


def _ensure_group(uid, name):
    """股票放进一个还不存在的分组时顺手建上（排在最后）。"""
    if name and not db.q1("SELECT 1 FROM watch_group WHERE user_id=? AND name=?", (uid, name)):
        n = db.q1("SELECT COALESCE(MAX(sort), 0) m FROM watch_group WHERE user_id=?", (uid,))["m"]
        db.ex("INSERT OR IGNORE INTO watch_group(user_id, name, sort) VALUES(?,?,?)", (uid, name, n + 1))


@r.put("/watchlist/{symbol}")
def set_group(symbol: str, body: GroupIn, u=Depends(current_user)):
    g = body.group.strip()[:20]
    if not db.q1("SELECT 1 FROM watchlist WHERE user_id=? AND symbol=?", (u["id"], symbol)):
        raise HTTPException(404, "不在你的自选里")
    _ensure_group(u["id"], g)
    db.ex("UPDATE watchlist SET group_name=? WHERE user_id=? AND symbol=?", (g, u["id"], symbol))
    return {"ok": True}


# ---------------- 自选分组（2026-12-23 用户：我的自选页面要能添加分组） ----------------
class GroupName(BaseModel):
    name: str


@r.get("/watch-groups")
def watch_groups(u=Depends(current_user)):
    """我的分组（按顺序）和每组几只；股票上写着、但分组表里没有的（老数据）也补进来。未分组单独给数。"""
    uid = u["id"]
    for x in db.q("SELECT DISTINCT group_name g FROM watchlist WHERE user_id=? AND group_name<>''", (uid,)):
        _ensure_group(uid, x["g"])
    cnt = {x["g"]: x["n"] for x in db.q("SELECT group_name g, COUNT(*) n FROM watchlist WHERE user_id=? GROUP BY group_name", (uid,))}
    groups = [{"name": x["name"], "count": cnt.get(x["name"], 0)}
              for x in db.q("SELECT name FROM watch_group WHERE user_id=? ORDER BY sort, created_at", (uid,))]
    return {"groups": groups, "ungrouped": cnt.get("", 0), "total": sum(cnt.values()), "max": MAX_GROUPS}


def _group_name(raw):
    name = (raw or "").strip()[:20]
    if not name:
        raise HTTPException(400, "分组名不能为空")
    if name in ("全部", "未分组", "__none__"):
        raise HTTPException(400, f"“{name}”是系统保留的名字，换一个")
    return name


@r.post("/watch-groups")
def add_watch_group(body: GroupName, u=Depends(current_user)):
    name = _group_name(body.name)
    if db.q1("SELECT 1 FROM watch_group WHERE user_id=? AND name=?", (u["id"], name)):
        raise HTTPException(409, "已经有这个分组了")
    if db.q1("SELECT COUNT(*) n FROM watch_group WHERE user_id=?", (u["id"],))["n"] >= MAX_GROUPS:
        raise HTTPException(400, f"分组最多 {MAX_GROUPS} 个")
    _ensure_group(u["id"], name)
    return {"ok": True, "name": name}


@r.put("/watch-groups/{name}")
def rename_watch_group(name: str, body: GroupName, u=Depends(current_user)):
    new = _group_name(body.name)
    uid = u["id"]
    if not db.q1("SELECT 1 FROM watch_group WHERE user_id=? AND name=?", (uid, name)):
        raise HTTPException(404, "没有这个分组")
    if new != name and db.q1("SELECT 1 FROM watch_group WHERE user_id=? AND name=?", (uid, new)):
        raise HTTPException(409, "已经有这个分组了")
    db.ex("UPDATE watch_group SET name=? WHERE user_id=? AND name=?", (new, uid, name))
    db.ex("UPDATE watchlist SET group_name=? WHERE user_id=? AND group_name=?", (new, uid, name))
    return {"ok": True, "name": new}


@r.delete("/watch-groups/{name}")
def del_watch_group(name: str, u=Depends(current_user)):
    """删分组：组里的股票不删，改成“未分组”。"""
    uid = u["id"]
    n = db.q1("SELECT COUNT(*) n FROM watchlist WHERE user_id=? AND group_name=?", (uid, name))["n"]
    db.ex("UPDATE watchlist SET group_name='' WHERE user_id=? AND group_name=?", (uid, name))
    db.ex("DELETE FROM watch_group WHERE user_id=? AND name=?", (uid, name))
    return {"ok": True, "moved": n}


class GroupOrder(BaseModel):
    names: list[str]


@r.put("/watch-groups")
def order_watch_groups(body: GroupOrder, u=Depends(current_user)):
    for i, nm in enumerate(body.names):
        db.ex("UPDATE watch_group SET sort=? WHERE user_id=? AND name=?", (i + 1, u["id"], nm))
    return {"ok": True}


@r.get("/quotes")
def live_quotes(symbols: str = "", u=Depends(current_user)):
    """实时现价（页面显示用）。不传 symbols 时取自己的全部自选；只能取自己能看的股票。"""
    mine = _my_symbols(u)
    want = [market.to_symbol(x) for x in symbols.split(",") if x.strip()] if symbols else mine
    want = [s for s in want if s and (s in mine or _can_see(u, s))][:300]
    return {"quotes": quotes.get(want), "live": quotes.session_open(), "now": market.now().isoformat(timespec="seconds")}


@r.get("/search")
def search(q: str, u=Depends(current_user)):
    q = q.strip()
    if not q:
        return {"results": []}
    loading = False
    if instruments.count():
        res = instruments.search(q, 12)
    elif isinstance(datasource.get(), datasource.TencentSource):
        instruments.refresh_in_background()                     # 列表还没下载好：先用腾讯联想
        loading = True
        res = instruments.smartbox(q, 12)
    else:
        try:
            res = datasource.get().search(q, 12)
        except datasource.SourceError as e:
            raise HTTPException(502, str(e))
    sym = market.to_symbol(q)
    if not res and sym and any(ch.isdigit() for ch in q):        # 列表里没有也允许直接按代码添加
        res = [{"symbol": sym, "code": sym[:6], "name": store.name_of(sym) or sym[:6], "abbr": "", "kind": "stock"}]
    mine, held = set(_watch_symbols(u)), set(_hold_symbols(u))
    for x in res:
        x["in_watchlist"] = x["symbol"] in mine
        x["in_holding"] = x["symbol"] in held
    return {"results": res, "loading": loading}


@r.get("/preview/{symbol}")
def preview(symbol: str, u=Depends(current_user)):
    """添加自选前的评估：已有数据直接用，否则补齐日K并回测。"""
    sym = market.to_symbol(symbol)
    if not sym:
        raise HTTPException(400, "代码格式不对")
    try:
        if not db.q1("SELECT 1 FROM bars WHERE symbol=? LIMIT 1", (sym,)):
            store.refresh(sym)
        if not db.q1("SELECT 1 FROM evaluation WHERE symbol=? LIMIT 1", (sym,)):
            evaluate.evaluate(sym)
    except datasource.SourceError as e:
        raise HTTPException(502, str(e))
    sd, scores = _latest_scores(sym)
    return {"symbol": sym, "name": store.name_of(sym), **_quote(sym), "scores": scores,
            "suitability": evaluate.suitability(sym), "flags": _flags(sym),
            "tracks": {t["indicator"]: _track_view(t, sym) for t in db.q("SELECT * FROM track WHERE symbol=?", (sym,))}}


# ---------------- 信号中心 ----------------
@r.get("/signals/today")
def signals_today(indicator: str = "", date: str = "", u=Depends(current_user)):
    syms = _my_symbols(u)
    asked = bool(date)
    date = date or str(store.expected_date())
    ks = [indicator] if indicator in INDICATORS else params.enabled_indicators()
    if not syms or not ks:
        return {"date": date, "sell": [], "buy": []}
    ph, pk = ",".join("?" * len(syms)), ",".join("?" * len(ks))
    # 14:30 盘中估算跑过、今天收盘确认还没完成：今日信号先显示 14:30 估算，收盘确认后换成正式信号
    today = str(market.today())
    est_run = db.q1("SELECT * FROM run WHERE task='intraday' AND date=? AND status='ok' ORDER BY id DESC LIMIT 1", (today,))
    close_done = db.q1("SELECT 1 x FROM run WHERE task IN ('close','rescore') AND date=? AND status='ok' LIMIT 1", (today,))
    if not asked and est_run and not close_done:
        return _est_signals(today, (est_run["started"] or "")[11:16], syms, ks)
    rows = db.q(f"SELECT * FROM signal WHERE date=? AND symbol IN ({ph}) AND indicator IN ({pk})", (date, *syms, *ks))
    order = {k: i for i, k in enumerate(params.enabled_indicators())}
    out = {"sell": [], "buy": []}
    allk = params.enabled_indicators()
    every = rows if set(ks) >= set(allk) else db.q(
        f"SELECT symbol, indicator, side FROM signal WHERE date=? AND symbol IN ({ph}) AND indicator IN ({','.join('?' * len(allk))})",
        (date, *syms, *allk))
    for s in sorted(rows, key=lambda x: (order.get(x["indicator"], 9), x["symbol"])):
        d = _sig_out(s)
        # 同一只股票同一天，别的指标给出相反方向（一个卖一个买）
        d["opposite"] = [params.short(x["indicator"]) for x in every
                         if x["symbol"] == s["symbol"] and x["side"] != s["side"] and x["indicator"] != s["indicator"]]
        if s.get("role") == "close":
            p = db.q1("SELECT * FROM signal WHERE symbol=? AND indicator=? AND pair_no=? AND role='open'",
                      (s["symbol"], s["indicator"], s["pair_no"]))
            d["pair"] = p
            d["est_spread"] = None
            if p and p["next_open"]:
                d["est_spread"] = ((p["next_open"] - s["close"]) / p["next_open"] if s.get("direction") == "short"
                                   else (s["close"] - p["next_open"]) / p["next_open"])
        else:
            # 同一只股票同一天其他指标是否也同方向开仓
            d["same_day"] = [params.short(x["indicator"]) for x in rows
                             if x["symbol"] == s["symbol"] and x["side"] == s["side"] and x.get("role") == "open"
                             and x["indicator"] != s["indicator"]]
        out[s["side"]].append(d)
    for side in out.values():
        instruments.fill_abbr(side)
    return {"date": date, **out}


def _est_signals(today, tm, syms, ks):
    """14:30 估算的信号，字段和正式信号一致（价格 = 14:30 现价，标 est）。"""
    ph, pk = ",".join("?" * len(syms)), ",".join("?" * len(ks))
    rows = db.q(f"SELECT * FROM est_signal WHERE date=? AND symbol IN ({ph}) AND indicator IN ({pk})", (today, *syms, *ks))
    allk = params.enabled_indicators()
    every = db.q(f"SELECT symbol, indicator, side, role FROM est_signal WHERE date=? AND symbol IN ({ph}) AND indicator IN ({','.join('?' * len(allk))})",
                 (today, *syms, *allk))
    order = {k: i for i, k in enumerate(allk)}
    out = {"sell": [], "buy": []}
    for x in sorted(rows, key=lambda r: (order.get(r["indicator"], 9), r["symbol"])):
        d = dict(x)
        d.update(name=store.name_of(x["symbol"]), title=params.signal_name(x["indicator"], x["side"]), short=params.short(x["indicator"]),
                 reason_name=REASON_NAMES.get(x["reason"] or "", ""), direction_name=DIRECTION_NAMES.get(x["direction"] or "short", ""),
                 role_name="开仓" if (x["role"] or "open") == "open" else "平仓", triggers=[], close=x["price"], est=True)
        d["opposite"] = [params.short(y["indicator"]) for y in every
                         if y["symbol"] == x["symbol"] and y["side"] != x["side"] and y["indicator"] != x["indicator"]]
        if x["role"] == "close":
            p = db.q1("SELECT * FROM signal WHERE symbol=? AND indicator=? AND role='open' ORDER BY date DESC LIMIT 1",
                      (x["symbol"], x["indicator"]))
            d["pair"] = p
            d["est_spread"] = None
            if p and p["next_open"] and x["price"]:
                d["est_spread"] = ((p["next_open"] - x["price"]) / p["next_open"] if x["direction"] == "short"
                                   else (x["price"] - p["next_open"]) / p["next_open"])
        else:
            d["same_day"] = [params.short(y["indicator"]) for y in every
                             if y["symbol"] == x["symbol"] and y["side"] == x["side"] and y["role"] == "open" and y["indicator"] != x["indicator"]]
        out[x["side"]].append(d)
    for side in out.values():
        instruments.fill_abbr(side)
    return {"date": today, "est": True, "est_time": tm, **out}


@r.get("/tracks")
def tracks(u=Depends(current_user)):
    syms = _my_symbols(u)
    ks = params.enabled_indicators()
    if not syms or not ks:
        return {"rows": []}
    ph, pk = ",".join("?" * len(syms)), ",".join("?" * len(ks))
    out = []
    for t in db.q(f"SELECT * FROM track WHERE state IN ('short','long') AND symbol IN ({ph}) AND indicator IN ({pk})",
                  (*syms, *ks)):
        v = _track_view(t, t["symbol"])
        v.update(symbol=t["symbol"], name=store.name_of(t["symbol"]), indicator=t["indicator"],
                 short=params.short(t["indicator"]))
        out.append(v)
    out.sort(key=lambda x: (x.get("days_left") if x.get("days_left") is not None else 999))
    return {"rows": instruments.fill_abbr(out)}


@r.get("/pairs")
def pair_history(start: str = "", end: str = "", code: str = "", indicator: str = "", reason: str = "",
                 q: str = "", format: str = "json", u=Depends(current_user)):
    syms = _my_symbols(u)
    if code:
        sym = market.to_symbol(code)
        syms = [s for s in syms if s == sym]
    rows = board.pairs(syms, start or None, indicator if indicator in INDICATORS else None, end or None)
    if reason == "tracking":
        rows = [x for x in rows if x["status"] != "done"]
    elif reason in REASON_NAMES:
        rows = [x for x in rows if x["reason"] == reason]
    for x in rows:
        x["name"] = store.name_of(x["symbol"])
        x["short"] = params.short(x["indicator"])
        x["reason_name"] = REASON_NAMES.get(x["reason"] or "", "跟踪中" if not x["close_date"] else "")
    instruments.fill_abbr(rows)
    if q:
        rows = [x for x in rows if instruments.matches(x, q)]
    if format == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["股票", "代码", "指标", "方向", "开仓信号日", "开仓价(次日开盘)", "平仓信号日", "平仓价(次日开盘)",
                    "平仓原因", "天数", "这一轮价差"])
        for x in rows:
            w.writerow([x["name"], x["symbol"], x["short"], x["direction_name"], x["open_date"], x["open_px"] or "",
                        x["close_date"] or "", x["close_px"] or "", x["reason_name"], x["days"],
                        f"{x['spread']:.4f}" if x["spread"] is not None else ""])
        return StreamingResponse(iter(["﻿" + buf.getvalue()]), media_type="text/csv",
                                 headers={"Content-Disposition": "attachment; filename=tsignal-pairs.csv"})
    return {"rows": rows}


@r.get("/suitability")
def suitability_all(u=Depends(current_user)):
    out = []
    for s in _my_symbols(u):
        e = evaluate.suitability(s)
        out.append({"symbol": s, "name": store.name_of(s), **e})
    return {"rows": instruments.fill_abbr(out), "main": params.main_indicator()}


# ---------------- 个股详情 ----------------
@r.get("/stocks/{symbol}")
def stock_detail(symbol: str, days: int = 250, u=Depends(current_user)):
    if not _can_see(u, symbol):
        raise HTTPException(404, "不在你的自选中")
    st = db.q1("SELECT * FROM stocks WHERE symbol=?", (symbol,))
    if not st:
        raise HTTPException(404, "没有这只股票的数据")
    bars = db.q("SELECT date,open,high,low,close,amount FROM bars WHERE symbol=? ORDER BY date DESC LIMIT ?",
                (symbol, max(60, min(days, 1000))))[::-1]
    d0 = bars[0]["date"] if bars else "9999"
    scores = {}
    for x in db.q("SELECT date,indicator,score FROM score WHERE symbol=? AND basis='close' AND date>=? ORDER BY date",
                  (symbol, d0)):
        scores.setdefault(x["indicator"], []).append([x["date"], x["score"]])
    sigs = [_sig_out(x) for x in db.q("SELECT * FROM signal WHERE symbol=? ORDER BY date", (symbol,))]
    tracks = {t["indicator"]: _track_view(t, symbol) for t in db.q("SELECT * FROM track WHERE symbol=?", (symbol,))}
    sd, latest = _latest_scores(symbol)
    evals = {x["indicator"]: x for x in db.q("SELECT * FROM evaluation WHERE symbol=?", (symbol,))}
    P = params.current()
    votes = [k for k, v in latest.items() if v["score"] is not None and v["score"] >= P["thresholds"][k][0] * 0.6]
    low = [k for k, v in latest.items() if v["score"] is not None and v["score"] <= P["thresholds"][k][1] * 0.6]
    return {"symbol": symbol, "name": store.name_of(symbol), **_quote(symbol), "bars": bars, "scores": scores,
            "signals": sigs, "tracks": tracks, "latest": latest, "score_date": sd, "evaluation": evals,
            "suitability": evaluate.suitability(symbol), "flags": _flags(symbol), "thresholds": P["thresholds"],
            "consensus": {"top": [params.short(k) for k in votes], "bottom": [params.short(k) for k in low],
                          "total": len(latest)},
            "names": {k: {"short": params.short(k), "full": params.full_name(k)} for k in INDICATORS},
            "main": params.main_indicator(), "enabled": params.enabled_indicators(), "chip": _safe_chip(symbol),
            "vp": _vp_view(symbol, d0)}


def _vp_view(symbol, since):
    """量价形态：K 线范围内出现过的（按日期倒序），带检验结论和历史统计。"""
    from indicators import VP_INFO
    rows = db.q("SELECT date, key FROM vp_flag WHERE symbol=? AND date>=? ORDER BY date DESC", (symbol, since))
    return {"items": [{"date": r["date"], "key": r["key"], **VP_INFO.get(r["key"], {"name": r["key"]})} for r in rows],
            "info": VP_INFO}


def _safe_chip(symbol):
    try:
        return _chip(symbol)
    except Exception:
        return None


def _chip(symbol):
    """当前筹码分布及特征。用全部历史日K，换手率 = 成交额 / 均价 / 当前流通股本（估算）。"""
    import numpy as np
    import pandas as pd
    from indicators.chip import chip_dist
    fs = store.float_shares(symbol, refresh=False)
    if not fs:
        return None
    b = pd.DataFrame(db.q("SELECT date,open,high,low,close,amount FROM bars WHERE symbol=? ORDER BY date", (symbol,)))
    if len(b) < 60:
        return None
    o, h, l, c = (b[k].to_numpy(np.float64) for k in ("open", "high", "low", "close"))
    avgp = (o + h + l + c) / 4
    turn = np.clip(b["amount"].to_numpy(np.float64) / avgp / fs, 0, 0.9)
    pc = np.r_[c[0], c[:-1]]
    tr = np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc)))
    atr = pd.Series(tr).ewm(alpha=1 / 14, adjust=False).mean().to_numpy()
    w, dev, conc, ab, be, grid, chips = chip_dist(h, l, c, avgp, turn, atr)
    s = chips.sum()
    if s <= 0:
        return None
    p = chips / s
    avg = float((grid * p).sum())
    # 只返回有筹码的价格区间，合并成 ≤ 80 格
    nz = np.nonzero(p > p.max() * 0.002)[0]
    i0, i1 = int(nz[0]), int(nz[-1]) + 1
    step = max(1, (i1 - i0 + 79) // 80)
    dist = [[round(float(grid[j:min(j + step, i1)].mean()), 3), round(float(p[j:min(j + step, i1)].sum()), 5)]
            for j in range(i0, i1, step)]
    f = lambda a: None if not np.isfinite(a[-1]) else round(float(a[-1]), 4)
    return {"date": b["date"].iloc[-1], "close": float(c[-1]), "avg_cost": round(avg, 3),
            "winner": f(w), "cost_dev": f(dev), "conc": f(conc), "above": f(ab), "below": f(be),
            "atr": round(float(atr[-1]), 3), "turnover": round(float(turn[-1]), 4),
            "float_shares": fs, "dist": dist}


@r.post("/stocks/{symbol}/evaluate")
def re_evaluate(symbol: str, u=Depends(current_user)):
    if not _can_see(u, symbol):
        raise HTTPException(404, "不在你的自选中")
    try:
        evaluate.evaluate(symbol)
    except datasource.SourceError as e:
        raise HTTPException(502, str(e))
    return {"suitability": evaluate.suitability(symbol)}


# ---------------- 排行榜 ----------------
@r.get("/leaderboard")
def leaderboard(period: str = "all", scope: str = "mine", group: str = "", u=Depends(current_user)):
    if period not in board.PERIODS:
        period = "all"
    if scope == "all":
        cached = db.get_cache(f"board:all:{period}")
        return cached or board.leaderboard(None, period)
    syms = _my_symbols(u)
    if group:
        syms = [x["symbol"] for x in db.q("SELECT symbol FROM watchlist WHERE user_id=? AND group_name=?",
                                          (u["id"], group))]
    return board.leaderboard(syms, period)


@r.get("/auction")
def auction_view(date: str | None = None, u=Depends(current_user)):
    """竞价抢筹：我的自选 + 全市场标记 + 事后结果统计。"""
    from . import auction
    return auction.view(_my_symbols(u), date)


@r.get("/auction/summary")
def auction_summary(u=Depends(current_user)):
    from . import auction
    return auction.summary(_my_symbols(u))


@r.get("/auction/quotes")
def auction_quotes(symbols: str = "", date: str | None = None, u=Depends(current_user)):
    """竞价抢筹页的实时现价：只取这天有竞价记录的股票（页面上能看到的），最多 200 只。"""
    from . import auction
    want = [market.to_symbol(x) for x in symbols.split(",") if x.strip()][:200]
    ok = auction.known_symbols(want, date)
    return {"quotes": quotes.get([s for s in want if s in ok]), "live": quotes.session_open(), "now": market.now().isoformat(timespec="seconds")}


@r.get("/auction/ticks")
def auction_ticks(symbol: str, date: str, u=Depends(current_user)):
    from . import auction
    return {"symbol": symbol, "date": date, "ticks": auction.ticks(symbol, date)}


@r.get("/perf/indicators")
def perf_indicators(scope: str = "mine", u=Depends(current_user)):
    """指标上线后（样本外）的表现 vs 上线前回测，同一批股票、同一套规则。"""
    from . import perf
    if scope == "all":
        return db.get_cache("perf:all") or perf.indicators(None)
    return perf.indicators(_my_symbols(u))


@r.get("/runs/today")
def runs_today(u=Depends(admin_user)):
    out = []
    for run in db.q("SELECT * FROM run WHERE date=? ORDER BY id DESC LIMIT 6", (str(market.today()),)):
        run["steps"] = db.q("SELECT step,status,note,ts FROM run_step WHERE run_id=? ORDER BY rowid", (run["id"],))
        out.append(run)
    last = db.q1("SELECT * FROM run WHERE task IN ('close','rescore') ORDER BY id DESC LIMIT 1")
    if last and (not out or last["id"] not in [x["id"] for x in out]):
        last["steps"] = db.q("SELECT step,status,note,ts FROM run_step WHERE run_id=? ORDER BY rowid", (last["id"],))
        out.append(last)
    return {"runs": out, "today": str(market.today()), "trading_day": market.is_trading_day(market.today()),
            "pushes": db.q("SELECT date,kind,status,retries,ts FROM push_log ORDER BY id DESC LIMIT 10")}


@r.post("/runs/rescore")
def rescore(u=Depends(admin_user)):
    running = db.q1("SELECT * FROM run WHERE status='running' AND task IN ('close','rescore') "
                    "AND started>=datetime('now','localtime','-2 hours')")
    if running:
        raise HTTPException(409, "收盘任务正在运行，请稍后")
    rid = jobs.run_close(manual=True)
    return {"run_id": rid, "run": db.q1("SELECT * FROM run WHERE id=?", (rid,))}


@r.post("/admin/recompute")
def recompute(u=Depends(admin_user)):
    """按当前规则和参数重算全部股票的分数、信号和做T状态，不推送（改规则或参数后立即刷新页面数据用）。"""
    ok, failed = [], []
    for s in store.universe():
        try:
            store.refresh(s)
            ok.append(s)
        except Exception as e:      # 单只失败不影响其他
            failed.append({"symbol": s, "error": f"{type(e).__name__}: {e}"[:120]})
    try:
        board.refresh_cache()
        from . import perf
        perf.refresh_cache()
    except Exception:
        pass
    return {"ok": len(ok), "failed": failed}


@r.get("/report")
def get_report(date: str = "", u=Depends(current_user)):
    """自选日报：当前用户自选股在某天（默认最新一天）的日报。"""
    from . import report
    ds = report.dates()
    d = date if date in ds else (ds[0] if ds else None)
    items = report.load(d, _my_symbols(u)) if d else []
    have = {x["symbol"] for x in items}
    missing = [{"symbol": s, "name": store.name_of(s)} for s in _my_symbols(u) if s not in have]
    return {"dates": ds, "date": d, "items": items, "missing": missing}


@r.get("/report/preview/{symbol}")
def report_preview(symbol: str, u=Depends(current_user)):
    """任意股票（不用加自选）的日报和日总结：现补日K、现算，不保存。"""
    from . import report
    sym = market.to_symbol(symbol)
    if not sym:
        raise HTTPException(400, "代码格式不对")
    last = db.q1("SELECT MAX(date) d FROM bars WHERE symbol=?", (sym,))["d"]
    try:
        if not last or last < str(store.expected_date()):
            store.refresh(sym)
    except datasource.SourceError as e:
        raise HTTPException(502, str(e))
    d = report.build(sym)
    if not d:
        raise HTTPException(404, "日K不足，没法分析")
    d["brief"] = report.brief(d)
    d["analysis"] = report.analysis(d)
    return d


@r.post("/admin/report")
def make_report(u=Depends(admin_user)):
    """立即生成全部自选股的日报（收盘任务每天也会自动生成）。"""
    from . import report
    ok, ds = report.generate()
    return {"ok": ok, "dates": sorted(ds)}


# ---------------- 板块热点 ----------------
class SectorIn(BaseModel):
    code: str
    tier: int = 2


class SectorTierIn(BaseModel):
    tier: int


class SectorLeaderIn(BaseModel):
    leader: str = ""                 # 旧写法：只指定一只
    leaders: list[str] = []          # 龙一、龙二、龙三（代码或名称，空的跳过）


@r.get("/sectors")
def get_sectors(u=Depends(current_user)):
    from . import sectors
    codes = sectors.watched(u["id"])
    try:
        items = sectors.overview(codes, sectors.tiers_of(u["id"]), sectors.leaders_of(u["id"]))
    except sectors.SectorError as e:
        raise HTTPException(502, str(e))
    note = sectors.load_note()
    from . import feed
    try:
        if not db.q1("SELECT 1 FROM claude_mainline LIMIT 1") and feed.configured():
            feed.pull_mainlines()                # 第一次打开：先取一次（之后跟着复盘每 5 分钟取）
        claude = feed.mainlines(20)
    except Exception as e:      # noqa: BLE001  Claude 主线出错不影响板块列表
        log.warning("Claude 主线读取失败：%s", e)
        claude = []
    from . import marketmood
    try:
        mkt = marketmood.mood()
    except Exception as e:      # noqa: BLE001  大盘情绪出错不影响板块列表
        log.exception("大盘情绪失败")
        mkt = {"error": type(e).__name__}
    watched = set(codes)
    for x in claude:
        for m in x.get("mainlines") or []:
            m["watched"] = m.get("code") in watched
    return {"items": items, "max": sectors.MAX_WATCH, "claude": claude, "market": mkt, "tiers": {"1": "一类（最热）", "2": "二类", "3": "三类"},
            "note": {"date": note["date"], "title": note["title"], "html": note["html"]} if note else None,
            "now": f"{market.now():%Y-%m-%d %H:%M}"}


@r.get("/sectors/catalog")
def sector_catalog(u=Depends(current_user)):
    """可添加的概念板块（下拉列表用），按今日涨幅从高到低。"""
    from . import sectors
    meta = {}
    try:
        return {"items": sectors.catalog(u["id"], meta), "asof": meta.get("asof")}
    except sectors.SectorError as e:
        raise HTTPException(502, str(e))


@r.post("/sectors")
def add_sector(body: SectorIn, u=Depends(current_user)):
    from . import sectors
    code = body.code.strip().upper()
    if not db.q1("SELECT 1 FROM board WHERE code=?", (code,)):
        try:
            sectors.catalog()                    # 板块列表还没下载过：先下一次
        except sectors.SectorError:
            pass
        if not db.q1("SELECT 1 FROM board WHERE code=?", (code,)):
            raise HTTPException(400, "没有这个概念板块，请从下拉列表里选")
    if db.q1("SELECT 1 FROM sector_watch WHERE user_id=? AND code=?", (u["id"], code)):
        raise HTTPException(409, "已经在跟踪了")
    if len(sectors.watched(u["id"])) >= sectors.MAX_WATCH:
        raise HTTPException(400, f"最多跟踪 {sectors.MAX_WATCH} 个板块")
    try:
        sectors.bars(code)
    except sectors.SectorError as e:
        raise HTTPException(502, f"取板块日K失败：{e}")
    if body.tier not in (1, 2, 3):
        raise HTTPException(400, "分类只能是一类、二类或三类")
    db.ex("INSERT INTO sector_watch(user_id, code, tier) VALUES(?,?,?)", (u["id"], code, body.tier))
    return {"ok": True}


@r.put("/sectors/{code}")
def set_sector_tier(code: str, body: SectorTierIn, u=Depends(current_user)):
    """手动调整分类（一类最热）。"""
    if body.tier not in (1, 2, 3):
        raise HTTPException(400, "分类只能是一类、二类或三类")
    db.ex("UPDATE sector_watch SET tier=? WHERE user_id=? AND code=?", (body.tier, u["id"], code))
    return {"ok": True}


@r.put("/sectors/{code}/leader")
def set_sector_leader(code: str, body: SectorLeaderIn, u=Depends(current_user)):
    """手动指定这个板块的龙头：最多 3 只，按顺序是龙一、龙二、龙三（成分股代码或名称）。"""
    from . import sectors
    if not db.q1("SELECT 1 FROM sector_watch WHERE user_id=? AND code=?", (u["id"], code)):
        raise HTTPException(404, "你没有跟踪这个板块")
    qs = [x.strip() for x in (body.leaders or [body.leader]) if x and x.strip()]
    if not qs:
        raise HTTPException(400, "至少输入一只")
    if len(qs) > 3:
        raise HTTPException(400, "最多指定 3 只（龙一、龙二、龙三）")
    got = []
    for q in qs:
        try:
            hit = sectors.find_member(code, q)
        except sectors.SectorError as e:
            raise HTTPException(502, f"成分股取不到：{e}")
        if not hit:
            raise HTTPException(400, f"“{q}”不是这个板块的成分股，或者名称对上了多只，请输入 6 位代码")
        if hit[0] in [g[0] for g in got]:
            raise HTTPException(400, f"{hit[1]} 重复了")
        got.append(hit)
    db.ex("UPDATE sector_watch SET leader=?, leader_at=? WHERE user_id=? AND code=?",
          (",".join(g[0] for g in got), str(market.today()), u["id"], code))
    return {"ok": True, "code": got[0][0], "name": got[0][1], "leaders": [{"code": c, "name": n, "slot": sectors.SLOTS[i]} for i, (c, n) in enumerate(got)]}


@r.delete("/sectors/{code}/leader")
def clear_sector_leader(code: str, u=Depends(current_user)):
    """改回系统自动认定龙头。"""
    db.ex("UPDATE sector_watch SET leader=NULL, leader_at=NULL WHERE user_id=? AND code=?", (u["id"], code))
    return {"ok": True}


@r.delete("/sectors/{code}")
def del_sector(code: str, u=Depends(current_user)):
    """删除板块。管理员的板块同时是量化交易的主线：主线结束，持仓当天立即卖出。"""
    from . import quant
    sold = []
    try:
        sold = quant.on_sector_deleted(u["id"], code)
    except Exception as e:      # noqa: BLE001
        log.exception("删除主线时卖出失败")
        raise HTTPException(500, f"量化交易卖出失败，板块没有删除：{type(e).__name__}")
    db.ex("DELETE FROM sector_watch WHERE user_id=? AND code=?", (u["id"], code))
    return {"ok": True, "quant": sold}


# ---------------- 量化交易（热点主线做T版，只有管理员） ----------------
@r.get("/quant")
def quant_view(u=Depends(admin_user)):
    from . import quant
    return quant.view()


@r.get("/quant/impact/{code}")
def quant_impact(code: str, u=Depends(current_user)):
    """删除这个板块会立即卖出哪些持仓（板块热点页删除前确认用）。"""
    from . import quant
    return {"positions": quant.impact(u["id"], code)}


@r.post("/quant/lines/{line_id}/restart")
def quant_restart(line_id: int, u=Depends(admin_user)):
    from . import quant
    try:
        quant.restart_line(line_id)
    except quant.QuantError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@r.post("/admin/quant/settle")
def quant_settle(force: bool = False, u=Depends(admin_user)):
    """手动结算（后台运行，几分钟内完成；结果看 /api/quant）。"""
    from . import quant
    import threading

    def go():
        try:
            res = quant.settle(force=force)
            db.put_setting("quant_last_manual", json.dumps({"at": str(market.now())[:19], "result": res}, ensure_ascii=False, default=str))
        except Exception as e:      # noqa: BLE001
            log.exception("手动结算失败")
            db.put_setting("quant_last_manual", json.dumps({"at": str(market.now())[:19], "error": f"{type(e).__name__}: {e}"}, ensure_ascii=False))
    threading.Thread(target=go, daemon=True).start()
    return {"ok": True}


@r.get("/dbl")
def dbl_view(u=Depends(admin_user)):
    """量化交易 · 双涨停（第二个模拟账户）。"""
    from . import dbl
    v = dbl.view()
    v["manual"] = json.loads(db.get_setting("dbl_last_manual") or "null")
    return v


@r.post("/admin/dbl/settle")
def dbl_settle(u=Depends(admin_user)):
    """双涨停手动结算（后台运行；结果看 /api/dbl）。"""
    from . import dbl
    import threading

    def go():
        try:
            res = dbl.settle()
            db.put_setting("dbl_last_manual", json.dumps({"at": str(market.now())[:19], "result": res}, ensure_ascii=False, default=str))
        except Exception as e:      # noqa: BLE001
            log.exception("双涨停手动结算失败")
            db.put_setting("dbl_last_manual", json.dumps({"at": str(market.now())[:19], "error": f"{type(e).__name__}: {e}"}, ensure_ascii=False))
    threading.Thread(target=go, daemon=True).start()
    return {"ok": True}


@r.post("/admin/dbl/bootstrap")
def dbl_bootstrap(u=Depends(admin_user)):
    """扫描全部主板最近一个月的连板，建立观察名单（后台运行十几分钟；进度看 /api/dbl 的 boot）。"""
    from . import dbl
    return {"ok": dbl.bootstrap_async()}


class BvolPick(BaseModel):
    date: str
    symbol: str
    action: str = "remove"


class BvolOrder(BaseModel):
    date: str
    symbol: str
    kind: str
    price: float | None = None


class BvolCancel(BaseModel):
    id: int


class BvolSell(BaseModel):
    symbol: str
    kind: str
    price: float | None = None
    shares: int | None = None


def _bvol_call(fn, *a):
    from . import bvol
    try:
        return fn(*a)
    except bvol.BvolError as e:
        raise HTTPException(400, str(e)) from e


@r.get("/bvol")
def bvol_view(u=Depends(admin_user)):
    """量化交易 · 底部放量（第三个模拟账户：每天选股，手动买入，破 5 日线清仓）。"""
    from . import bvol
    v = bvol.view()
    v["manual"] = json.loads(db.get_setting("bvol_last_manual") or "null")
    return v


@r.post("/admin/bvol/pick")
def bvol_pick(body: BvolPick, u=Depends(admin_user)):
    """移除（action=remove）或恢复（restore）一只选股。"""
    from . import bvol
    return _bvol_call(bvol.set_pick, body.date, body.symbol, body.action)


@r.post("/admin/bvol/order")
def bvol_order(body: BvolOrder, u=Depends(admin_user)):
    """买入一只选股：kind = limit 指定价格（price）/ open 次日开盘。盘中挂单时现价不高于指定价立刻成交。"""
    from . import bvol
    return _bvol_call(bvol.place, body.date, body.symbol, body.kind, body.price)


@r.post("/admin/bvol/cancel")
def bvol_cancel(body: BvolCancel, u=Depends(admin_user)):
    from . import bvol
    return _bvol_call(bvol.cancel, body.id)


@r.post("/admin/bvol/sell")
def bvol_sell(body: BvolSell, u=Depends(admin_user)):
    """底部放量手动卖出：kind = now 现价 / limit 指定价格 / open 次日开盘；shares 不填 = 全部。"""
    from . import bvol
    return _bvol_call(bvol.sell, body.symbol, body.kind, body.price, body.shares)


@r.post("/admin/bvol/sell_cancel")
def bvol_sell_cancel(body: BvolCancel, u=Depends(admin_user)):
    from . import bvol
    return _bvol_call(bvol.cancel_sell, body.id)


@r.get("/fx/track")
def fx_track(account: str, u=Depends(current_user)):
    """量化账户买入时的因子分和之后的涨跌（只标注，不拦截）。"""
    from . import factors
    if account not in factors.ACCOUNTS:
        raise HTTPException(400, "没有这个账户")
    return factors.track(account)


@r.get("/fx/status")
def fx_status(u=Depends(admin_user)):
    from . import factors
    return factors.status()


@r.get("/fx/check")
def fx_check(symbol: str, u=Depends(admin_user)):
    """核对复权：本地前复权收盘和腾讯前复权比。"""
    from . import factors
    return factors.check(symbol)


@r.get("/fx/bonus")
def fx_bonus(u=Depends(admin_user)):
    from . import factors
    return factors.bonus_events()


@r.post("/admin/fx/rebuild")
def fx_rebuild(u=Depends(admin_user)):
    """重下同花顺全量日K、给最近 20 个交易日打分（后台跑）。"""
    from . import factors
    return {"started": factors.rebuild_async(), "state": factors.state}


@r.get("/admin/auction/check")
def auction_check(u=Depends(admin_user)):
    """竞价抢筹自检：最近几次记录任务、各表最新数据、同花顺官方竞价终态对比。"""
    from . import auction
    return auction.check()


@r.post("/admin/auction/recompute")
def auction_recompute(date: str | None = None, u=Depends(admin_user)):
    """用已存的快照补算某天的竞价指标（后台跑）。"""
    from . import auction
    return auction.recompute(date)


@r.get("/admin/source/probe")
def source_probe(symbols: str = "600519.SH,000001.SZ,300750.SZ,688230.SH,920001.BJ,510300.SH", u=Depends(admin_user)):
    """管理员诊断：腾讯日K接口对这些代码返回什么（HTTP 状态、有没有数据）。"""
    return {"tencent": datasource.tencent_probe([market.to_symbol(x) or x for x in symbols.split(",") if x.strip()][:20])}


@r.post("/admin/hithink/probe")
def hithink_probe(u=Depends(admin_user)):
    """检查同花顺数据服务：钥匙在不在、接口通不通、10 日数据包的样子（不返回钥匙和下载链接）。"""
    from . import hithink
    return hithink.probe()


@r.get("/admin/hithink/get")
def hithink_get(path: str, params: str = "{}", u=Depends(admin_user)):
    """管理员只读查询同花顺公开接口（试接口字段用）。只放行 /api/a-share/、/api/index/、/api/news/ 下的 GET，不返回钥匙。"""
    import json as _json
    from . import hithink
    if not path.startswith(("/api/a-share/", "/api/index/", "/api/news/")) or ".." in path or "dump" in path:
        raise HTTPException(400, "只能查 /api/a-share/、/api/index/、/api/news/ 下的接口")
    try:
        return {"ok": True, "data": hithink.get(path, _json.loads(params or "{}"))}
    except hithink.HithinkError as e:
        return {"ok": False, "error": str(e)}


@r.post("/admin/bvol/pull")
def bvol_pull(u=Depends(admin_user)):
    """马上从 Supabase 取一次选股。"""
    from . import bvol, feed
    try:
        return bvol.pull()
    except feed.FeedError as e:
        raise HTTPException(502, str(e)) from e


@r.post("/admin/bvol/settle")
def bvol_settle(u=Depends(admin_user)):
    """底部放量手动结算（后台运行；结果看 /api/bvol）。"""
    from . import bvol
    import threading

    def go():
        try:
            res = bvol.settle()
            db.put_setting("bvol_last_manual", json.dumps({"at": str(market.now())[:19], "result": res}, ensure_ascii=False, default=str))
        except Exception as e:      # noqa: BLE001
            log.exception("底部放量手动结算失败")
            db.put_setting("bvol_last_manual", json.dumps({"at": str(market.now())[:19], "error": f"{type(e).__name__}: {e}"}, ensure_ascii=False))
    threading.Thread(target=go, daemon=True).start()
    return {"ok": True}


class FeedConf(BaseModel):
    url: str
    key: str


@r.put("/admin/feed")
def feed_conf(body: FeedConf, u=Depends(admin_user)):
    """设置 Supabase 中转（地址 + 公开密钥）。只存在服务器上，接口不回显密钥。"""
    from . import feed
    try:
        feed.set_conf(body.url, body.key)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@r.get("/admin/feed")
def feed_status(u=Depends(admin_user)):
    from . import feed
    return {"configured": feed.configured(), "last": json.loads(db.get_setting("feed_last") or "null")}


@r.get("/admin/health")
def src_health(u=Depends(admin_user)):
    """数据源健康：今天每类数据的状态，近 7 天每天最差的状态。"""
    from . import health
    return health.today()


@r.post("/admin/feed/pull")
def feed_pull_now(u=Depends(admin_user)):
    """立即从 Supabase 取回一次复盘、板块点评和主线（平时 18:00–22:00 每 5 分钟自动取）。"""
    from . import feed
    if not feed.configured():
        raise HTTPException(400, "没有配置 Supabase")
    try:
        got = feed.pull()
        got["mainline"] = feed.pull_mainlines()
    except feed.FeedError as e:
        raise HTTPException(502, str(e))
    return got


@r.post("/admin/feed/export")
def feed_export(u=Depends(admin_user)):
    """立即导出一次跟踪板块数据并写进 Supabase（收盘任务每天也会做）。"""
    rid = jobs.run_sector_export()
    run = db.q1("SELECT status, note FROM run WHERE id=?", (rid,))
    steps = db.q("SELECT step,status,note FROM run_step WHERE run_id=? ORDER BY rowid", (rid,))
    return {"status": run["status"] if run else None, "steps": steps}


@r.post("/admin/feed/pull")
def feed_pull(u=Depends(admin_user)):
    """立即取回一次 Supabase 里的复盘和板块点评。"""
    from . import feed
    if not feed.configured():
        raise HTTPException(400, "还没有配置 Supabase 中转")
    try:
        got = feed.pull()
        got["mainline"] = feed.pull_mainlines()
        return {"got": got}
    except feed.FeedError as e:
        raise HTTPException(502, str(e))


@r.post("/admin/quant/recheck")
def quant_recheck(date: str, u=Depends(admin_user)):
    """复查某天收盘补撮合的买单，误成交的撤回（2026-12-03 修复用）。"""
    from . import quant
    return {"undone": quant.recheck_buys(date)}


@r.get("/sectors/{code}")
def sector_detail(code: str, u=Depends(current_user)):
    """单个板块：近 120 天日K、分析、成分股（涨幅前列、成交额前列）、Claude 点评里这个板块的段落。"""
    from . import sectors
    try:
        q = sectors.quotes([code]).get(code)
        a = sectors.analyze(code, q, sectors.hs300())
        a["tier"] = sectors.tiers_of(u["id"]).get(code)
        g = sectors._with_live(sectors.bars(code), q).tail(120)
        mem = sectors.members(code)
    except sectors.SectorError as e:
        raise HTTPException(502, str(e))
    note = sectors.load_note()
    sec = None
    if note:
        sec = next((v for k, v in note["sections"].items() if a["name"] in k), None)
    try:
        md = sectors.mood(code, sectors.leaders_of(u["id"]).get(code))
    except sectors.SectorError as e:
        md = {"error": str(e)[:80]}
    except Exception as e:      # noqa: BLE001
        log.exception("板块情绪周期失败 %s", code)
        md = {"error": type(e).__name__}
    try:
        zj = sectors.zhongjun(code)
    except Exception as e:      # noqa: BLE001  中军取不到不影响详情
        log.warning("中军取不到 %s：%s", code, e)
        zj = None
    if not md.get("error"):
        md["zj"] = zj
    return {"analysis": a, "mood": md,
            "bars": [[str(r.date), r.open, r.high, r.low, r.close, None if r.amount != r.amount else round(r.amount / 1e8, 2)] for r in g.itertuples()],
            "gainers": mem[:10], "losers": sorted([m for m in mem if m["chg"] is not None], key=lambda m: m["chg"])[:5],
            "active": sorted(mem, key=lambda m: -(m["amount"] or 0))[:10], "n_members": len(mem),
            "note": {"date": note["date"], "html": sec} if note and sec else None}


@r.get("/reviews")
def get_reviews(date: str = "", u=Depends(current_user)):
    """每日大盘复盘：日期列表（带标题）+ 某天（默认最新一天）的文章。"""
    from . import reviews
    from . import feed, marketmood
    ds = reviews.dates()
    d = date if date in ds else (ds[0] if ds else None)
    mk = ml = None
    if d:
        try:
            mk = marketmood.mood(d)
            if not mk.get("error") and mk["date"] != d:
                mk = {"error": f"{d} 的涨停池数据没取到"}
        except Exception as e:      # noqa: BLE001  大盘情绪出错不影响复盘文章
            log.exception("大盘情绪失败")
            mk = {"error": type(e).__name__}
        try:
            ml = next((x for x in feed.mainlines(60) if x["date"] == d), None)
        except Exception as e:      # noqa: BLE001
            log.warning("Claude 主线读取失败：%s", e)
    return {"dates": [{"date": x, "title": reviews.title_of(x)} for x in ds],
            "date": d, "review": reviews.load(d) if d else None, "market": mk, "mainline": ml}


class ReviewIn(BaseModel):
    date: str
    content: str


@r.post("/admin/review")
def put_review(body: ReviewIn, u=Depends(admin_user)):
    """上传或覆盖某天的大盘复盘（平时由定时任务经 GitHub 同步，这里是手动补发用）。"""
    from . import reviews
    try:
        reviews.save(body.date.strip(), body.content)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "date": body.date.strip()}


@r.post("/admin/save-minutes")
def save_minutes(u=Depends(admin_user)):
    """立即保存全部股票的 1 / 5 分钟线（收盘任务每天也会自动存）。"""
    from . import minutes
    syms = store.universe()
    ok, n = minutes.save(syms)
    return {"ok": ok, "total": len(syms), "rows": n}


@r.get("/logs")
def logs(u=Depends(admin_user)):
    f = Path(config.S.log_dir) / "tsignal.log"
    if not f.exists():
        return {"lines": []}
    return {"lines": f.read_text(encoding="utf-8", errors="replace").splitlines()[-200:]}


@r.get("/settings")
def get_settings(u=Depends(admin_user)):
    P = params.current()
    return {"params": P, "backtest": params.BASE, "differs": params.differs_from_backtest(),
            "main": params.main_indicator(), "modes": params.modes(), "push": params.push_switches(),
            "webhook_configured": bool(config.S.wecom_webhook), "app_configured": config.S.app_configured,
            "public_url": config.S.public_url,
            "names": {k: {"short": params.short(k), "full": params.full_name(k)} for k in INDICATORS},
            "history": params.history(), "can_edit": u["role"] == "admin"}


class SettingsIn(BaseModel):
    main: str | None = None
    modes: dict | None = None
    push: dict | None = None
    thresholds: dict | None = None
    tp_atr: float | None = None
    sl_atr: float | None = None
    max_days: int | None = None
    reset: bool = False


def _effective_from():
    """参数修改从下一个尚未收盘的交易日起生效。"""
    d = market.today()
    n = market.now()
    if market.is_trading_day(d) and (n.hour, n.minute) < (15, 30):
        return str(d)
    while True:
        import datetime as dt
        d = d + dt.timedelta(days=1)
        if market.is_trading_day(d):
            return str(d)


@r.put("/settings")
def put_settings(body: SettingsIn, u=Depends(admin_user)):
    if body.main is not None:
        if body.main not in INDICATORS:
            raise HTTPException(400, "没有这个指标")
        db.put_setting("main_indicator", body.main)
    if body.modes is not None:
        m = params.modes()
        for k, v in body.modes.items():
            if k in INDICATORS and v in params.MODE_NAMES:
                m[k] = v
        db.put_setting("indicator_modes", m)
    if body.push is not None:
        p = params.push_switches()
        for k in params.DEFAULT_PUSH:
            if k in body.push:
                p[k] = bool(body.push[k])
        db.put_setting("push_switches", p)
    eff = None
    if body.reset:
        eff = _effective_from()
        params.reset_to_backtest(eff)
    else:
        new = {k: v for k, v in (("thresholds", body.thresholds), ("tp_atr", body.tp_atr), ("sl_atr", body.sl_atr),
                                 ("max_days", body.max_days)) if v is not None}
        if new:
            eff = _effective_from()
            try:
                params.update(new, eff)
            except ValueError as e:
                raise HTTPException(400, str(e))
    out = get_settings(u)
    out["effective_from"] = eff
    return out


@r.post("/push/test")
def push_test(u=Depends(admin_user)):
    """给自己发一条测试消息，走自己的推送渠道（配了应用就单独发，否则进群）。"""
    rt = push.route(u)
    if rt is None:
        raise HTTPException(400, "没有可用的推送渠道：请配置企业微信应用并在“我的账号”填写成员账号，或配置群机器人")
    try:
        push.send([{"msgtype": "markdown", "_to": [rt[1]] if rt[0] == "app" else "group", "markdown": {"content":
                    f"**做T信号 · 测试消息**\n> 发送人：{u['display_name']}\n> 渠道：{push.channel_of(u)}\n> 时间：{market.now():%Y-%m-%d %H:%M:%S}"}}],
                  retries=0)
    except push.PushError as e:
        raise HTTPException(502, str(e))
    return {"ok": True, "channel": push.channel_of(u)}


# ---------------- 用户管理 ----------------
@r.get("/admin/users")
def list_users(u=Depends(admin_user)):
    rows = db.q("SELECT u.*, (SELECT COUNT(*) FROM watchlist w WHERE w.user_id=u.id) n FROM users u ORDER BY u.id")
    return {"rows": [{**auth.public(x), "watch_count": x["n"], "abbr": instruments.text_abbr(x["display_name"]),
                      "channel": push.channel_of(x, resolve=False)} for x in rows],
            "universe": len(store.universe())}


class NewUserIn(BaseModel):
    username: str
    display_name: str
    role: str = "user"
    wecom_at: str = ""
    password: str = ""


@r.post("/admin/users")
def create_user(body: NewUserIn, u=Depends(admin_user)):
    try:
        pw = auth.create_user(body.username, body.display_name, body.role, body.password or None, body.wecom_at)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"username": body.username, "initial_password": pw}


class EditUserIn(BaseModel):
    display_name: str | None = None
    role: str | None = None
    enabled: bool | None = None
    wecom_at: str | None = None
    reset_password: bool = False


def _admins_left(excluding):
    return db.q1("SELECT COUNT(*) n FROM users WHERE role='admin' AND enabled=1 AND id!=?", (excluding,))["n"]


@r.put("/admin/users/{uid}")
def edit_user(uid: int, body: EditUserIn, u=Depends(admin_user)):
    t = db.q1("SELECT * FROM users WHERE id=?", (uid,))
    if not t:
        raise HTTPException(404, "没有这个用户")
    losing_admin = t["role"] == "admin" and t["enabled"] and (
        (body.role is not None and body.role != "admin") or body.enabled is False)
    if losing_admin and _admins_left(uid) == 0:
        raise HTTPException(400, "系统至少要保留一个启用的管理员")
    f = {}
    if body.display_name is not None:
        f["display_name"] = body.display_name.strip()[:20] or t["username"]
    if body.role is not None:
        if body.role not in ("admin", "user"):
            raise HTTPException(400, "角色不对")
        f["role"] = body.role
    if body.enabled is not None:
        f["enabled"] = int(body.enabled)
    if body.wecom_at is not None:
        f["wecom_at"] = body.wecom_at.strip()[:64]
    pw = None
    if body.reset_password:
        pw = auth.generate_password()
        f["pw_hash"] = auth.hash_pw(pw)
        f["must_change_pw"] = 1
    if f:
        db.ex(f"UPDATE users SET {','.join(k + '=?' for k in f)} WHERE id=?", (*f.values(), uid))
    if body.enabled is False or body.reset_password:
        auth.logout_user(uid)
    return {"ok": True, "new_password": pw}


# ---------------- TRS 股票限制名单（只给管理员看：合规内部名单，不对普通用户展示） ----------------
class RlIn(BaseModel):
    text: str
    mode: str = "merge"           # merge 合并（只增改识别到的，按“今日出单”删除）| replace 全量替换


@r.get("/admin/restricted")
def rl_view(u=Depends(admin_user)):
    from . import restricted
    return restricted.view()


def _rl_check(body):
    if body.mode not in ("merge", "replace"):
        raise HTTPException(400, "方式只能是合并或全量替换")
    if not body.text.strip():
        raise HTTPException(400, "先把限制名单邮件正文粘贴进来")
    if len(body.text) > 2_000_000:
        raise HTTPException(400, "内容太长了")


@r.post("/admin/restricted/preview")
def rl_preview(body: RlIn, u=Depends(admin_user)):
    from . import restricted
    _rl_check(body)
    p = restricted.plan(body.text, body.mode)
    p.pop("_keep", None)
    p["items"] = p["items"][:0]                    # 预览只回统计和差异，不回整张表
    return p


@r.post("/admin/restricted/import")
def rl_import(body: RlIn, u=Depends(admin_user)):
    from . import restricted
    _rl_check(body)
    try:
        p = restricted.apply(body.text, body.mode, by=u["username"])
    except ValueError as e:
        raise HTTPException(400, str(e))
    p["items"] = p["items"][:0]
    return p


class RlCheckIn(BaseModel):
    q: str


@r.post("/admin/restricted/query")
def rl_query(body: RlCheckIn, u=Depends(admin_user)):
    """输入代码 / 名称（可多个），逐个告诉在不在限制名单、TRS 限制是什么。"""
    from . import restricted
    if len(body.q) > 20000:
        raise HTTPException(400, "一次查的太多了")
    return restricted.check(body.q)


@r.get("/admin/restricted/check")
def rl_check(symbols: str = "", u=Depends(admin_user)):
    """symbols=600519.SH,000001.SZ → 在名单里的那些及最严的限制级别（自选、个股页提示用）。"""
    from . import restricted
    return restricted.lookup([s.strip() for s in symbols.split(",") if s.strip()][:500])


# ---------------- 学习站聊天 ↔ 自己电脑上的 Claude（app/relay.py；学习站 nginx 把 /_chat/ 转到这里） ----------------
class RelayAsk(BaseModel):
    chat: str
    text: str
    title: str = ""
    page: str = ""


class RelayChat(BaseModel):
    chat: str


class RelayDev(BaseModel):
    host: str = ""
    id: int = 0
    text: str = ""
    done: bool = False
    error: str = ""
    session: str | None = None


def _relay(fn, *a, **k):
    from . import relay
    try:
        return getattr(relay, fn)(*a, **k)
    except relay.RelayError as e:
        raise HTTPException(e.code, str(e))


def relay_device(request: Request):
    h = request.headers.get("authorization") or ""
    return _relay("device", h[7:] if h.startswith("Bearer ") else "")


@r.get("/relay/status")
def relay_status(u=Depends(admin_user)):
    return _relay("status", u["id"])


@r.post("/relay/pair")
def relay_pair(u=Depends(admin_user)):
    """换新密钥，返回电脑端程序（下载即用）。"""
    return Response(_relay("pair", u["id"]), media_type="text/x-python; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="claude-bridge.py"', "Cache-Control": "no-store"})


@r.post("/relay/unpair")
def relay_unpair(u=Depends(admin_user)):
    _relay("unpair", u["id"])
    return {"ok": True}


@r.post("/relay/ask")
def relay_ask(body: RelayAsk, u=Depends(admin_user)):
    return {"id": _relay("ask", u["id"], body.chat, body.text, body.title, body.page)}


@r.get("/relay/messages")
def relay_messages(chat: str, after: int = 0, u=Depends(admin_user)):
    return {"rows": _relay("messages", u["id"], chat, after), **_relay("status", u["id"])}


@r.get("/relay/chats")
def relay_chats(u=Depends(admin_user)):
    return {"rows": _relay("chats", u["id"])}


@r.post("/relay/cancel")
def relay_cancel(body: RelayChat, u=Depends(admin_user)):
    _relay("cancel", u["id"], body.chat)
    return {"ok": True}


@r.post("/relay/delete")
def relay_delete(body: RelayChat, u=Depends(admin_user)):
    _relay("delete", u["id"], body.chat)
    return {"ok": True}


@r.post("/relay/dev/hello")
def relay_hello(body: RelayDev, uid=Depends(relay_device)):
    return {"ok": True}


@r.post("/relay/dev/next")
async def relay_next(body: RelayDev, request: Request, uid=Depends(relay_device)):
    """电脑来取问题：没有就挂着等最多 20 秒。"""
    import asyncio
    from starlette.concurrency import run_in_threadpool
    for _ in range(20):
        job = await run_in_threadpool(_relay, "take", uid, body.host)
        if job:
            return {"job": job}
        if await request.is_disconnected():
            break
        await asyncio.sleep(1)
    return {"job": None}


@r.post("/relay/dev/reply")
def relay_reply(body: RelayDev, uid=Depends(relay_device)):
    return {"ok": _relay("reply", uid, body.id, body.text, body.done, body.error, body.session)}
