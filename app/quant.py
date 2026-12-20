"""量化交易：热点主线策略（做T版，2026-12-02 起，规则见 docs/strategy.md 4.22 和 docs/quant.md）。

一个模拟账户（归管理员，初始 2000 万），每天收盘任务里结算一次，不接实盘、不推送。
- 主线：管理员「板块热点」里的每个板块都是一条主线；加入后 10 个交易日内挂单买入，一类优先；
  删除板块 = 主线结束，当天立即卖出这条主线的持仓（盘中按实时价，午休按 13:00 开盘价，收盘后按下一交易日开盘价）。
- 选股：主线开始那天定下 3 只候选：近 5 日平均换手 ≥ 5%；自选股优先（按近 20 日涨幅），不够从概念成分补
  （近 60 日和概念指数日收益相关 ≥ 0.5，按相关性从高到低，2026-12-08 起；之前按近 20 日涨幅，见 strategy.md 4.27）；剔除停牌、ST、上市不满 60 个交易日、北交所、已持有。
- 买：每天收盘后按 10 日线（后复权）× 1.01 挂次日限价单，最低价碰到即成交，价格 = min(开盘, 限价)，一字板不算；
  概念指数收盘在 10 日线下方的那天不挂。
- 卖（收盘判断，次日开盘卖，开盘跌停或停牌顺延）：破 5 日线减半（买入后先收盘站上 5 日线、之后跌破才算，只减一次）；
  破 10 日线、概念指数跌破 10 日线、收盘低于成本 10%、持有满 40 个交易日，离场。破线类规则从买入后第二天开始判断。
- T+0 / T+1：自选股是用户的持仓股（有底仓），当天买入当天可以卖；从概念里补进来的非自选股按 T+1。
- 仓位：每只 = 净值 × 12%，且 ≤ 近 20 日日均成交额 × 5%；最多 15 只；100 股一手，现金不够减手数。
- 记账：不复权真实价格；佣金万 2.5（最低 5 元）、过户费十万分之一、卖出印花税 0.05%，按均价 / 实时价卖出另加 0.08% 滑点；
  闲置现金年化 1.5%；后复权因子跳变 = 分红（入现金）或送转（≥ 1.2 倍，加股数）。

行情：东方财富日K（不复权 fqt=0 带真实成交额，后复权 fqt=2 只取收盘），概念成分用 push2 clist，流通股本用腾讯实时行情。
"""
import datetime as dt
import json
import logging
import threading
import time

import numpy as np
import pandas as pd

from . import db, health, market, store

log = logging.getLogger("tsignal.quant")

P = {"pick": 3, "min_corr": 0.5, "min_turn": 5.0, "ma": 10, "touch": 0.01, "window": 10, "hold": 40,
     "stop": -0.10, "cut_ma": 5, "clear_ma": 10, "board_ma": 10, "slot": 0.12, "adv_cap": 0.05, "max_pos": 15,
     "commission": 0.00025, "min_commission": 5.0, "transfer": 0.00001, "stamp": 0.0005, "slippage": 0.0008,
     "cash_yield": 0.015, "init_cash": 20_000_000.0}
LOT = 100
NAME = "热点主线 · 做T版"
SH = "IDX000001"          # 上证指数（熊市提示：收盘在 250 日线下方）
_lock = threading.RLock()


class QuantError(Exception):
    pass


# ---------------- 行情 ----------------
def _secid(symbol):
    code, _, ex = symbol.partition(".")
    return ("1." if ex == "SH" else "0.") + code


_em_down = {"until": 0.0}


def _em_kline(secid, fqt, lmt):
    """东方财富日K；东方财富断连时改用腾讯（腾讯没有成交额，用 成交量 × 均价 近似），10 分钟内不再试东方财富。"""
    from .sectors import EMH, SectorError, _get
    if time.time() < _em_down["until"]:
        health.mark("hfq", "fallback", "东方财富日K断连，用新浪 / 腾讯")
        return _fallback_kline(secid, fqt, lmt)
    try:
        d = _get(EMH, "/api/qt/stock/kline/get", {"secid": secid, "klt": 101, "fqt": fqt, "lmt": lmt, "end": "20500101",
                                                  "fields1": "f1,f2,f3", "fields2": "f51,f52,f53,f54,f55,f56,f57"})
    except SectorError:
        _em_down["until"] = time.time() + 600
        log.warning("东方财富日K断连，10 分钟内改用新浪 / 腾讯日K")
        health.mark("hfq", "fallback", "东方财富日K断连，用新浪 / 腾讯")
        return _fallback_kline(secid, fqt, lmt)
    out = []
    for k in d.get("klines") or []:
        x = k.split(",")
        try:
            out.append((x[0], float(x[1]), float(x[2]), float(x[3]), float(x[4]), float(x[5]), float(x[6])))
        except (IndexError, ValueError):
            continue
    return out           # (日期, 开, 收, 高, 低, 成交量（手）, 成交额)


def _fallback_kline(secid, fqt, lmt):
    """不复权 / 前复权先用新浪（选股要拉几百只，分散到新浪，免得腾讯限流），失败再用腾讯；后复权只有腾讯。"""
    if fqt in (0, 1):
        try:
            return _sina_kline(secid, lmt)
        except Exception as e:      # noqa: BLE001
            log.info("新浪日K失败 %s：%s", secid, e)
    return _tx_kline(secid, fqt, lmt)


def _sina_kline(secid, lmt):
    """新浪日K（不复权；选股只看近 60 日涨幅和相关性，除权影响小）。成交量换成手，成交额用 成交量 × 均价 近似。"""
    import httpx
    m, code = secid.split(".")
    r = httpx.get("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData", timeout=15,
                  params={"symbol": ("sh" if m == "1" else "sz") + code, "scale": 240, "ma": "no", "datalen": lmt},
                  headers={"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn/"})
    rows = r.json()
    if not isinstance(rows, list) or not rows:
        raise QuantError("新浪日K为空")
    out = []
    for x in rows:
        o, c, h, lo, v = (float(x[k]) for k in ("open", "close", "high", "low", "volume"))
        out.append((str(x["day"])[:10], o, c, h, lo, v / 100, v * (o + h + lo + c) / 4))
    return out


def _tx_kline(secid, fqt, lmt):
    import httpx
    m, code = secid.split(".")
    key = ("sh" if m == "1" else "sz") + code
    fq = {0: "", 1: "qfq", 2: "hfq"}[fqt]
    if fq:
        url, param = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get", f"{key},day,,,{lmt},{fq}"
    else:                                               # 不复权要用 kline 接口，fqkline 不带复权类型会返回非 JSON
        url, param = "https://web.ifzq.gtimg.cn/appstock/app/kline/kline", f"{key},day,,,{lmt}"
    js = None
    for k in range(2):                                  # 请求太密时腾讯会返回空内容：等一下再试
        try:
            r = httpx.get(url, params={"param": param}, timeout=15, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"})
            js = r.json()
            break
        except ValueError:
            time.sleep(1.5 * (k + 1))
    if js is None:
        raise QuantError("腾讯日K返回空内容")
    d = ((js.get("data") or {}).get(key)) or {}
    rows = d.get(f"{fq}day") or d.get("day") or []
    lot_fix = 0.01 if code[:3] in ("688", "689") else 1.0       # 腾讯科创板成交量单位是股，换成手和东方财富一致
    out = []
    for x in rows:
        try:
            o, c, h, lo, v = (float(x[i]) for i in range(1, 6))
        except (TypeError, ValueError, IndexError):
            continue
        v *= lot_fix
        out.append((str(x[0])[:10], o, c, h, lo, v, v * 100 * (o + h + lo + c) / 4))
    return out


def fetch_bars(symbols, lmt=90):
    """不复权日K + 后复权收盘，存 q_bar（只存已收盘的日子）。返回成功只数。"""
    exp = str(store.expected_date())
    ok, streak = 0, 0
    for s in sorted(set(symbols)):
        if streak >= 3:
            log.warning("量化日K连续失败，剩下的跳过")
            break
        try:
            raw = _em_kline(_secid(s), 0, lmt)
            try:
                hfq = {r[0]: r[2] for r in _em_kline(_secid(s), 2, lmt)}
            except Exception as e:      # noqa: BLE001
                log.warning("后复权日K失败 %s：%s（按不复权处理，当天不识别除权）", s, e)
                hfq = {}
            rows = []
            for d, o, c, h, lo, v, a in raw:
                if d > exp:
                    continue
                vol = v * LOT
                vw = a / vol if vol > 0 else None
                if vw and not (lo * 0.9 <= vw <= h * 1.1):        # 个别品种成交量单位是股
                    vol = v
                # 后复权只用这一次取到的：东方财富和腾讯的后复权基数不一样，混着存会把除权、均线全算错。
                # 这次整个没取到就保留库里原来的（原来那批是同一来源）；取到了但缺某天就留空
                if hfq:
                    hf = hfq.get(d)
                else:
                    prev = db.q1("SELECT hfq FROM q_bar WHERE symbol=? AND date=?", (s, d))
                    hf = prev["hfq"] if prev else None
                rows.append((s, d, o, h, lo, c, vol, a, hf))
            with db.tx() as cx:
                cx.executemany("INSERT OR REPLACE INTO q_bar(symbol,date,open,high,low,close,vol,amount,hfq) VALUES(?,?,?,?,?,?,?,?,?)", rows)
            ok += 1
            streak = 0
        except Exception as e:      # noqa: BLE001
            log.warning("量化日K失败 %s：%s", s, e)
            streak += 1
        time.sleep(0.6)
    return ok


def fetch_index():
    """上证指数日K（存 board_bar，code = IDX000001）。"""
    exp = str(store.expected_date())
    rows = [(SH, d, o, h, lo, c, v, a) for d, o, c, h, lo, v, a in _em_kline("1.000001", 0, 320) if d <= exp]
    with db.tx() as cx:
        cx.executemany("INSERT OR REPLACE INTO board_bar(code,date,open,high,low,close,vol,amount) VALUES(?,?,?,?,?,?,?,?)", rows)


def bars(symbol, upto):
    return pd.DataFrame(db.q("SELECT date,open,high,low,close,vol,amount,hfq FROM q_bar WHERE symbol=? AND date<=? ORDER BY date",
                             (symbol, upto)))


def board_closes(code, upto):
    r = db.q("SELECT date, close FROM board_bar WHERE code=? AND date<=? ORDER BY date", (code, upto))
    return pd.Series([x["close"] for x in r], index=[x["date"] for x in r], dtype=float)


def board_state(code, T):
    """(当天收盘, 10 日线)；当天没有数据返回 None。"""
    s = board_closes(code, T).tail(P["board_ma"])
    if len(s) < P["board_ma"] or s.index[-1] != T:
        return None
    return float(s.iloc[-1]), float(s.mean())


def _limit_pct(symbol, name=""):
    from .moves import limit_pct
    return limit_pct(symbol, name)          # 创业板 / 科创板的 ST 也是 20%


def _down_limit(symbol, prev_close, name=""):
    return round(prev_close * (1 - _limit_pct(symbol, name)) + 1e-9, 2)


def _name(symbol):
    r = db.q1("SELECT name FROM stocks WHERE symbol=? AND name<>''", (symbol,)) or db.q1("SELECT name FROM instrument WHERE symbol=?", (symbol,))
    return r["name"] if r else symbol[:6]


# ---------------- 交易日 ----------------
def next_trading_day(d):
    d = dt.date.fromisoformat(str(d)) + dt.timedelta(days=1)
    while not market.is_trading_day(d):
        d += dt.timedelta(days=1)
    return str(d)


def days_since(start, T):
    """start 之后到 T（含）经过的交易日数。"""
    d, n = dt.date.fromisoformat(start), 0
    end = dt.date.fromisoformat(T)
    while d < end:
        d += dt.timedelta(days=1)
        if market.is_trading_day(d):
            n += 1
    return n


# ---------------- 账户 ----------------
def owner_id():
    v = db.get_setting("quant_owner")
    if v:
        return int(v)
    r = db.q1("SELECT id FROM users WHERE role='admin' AND enabled=1 ORDER BY id LIMIT 1")
    return r["id"] if r else None


def account():
    return db.q1("SELECT * FROM q_account ORDER BY id LIMIT 1")


def ensure_account(T):
    a = account()
    if a:
        return a
    uid = owner_id()
    if not uid:
        raise QuantError("没有管理员账号")
    db.ex("INSERT INTO q_account(user_id,name,start_date,init_cash,cash,params) VALUES(?,?,?,?,?,?)",
          (uid, NAME, T, P["init_cash"], P["init_cash"], json.dumps(P)))
    return account()


def _fee(amt, sell, slip):
    return (max(amt * P["commission"], P["min_commission"]) + amt * P["transfer"]
            + (amt * P["stamp"] if sell else 0.0) + (amt * P["slippage"] if slip else 0.0))


def _trade(cx, acc_id, date, symbol, line_id, side, shares, px, fee, pnl, reason, tm=""):
    cx.execute("INSERT INTO q_trade(account_id,date,time,symbol,line_id,side,shares,price,amount,fee,pnl,reason) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
               (acc_id, date, tm, symbol, line_id, side, int(shares), round(px, 4), round(shares * px, 2), round(fee, 2), round(pnl, 2), reason))


def _sell(cx, acc, pos, shares, px, date, reason, slip=True, tm=""):
    """卖出 shares 股，返回到账金额。更新持仓（卖完删除）。"""
    shares = min(int(shares), pos["shares"])
    amt = shares * px
    fee = _fee(amt, True, slip)
    basis = pos["cost_total"] * shares / pos["shares"]
    _trade(cx, acc["id"], date, pos["symbol"], pos["line_id"], "sell", shares, px, fee, amt - fee - basis, reason, tm)
    left = pos["shares"] - shares
    if left <= 0:
        cx.execute("DELETE FROM q_pos WHERE account_id=? AND symbol=?", (acc["id"], pos["symbol"]))
    else:
        cx.execute("UPDATE q_pos SET shares=?, cost_total=? WHERE account_id=? AND symbol=?",
                   (left, pos["cost_total"] - basis, acc["id"], pos["symbol"]))
    return amt - fee


# ---------------- 主线和候选股 ----------------
_fetch_stat = {}


def _members(code):
    """概念成分 [{symbol, name, turnover}]：先用 push2 clist（带当天换手率）；push2 断连时用东方财富数据中心按板块代码查。"""
    from . import sectors
    try:
        return sectors.members(code, limit=3000)
    except sectors.SectorError as e:
        log.warning("成分股 clist 失败，改用数据中心：%s", e)
    import httpx
    rows, page = [], 1
    while page <= 20:
        r = httpx.get("https://datacenter-web.eastmoney.com/api/data/v1/get", timeout=20, headers={"User-Agent": "Mozilla/5.0"},
                      params={"reportName": "RPT_F10_CORETHEME_BOARDTYPE", "columns": "SECUCODE,SECURITY_NAME_ABBR,BOARD_CODE",
                              "filter": f'(BOARD_CODE="{int(code[2:])}")', "pageSize": 500, "pageNumber": page})
        res = (r.json() or {}).get("result") or {}
        rows += res.get("data") or []
        if page >= (res.get("pages") or 1):
            break
        page += 1
    if not rows:
        raise QuantError("取不到成分股")
    return [{"symbol": x["SECUCODE"], "name": x.get("SECURITY_NAME_ABBR") or "", "turnover": None} for x in rows]


def _member_data(code, T):
    """成分股的数据：[(symbol, name, 前复权日K DataFrame)] 和 {symbol: 流通股本}。测试里会替换。"""
    from . import quotes
    mem = [m for m in _members(code) if m["symbol"][0] in "036" and not m["symbol"].endswith(".BJ")]
    qs = quotes.get([m["symbol"] for m in mem])          # 腾讯实时行情：当天换手率、流通股本（一次 60 只）
    fs = {s: q["float_shares"] for s, q in qs.items() if q.get("float_shares")}
    # 先去掉当天换手不到 3% 的（近 5 日平均很难到 5%），少拉一些日K，免得请求太密被限流
    keep = _fetch_stat.get("keep") or set()            # 自选股不预筛，没选上要写明原因
    _fetch_stat["total"] = len(mem)
    mem = [m for m in mem if m["symbol"] in keep or (qs.get(m["symbol"]) or {}).get("turnover") is None
           or qs[m["symbol"]]["turnover"] >= 3.0]
    out, failed, streak = [], 0, 0
    for m in mem:
        try:
            k = _em_kline(_secid(m["symbol"]), 1, 70)
            streak = 0
        except Exception as e:      # noqa: BLE001
            log.info("成分股日K失败 %s：%s", m["symbol"], e)
            failed += 1
            streak += 1
            if streak >= 5:                            # 连续失败多半是被限流：停下，免得越拉越久，下次结算重选
                raise QuantError("行情接口限流（成分股日K连续失败），下次结算重选")
            continue
        df = pd.DataFrame(k, columns=["date", "open", "close", "high", "low", "vol", "amount"])
        out.append((m["symbol"], m.get("name") or "", df[df.date <= T].reset_index(drop=True)))
        time.sleep(0.6)
    _fetch_stat.update(asked=len(mem), failed=failed)
    return out, fs


def select(code, T, user_id, exclude):
    """主线开始那天定候选股。返回 (候选 list, 说明 dict)。"""
    watch = {r["symbol"] for r in db.q("SELECT symbol FROM watchlist WHERE user_id=?", (user_id,))}
    _fetch_stat.clear()
    _fetch_stat["keep"] = watch
    data, fs = _member_data(code, T)
    if _fetch_stat.get("asked") and _fetch_stat["failed"] > 0.2 * _fetch_stat["asked"]:
        raise QuantError(f"成分股日K缺失太多（{_fetch_stat['failed']}/{_fetch_stat['asked']}），下次结算重选")
    b = board_closes(code, T)
    rb = b.pct_change()
    rows, rejected = [], []
    for s, name, df in data:
        why = None
        if len(df) < 61:
            why = "上市不满 60 个交易日"
        elif df.date.iloc[-1] != T:
            why = "当天停牌"
        elif "ST" in name.upper():
            why = "ST"
        elif s in exclude:
            why = "已持有或已在别的主线里"
        turn = None
        if why is None:
            f = fs.get(s)
            t5 = df.tail(5)
            unit = LOT
            vw = float(t5.amount.iloc[-1]) / (float(t5.vol.iloc[-1]) * LOT) if t5.vol.iloc[-1] else 0
            if vw and not (float(t5.low.iloc[-1]) * 0.5 <= vw <= float(t5.high.iloc[-1]) * 1.5):
                unit = 1                                   # 成交量单位已经是股
            turn = float((t5.vol * unit).mean() / f * 100) if f else None
            if turn is None:
                why = "没有流通股本数据"
            elif turn < P["min_turn"]:
                why = f"近 5 日换手 {turn:.1f}% < {P['min_turn']:.0f}%"
        if why:
            if s in watch:
                rejected.append({"symbol": s, "name": name, "why": why})
            continue
        c = df.set_index("date").close
        r20 = float(c.iloc[-1] / c.iloc[-21] - 1)
        x = pd.concat([c.pct_change(), rb], axis=1, join="inner").dropna().tail(60)
        corr = float(x.iloc[:, 0].corr(x.iloc[:, 1])) if len(x) >= 40 else None
        rows.append({"symbol": s, "name": name, "r20": round(r20, 4), "turn5": round(turn, 2),
                     "corr": None if corr is None or corr != corr else round(corr, 3), "watch": s in watch})
    rows.sort(key=lambda r: -r["r20"])
    picks = [dict(r, src="自选") for r in rows if r["watch"]][:P["pick"]]
    for r in sorted(rows, key=lambda r: -(r["corr"] or 0)):         # 补充股按和概念指数的相关性排（4.27）
        if len(picks) >= P["pick"]:
            break
        if not r["watch"] and r["corr"] is not None and r["corr"] >= P["min_corr"]:
            picks.append(dict(r, src="补充"))
    for p in picks:
        p["bought"] = None
    info = {"n_total": _fetch_stat.get("total"), "n_members": len(data), "n_pass": len(rows), "watch_rejected": rejected, "selected_at": T,
            "n_failed": _fetch_stat.get("failed", 0)}
    return picks, info


def _active_lines(acc_id):
    return db.q("SELECT * FROM q_line WHERE account_id=? AND end_date IS NULL ORDER BY tier, start_date, id", (acc_id,))


def _held(acc_id):
    return {r["symbol"] for r in db.q("SELECT symbol FROM q_pos WHERE account_id=?", (acc_id,))}


def sync_lines(acc, T, fetch=True):
    """新加入的板块开始主线并定候选股；点了“重新开始”的重新定候选；更新分类。返回新开始的主线数。"""
    from . import sectors
    watch = sectors.tiers_of(acc["user_id"])
    active = {ln["code"]: ln for ln in _active_lines(acc["id"])}
    n = 0
    for code, tier in sorted(watch.items(), key=lambda kv: kv[1]):
        ln = active.get(code)
        failed = bool(ln and json.loads(ln["info"] or "{}").get("error"))
        if ln and ln["tier"] != tier:
            db.ex("UPDATE q_line SET tier=? WHERE id=?", (tier, ln["id"]))
        if ln and ln["start_date"] and not failed:
            continue
        exclude = _held(acc["id"])
        for o in _active_lines(acc["id"]):
            if o["code"] != code:
                exclude |= {c["symbol"] for c in json.loads(o["cands"])}
        name = (db.q1("SELECT name FROM board WHERE code=?", (code,)) or {}).get("name") or code
        try:
            if fetch:
                sectors.bars(code)
            cands, info = select(code, T, acc["user_id"], exclude)
        except Exception as e:      # noqa: BLE001
            log.warning("主线选股失败 %s：%s", code, e)
            cands, info = [], {"error": f"选股失败：{e}"[:120]}
        if ln:                                          # 上次选股失败的补选：开始日期不变；“重新开始”的从今天算
            db.ex("UPDATE q_line SET start_date=?, tier=?, cands=?, info=? WHERE id=?",
                  (ln["start_date"] or T, tier, json.dumps(cands, ensure_ascii=False), json.dumps(info, ensure_ascii=False), ln["id"]))
        else:
            db.ex("INSERT INTO q_line(account_id,code,name,tier,start_date,cands,info) VALUES(?,?,?,?,?,?,?)",
                  (acc["id"], code, name, tier, T, json.dumps(cands, ensure_ascii=False), json.dumps(info, ensure_ascii=False)))
        n += 1
    return n


def restart_line(line_id):
    """重新开始：下一次结算时重新取成分、重新定候选，买入窗口重新算 10 天。已有持仓不动。"""
    ln = db.q1("SELECT * FROM q_line WHERE id=? AND end_date IS NULL", (line_id,))
    if not ln:
        raise QuantError("没有这条进行中的主线")
    db.ex("UPDATE q_line SET start_date=NULL WHERE id=?", (line_id,))
    db.ex("UPDATE q_order SET status='cancelled', note='主线重新开始' WHERE line_id=? AND side='buy' AND status='open'", (line_id,))
    return True


# ---------------- 删除板块：当天立即卖出 ----------------
def _session(now):
    t = now.time()
    if not market.is_trading_day(now.date()):
        return "closed"
    if dt.time(9, 30) <= t < dt.time(11, 30) or dt.time(13, 0) <= t < dt.time(15, 0):
        return "open"
    if dt.time(11, 30) <= t < dt.time(13, 0):
        return "lunch"
    return "pre" if t < dt.time(9, 30) else "closed"


def _t1_locked(acc, pos, today):
    """T+1：今天买入的非自选股今天不能卖。自选股用户有底仓，可以 T+0。"""
    if pos["buy_date"] != today:
        return False
    return not db.q1("SELECT 1 FROM watchlist WHERE user_id=? AND symbol=?", (acc["user_id"], pos["symbol"]))


def impact(user_id, code):
    """删除这个板块会卖出哪些持仓（给删除前的确认弹窗）。"""
    acc = account()
    if not acc or acc["user_id"] != user_id:
        return []
    ln = db.q1("SELECT id FROM q_line WHERE account_id=? AND code=? AND end_date IS NULL", (acc["id"], code))
    if not ln:
        return []
    return [{"symbol": p["symbol"], "name": _name(p["symbol"]), "shares": p["shares"]}
            for p in db.q("SELECT * FROM q_pos WHERE account_id=? AND line_id=?", (acc["id"], ln["id"]))]


def on_sector_deleted(user_id, code, now=None):
    """管理员删掉板块：结束主线、撤掉它的买单，持仓立即卖出（盘中按实时价）。返回每只的处理结果。"""
    acc = account()
    if not acc or acc["user_id"] != user_id:
        return []
    with _lock:
        ln = db.q1("SELECT * FROM q_line WHERE account_id=? AND code=? AND end_date IS NULL", (acc["id"], code))
        if not ln:
            return []
        now = now or market.now()
        today = str(now.date())
        sess = _session(now)
        pos = db.q("SELECT * FROM q_pos WHERE account_id=? AND line_id=?", (acc["id"], ln["id"]))
        quotes_ = {}
        if sess == "open" and pos:
            try:
                from . import quotes
                quotes_ = quotes.get([p["symbol"] for p in pos])
            except Exception as e:      # noqa: BLE001
                log.warning("删除主线时取实时价失败：%s", e)
        out = []
        with db.tx() as cx:
            cx.execute("UPDATE q_line SET end_date=? WHERE id=?", (today, ln["id"]))
            cx.execute("UPDATE q_order SET status='cancelled', note='主线已删除' WHERE line_id=? AND status='open'", (ln["id"],))
            cash = acc["cash"]
            reason = f"删除主线「{ln['name']}」，立即卖出"
            for p in pos:
                q = quotes_.get(p["symbol"]) or {}
                px = q.get("price")
                dl = _down_limit(p["symbol"], q["prev_close"], _name(p["symbol"])) if q.get("prev_close") else None
                if _t1_locked(acc, p, today):
                    cx.execute("INSERT INTO q_order(account_id,plan_date,exec_date,symbol,line_id,side,kind,price_type,qty,reason,updated_at) "
                               "VALUES(?,?,?,?,?,?,?,?,?,?,datetime('now','localtime'))",
                               (acc["id"], today, next_trading_day(today), p["symbol"], ln["id"], "sell", "all", "open", p["shares"],
                                f"{reason}（今天买入的非自选股 T+1，次日开盘卖）"))
                    out.append({"symbol": p["symbol"], "status": "queued", "exec_date": next_trading_day(today), "price_type": "open", "t1": True})
                    continue
                if sess == "open" and px and not q.get("halted") and not (dl and px <= dl + 1e-9):
                    cash += _sell(cx, acc, p, p["shares"], px, today, reason + "（实时价）", True, now.strftime("%H:%M:%S"))
                    out.append({"symbol": p["symbol"], "status": "sold", "price": px})
                    continue
                if sess == "lunch":
                    exec_d, pt, note = today, "pm_open", "13:00 开盘价"
                elif sess == "pre":
                    exec_d, pt, note = today, "open", "今天开盘价"
                else:
                    exec_d, pt, note = (today if sess == "open" else next_trading_day(today)), "open", "下一个交易时段开盘价"
                    if sess == "open":            # 盘中卖不出（跌停 / 停牌 / 取不到价）：次日开盘卖
                        exec_d, note = next_trading_day(today), "跌停或停牌卖不出，次日开盘价"
                cx.execute("INSERT INTO q_order(account_id,plan_date,exec_date,symbol,line_id,side,kind,price_type,qty,reason,updated_at) "
                           "VALUES(?,?,?,?,?,?,?,?,?,?,datetime('now','localtime'))",
                           (acc["id"], today, exec_d, p["symbol"], ln["id"], "sell", "all", pt, p["shares"], f"{reason}（{note}）"))
                out.append({"symbol": p["symbol"], "status": "queued", "exec_date": exec_d, "price_type": pt})
            cx.execute("UPDATE q_account SET cash=? WHERE id=?", (cash, acc["id"]))
        return out


# ---------------- 盘中撮合（交易时段每分钟一次，模拟真实挂单） ----------------
def tick(now=None):
    """交易时段内检查当天的挂单：
    - 卖单：前一天收盘后定的，按今天开盘价成交（集合竞价市价单）；开盘跌停的，等价格离开跌停价后按当时价格成交；
      午休删除主线留下的（pm_open），13:00 以后按当时价格成交。
    - 买单（限价）：开盘价 ≤ 限价按开盘价成交；盘中最低价碰到限价按限价成交（一字板不算）。除权日限价按昨收比例换算。
    成交立即入账，记下成交时间。返回成交笔数。"""
    from . import quotes
    now = now or market.now()
    if _session(now) != "open":
        return {"skipped": "不在交易时段"}
    acc = account()
    if not acc:
        return {"skipped": "没有账户"}
    today, tm = str(now.date()), now.strftime("%H:%M:%S")
    with _lock:
        orders = db.q("SELECT * FROM q_order WHERE account_id=? AND status='open' AND exec_date<=? ORDER BY side DESC, id", (acc["id"], today))
        db.put_setting("quant_tick_last", json.dumps({"at": f"{today} {tm}", "orders": len(orders)}))
        if not orders:
            return {"trades": 0}
        qs = quotes.get(sorted({o["symbol"] for o in orders}))
        n = 0
        with db.tx() as cx:
            cash = db.q1("SELECT cash FROM q_account WHERE id=?", (acc["id"],))["cash"]
            n_pos = cx.execute("SELECT COUNT(*) FROM q_pos WHERE account_id=?", (acc["id"],)).fetchone()[0]
            for o in orders:
                q = qs.get(o["symbol"]) or {}
                if q.get("halted") or not q.get("price") or not q.get("prev_close") or not q.get("open"):
                    continue
                if o["side"] == "sell":
                    p = db.q1("SELECT * FROM q_pos WHERE account_id=? AND symbol=?", (acc["id"], o["symbol"]))
                    if not p:
                        cx.execute("UPDATE q_order SET status='void', note='已无持仓' WHERE id=?", (o["id"],))
                        continue
                    if _t1_locked(acc, p, today):
                        continue                                # 今天买的非自选股：T+1，明天再卖
                    dl = _down_limit(o["symbol"], q["prev_close"], _name(o["symbol"]))
                    if o["price_type"] == "pm_open":
                        if now.time() < dt.time(13, 0) or q["price"] <= dl + 1e-9:
                            continue
                        px, how = q["price"], "13:00 后实时价"
                    elif o["exec_date"] == today and q["open"] > dl + 1e-9:
                        px, how = q["open"], "开盘价"             # 开盘前就挂着的市价卖单：按集合竞价开盘价成交
                    elif q["price"] > dl + 1e-9:
                        px, how = q["price"], "实时价"
                    else:
                        continue                            # 还在跌停价上，卖不出
                    qty = p["shares"] if o["kind"] == "all" else min(p["shares"], int(o["qty"] or 0))
                    if qty <= 0:
                        cx.execute("UPDATE q_order SET status='void' WHERE id=?", (o["id"],))
                        continue
                    before = cash
                    cash += _sell(cx, dict(acc), p, qty, px, today, o["reason"], True, tm)
                    if o["kind"] == "half":
                        cx.execute("UPDATE q_pos SET cut=1 WHERE account_id=? AND symbol=?", (acc["id"], o["symbol"]))
                    cx.execute("UPDATE q_order SET status='filled', note=?, updated_at=datetime('now','localtime') WHERE id=?",
                               (f"{tm} 按{how}成交 {qty} 股 @ {px:.2f}，到账 {cash - before:,.0f}", o["id"]))
                    n += 1
                    continue
                if o["exec_date"] != today:
                    continue
                if db.q1("SELECT 1 FROM q_pos WHERE account_id=? AND symbol=?", (acc["id"], o["symbol"])):
                    cx.execute("UPDATE q_order SET status='expired', note='已持有' WHERE id=?", (o["id"],))
                    continue
                pb = _prev_bar(o["symbol"], today)
                lim = o["lim_raw"]
                if pb and pb["close"] and abs(q["prev_close"] / pb["close"] - 1) > 0.002:
                    lim = round(lim * q["prev_close"] / pb["close"], 2)       # 今天除权：限价按除权参考价换算
                lo, hi = q.get("low") or q["price"], q.get("high") or q["price"]
                if q["open"] <= lim:
                    px = q["open"]
                elif lo <= lim and hi > lo:
                    px = lim
                else:
                    continue
                if n_pos >= P["max_pos"]:
                    cx.execute("UPDATE q_order SET status='expired', note='持仓已满 15 只' WHERE id=?", (o["id"],))
                    continue
                sh = int(o["budget"] / px / LOT) * LOT
                while sh > 0 and sh * px + _fee(sh * px, False, False) > cash:
                    sh -= LOT
                if sh <= 0:
                    cx.execute("UPDATE q_order SET status='expired', note='现金不足' WHERE id=?", (o["id"],))
                    continue
                amt = sh * px
                fee = _fee(amt, False, False)
                cash -= amt + fee
                cx.execute("INSERT INTO q_pos(account_id,symbol,line_id,shares,cost_total,buy_date,buy_px,age,cut,last_px,last_adj) "
                           "VALUES(?,?,?,?,?,?,?,0,0,?,NULL)", (acc["id"], o["symbol"], o["line_id"], sh, amt + fee, today, px, q["price"]))
                n_pos += 1
                _trade(cx, acc["id"], today, o["symbol"], o["line_id"], "buy", sh, px, fee, 0.0, o["reason"], tm)
                cx.execute("UPDATE q_order SET status='filled', note=?, updated_at=datetime('now','localtime') WHERE id=?",
                           (f"{tm} {'开盘价低于限价，按开盘价' if px == q['open'] else '盘中碰到限价，按限价'}成交 {sh} 股 @ {px:.2f}", o["id"]))
                ln = db.q1("SELECT cands FROM q_line WHERE id=?", (o["line_id"],))
                if ln:
                    cs = json.loads(ln["cands"])
                    for c in cs:
                        if c["symbol"] == o["symbol"]:
                            c["bought"] = today
                    cx.execute("UPDATE q_line SET cands=? WHERE id=?", (json.dumps(cs, ensure_ascii=False), o["line_id"]))
                n += 1
            cx.execute("UPDATE q_account SET cash=? WHERE id=?", (cash, acc["id"]))
        return {"trades": n}


# ---------------- 收盘结算 ----------------
def _pm_open_price(symbol, date):
    """当天 13:00 之后第一分钟的价格（腾讯 1 分钟线）。"""
    r = db.q1("SELECT open FROM minute_bar WHERE symbol=? AND freq='m1' AND dt>=? ORDER BY dt LIMIT 1", (symbol, f"{date} 13:01"))
    if r:
        return r["open"]
    try:
        import httpx
        from . import minutes
        code, ex = symbol.split(".")
        js = httpx.get(minutes.URL, params={"param": f"{ex.lower()}{code},m1,,320"}, timeout=10,
                       headers={"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"}).json()
        for _, _, t, o, *_ in minutes.parse(symbol, "m1", js):
            if t >= f"{date} 13:01":
                return o
    except Exception as e:      # noqa: BLE001
        log.info("取 13:00 开盘价失败 %s：%s", symbol, e)
    return None


def _universe(acc):
    s = _held(acc["id"])
    s |= {r["symbol"] for r in db.q("SELECT DISTINCT symbol FROM q_order WHERE account_id=? AND status='open'", (acc["id"],))}
    for ln in _active_lines(acc["id"]):
        s |= {c["symbol"] for c in json.loads(ln["cands"]) if not c.get("bought")}
    return s


def settle(T=None, fetch=True, force=False):
    """收盘结算 T 日。返回 {"date", "nav", "n_pos", "trades", "orders", "note"}；已结算过返回 skipped。"""
    T = str(T or store.expected_date())
    if not market.is_trading_day(dt.date.fromisoformat(T)):
        return {"skipped": "非交易日"}
    if T > str(store.expected_date()):
        return {"skipped": "还没收盘（15:30 以后才有当天日K）"}
    with _lock:
        acc = ensure_account(T)
        if db.q1("SELECT 1 FROM q_nav WHERE account_id=? AND date=?", (acc["id"], T)) and not force:
            return {"skipped": f"{T} 已结算过，不用重复结算"}
        if fetch:
            from . import sectors
            codes = set(sectors.tiers_of(acc["user_id"])) | {ln["code"] for ln in _active_lines(acc["id"])}
            for attempt in (0, 1):                      # 板块日K缺当天：买入闸门和“板块退潮”都没法判断，隔 20 秒再拉一次
                for code in codes:
                    try:
                        sectors.bars(code)
                    except Exception as e:      # noqa: BLE001
                        log.warning("板块日K失败 %s：%s", code, e)
                codes = {c for c in codes if not board_closes(c, T).index[-1:].isin([T]).any()}
                if not codes or attempt:
                    break
                time.sleep(20)
            if codes:
                log.warning("板块日K缺 %s：%s（这些主线今天不挂买单、不判断板块退潮）", T, ",".join(sorted(codes)))
            for f in (fetch_index, lambda: sectors.bars(sectors.HS300)):
                try:
                    f()
                except Exception as e:      # noqa: BLE001
                    log.warning("指数日K失败：%s", e)
            fetch_bars(_universe(acc))
        _end_removed(acc, T)
        acc = account()
        res = _execute(acc, T)
        n_new = sync_lines(acc, T, fetch)
        if fetch and n_new:
            fetch_bars(_universe(account()))
        acc = account()
        plan = _plan(acc, T)
        return {"date": T, **res, "orders": plan, "new_lines": n_new}


def recheck_buys(T):
    """复查 T 日收盘时补撮合的买单（2026-12-03 修复：之前限价按挂单时存的后复权价换算，东方财富和腾讯的后复权基数不同，
    会把限价算高、误成交）。按现在的规则（挂单限价 × 复权系数变化）重新判断：没碰到限价的撤回——删成交和持仓、退回现金、
    挂单记为未成交，重新估值当天净值并重新生成下一交易日计划。返回撤回的 [股票代码]。"""
    acc = account()
    if not acc:
        return []
    undone = []
    with _lock:
        with db.tx() as cx:
            for t in db.q("SELECT * FROM q_trade WHERE account_id=? AND date=? AND side='buy' AND time=''", (acc["id"], T)):
                o = db.q1("SELECT * FROM q_order WHERE account_id=? AND symbol=? AND exec_date=? AND side='buy' AND status='filled'",
                          (acc["id"], t["symbol"], T))
                b = _bar(t["symbol"], T)
                p = db.q1("SELECT * FROM q_pos WHERE account_id=? AND symbol=? AND buy_date=?", (acc["id"], t["symbol"], T))
                if not o or not b or not p or p["shares"] != t["shares"]:
                    continue
                k = _adj_change(t["symbol"], o["plan_date"], T) if o["price_type"] == "limit" else None
                lim = round(o["lim_raw"] / k, 2) if k else o["lim_raw"]
                if b["low"] <= lim and b["high"] > b["low"]:
                    continue                                   # 确实碰到了限价，成交没问题
                cx.execute("DELETE FROM q_pos WHERE account_id=? AND symbol=?", (acc["id"], t["symbol"]))
                cx.execute("DELETE FROM q_trade WHERE id=?", (t["id"],))
                cx.execute("UPDATE q_account SET cash=cash+? WHERE id=?", (t["amount"] + t["fee"], acc["id"]))
                cx.execute("UPDATE q_order SET status='expired', note=?, updated_at=datetime('now','localtime') WHERE id=?",
                           (f"最低 {b['low']:.2f} 没碰到限价 {lim:.2f}（复查撤回：之前限价换算有误、误按 {t['price']:.2f} 成交）", o["id"]))
                cx.execute("UPDATE q_nav SET fees=MAX(fees-?,0) WHERE account_id=? AND date=?", (t["fee"], acc["id"], T))
                ln = db.q1("SELECT cands FROM q_line WHERE id=?", (t["line_id"],))
                if ln:
                    cs = json.loads(ln["cands"])
                    for c in cs:
                        if c["symbol"] == t["symbol"] and c.get("bought") == T:
                            c["bought"] = None
                    cx.execute("UPDATE q_line SET cands=? WHERE id=?", (json.dumps(cs, ensure_ascii=False), t["line_id"]))
                undone.append(t["symbol"])
                log.warning("复查撤回误成交 %s %s：%s 股 @ %.2f（限价 %.2f，最低 %.2f）", T, t["symbol"], t["shares"], t["price"], lim, b["low"])
        if undone:
            acc = account()
            mv = 0.0
            for p in db.q("SELECT * FROM q_pos WHERE account_id=?", (acc["id"],)):
                b = _bar(p["symbol"], T)
                mv += p["shares"] * ((b["close"] if b else p["last_px"]) or 0)
            n_pos = db.q1("SELECT COUNT(*) n FROM q_pos WHERE account_id=?", (acc["id"],))["n"]
            hs = db.q1("SELECT close FROM board_bar WHERE code='IDX000300' AND date=?", (T,))
            db.ex("UPDATE q_nav SET nav=?, cash=?, mv=?, n_pos=?, hs300=COALESCE(hs300, ?) WHERE account_id=? AND date=?",
                  (acc["cash"] + mv, acc["cash"], mv, n_pos, hs["close"] if hs else None, acc["id"], T))
            db.ex("DELETE FROM q_order WHERE account_id=? AND plan_date=? AND status='open'", (acc["id"], T))
            _plan(acc, T)
    return undone


def _end_removed(acc, T):
    """板块已不在热点列表里、但主线还没结束的（没走删除接口），按下一交易日开盘价卖出。"""
    from . import sectors
    watch = set(sectors.tiers_of(acc["user_id"]))
    for ln in _active_lines(acc["id"]):
        if ln["code"] in watch:
            continue
        with db.tx() as cx:
            cx.execute("UPDATE q_line SET end_date=? WHERE id=?", (T, ln["id"]))
            cx.execute("UPDATE q_order SET status='cancelled', note='主线已删除' WHERE line_id=? AND status='open' AND side='buy'", (ln["id"],))
            for p in db.q("SELECT * FROM q_pos WHERE account_id=? AND line_id=?", (acc["id"], ln["id"])):
                if db.q1("SELECT 1 FROM q_order WHERE account_id=? AND symbol=? AND side='sell' AND status='open'", (acc["id"], p["symbol"])):
                    continue
                cx.execute("INSERT INTO q_order(account_id,plan_date,exec_date,symbol,line_id,side,kind,price_type,qty,reason,updated_at) "
                           "VALUES(?,?,?,?,?,?,?,?,?,?,datetime('now','localtime'))",
                           (acc["id"], T, next_trading_day(T), p["symbol"], ln["id"], "sell", "all", "open", p["shares"],
                            f"主线「{ln['name']}」已删除，开盘卖出"))


def _bar(symbol, T):
    return db.q1("SELECT * FROM q_bar WHERE symbol=? AND date=?", (symbol, T))


def _prev_bar(symbol, T):
    return db.q1("SELECT * FROM q_bar WHERE symbol=? AND date<? ORDER BY date DESC LIMIT 1", (symbol, T))


def _execute(acc, T):
    """执行 T 日到期的挂单（先卖后买）、公司行为、持有天数、估值，写当天净值。"""
    nt, fees_day, notes = 0, 0.0, []
    first = not db.q1("SELECT 1 FROM q_nav WHERE account_id=? AND date=?", (acc["id"], T))     # 强制重算时不重复计息、不重复加天数
    with db.tx() as cx:
        cash = acc["cash"]
        last = db.q1("SELECT date FROM q_nav WHERE account_id=? AND date<? ORDER BY date DESC LIMIT 1", (acc["id"], T))
        if last and first:
            cash += max(cash, 0) * P["cash_yield"] / 244
        # 1) 公司行为：后复权因子跳变
        for p in db.q("SELECT * FROM q_pos WHERE account_id=?", (acc["id"],)) if first else []:
            b, pb = _bar(p["symbol"], T), _prev_bar(p["symbol"], T)
            if not b or not b["hfq"] or not b["close"] or not pb or p["buy_date"] >= T:
                continue                                   # 没有后复权数据：当天不识别除权；当天买的不算
            adj = b["hfq"] / b["close"]
            k = _adj_change(p["symbol"], pb["date"], T) or 1.0
            if k > 1.002:
                if k >= 1.2:
                    cx.execute("UPDATE q_pos SET shares=? WHERE account_id=? AND symbol=?", (int(round(p["shares"] * k)), acc["id"], p["symbol"]))
                    notes.append(f"{_name(p['symbol'])} 送转 ×{k:.2f}")
                else:
                    div = p["shares"] * (p["last_px"] or b["close"]) * (1 - 1 / k)
                    cash += div
                    notes.append(f"{_name(p['symbol'])} 分红 {div:,.0f} 元")
            cx.execute("UPDATE q_pos SET last_adj=? WHERE account_id=? AND symbol=?", (adj, acc["id"], p["symbol"]))
        # 2) 卖单
        acc_d = dict(acc)
        for o in db.q("SELECT * FROM q_order WHERE account_id=? AND exec_date<=? AND status='open' AND side='sell' ORDER BY id", (acc["id"], T)):
            p = db.q1("SELECT * FROM q_pos WHERE account_id=? AND symbol=?", (acc["id"], o["symbol"]))
            if not p:
                cx.execute("UPDATE q_order SET status='void', note='已无持仓' WHERE id=?", (o["id"],))
                continue
            if _t1_locked(acc, p, T):
                cx.execute("UPDATE q_order SET exec_date=?, note=? WHERE id=?", (next_trading_day(T), "今天买入的非自选股 T+1，顺延", o["id"]))
                continue
            b, pb = _bar(o["symbol"], T), _prev_bar(o["symbol"], T)
            dl = _down_limit(o["symbol"], pb["close"], _name(o["symbol"])) if pb else None
            if not b or not b["vol"] or (dl and b["open"] <= dl + 1e-9):
                nd = next_trading_day(T)
                cx.execute("UPDATE q_order SET exec_date=?, note=? WHERE id=?", (nd, "停牌或开盘跌停，顺延", o["id"]))
                continue
            if o["price_type"] == "pm_open":
                px, slip = _pm_open_price(o["symbol"], T) or b["open"], True
            else:                                       # 开盘市价卖（盘中没检查到的，收盘时按日K开盘价补）
                px, slip = b["open"], True
            qty = p["shares"] if o["kind"] == "all" else min(p["shares"], int(o["qty"] or 0))
            if qty <= 0:
                cx.execute("UPDATE q_order SET status='void' WHERE id=?", (o["id"],))
                continue
            before = cash
            cash += _sell(cx, acc_d, p, qty, px, T, o["reason"], slip)
            fees_day += _fee(qty * px, True, slip)
            nt += 1
            if o["kind"] == "half":
                cx.execute("UPDATE q_pos SET cut=1 WHERE account_id=? AND symbol=?", (acc["id"], o["symbol"]))
            cx.execute("UPDATE q_order SET status='filled', note=?, updated_at=datetime('now','localtime') WHERE id=?",
                       (f"成交 {qty} 股 @ {px:.2f}，到账 {cash - before:,.0f}", o["id"]))
        # 3) 买单（限价）
        n_pos = cx.execute("SELECT COUNT(*) FROM q_pos WHERE account_id=?", (acc["id"],)).fetchone()[0]
        cx.execute("UPDATE q_order SET status='expired', note='过期未执行' WHERE account_id=? AND side='buy' AND status='open' AND exec_date<?", (acc["id"], T))
        for o in db.q("SELECT * FROM q_order WHERE account_id=? AND exec_date=? AND status='open' AND side='buy' ORDER BY id", (acc["id"], T)):
            b = _bar(o["symbol"], T)
            held = db.q1("SELECT 1 FROM q_pos WHERE account_id=? AND symbol=?", (acc["id"], o["symbol"]))
            if held or not b or not b["vol"]:
                cx.execute("UPDATE q_order SET status='expired', note=? WHERE id=?", ("已持有" if held else "停牌，未成交", o["id"]))
                continue
            k = _adj_change(o["symbol"], o["plan_date"], T) if o["price_type"] == "limit" else None
            lim = round(o["lim_raw"] / k, 2) if k else o["lim_raw"]
            if not (b["low"] <= lim and b["high"] > b["low"]):
                cx.execute("UPDATE q_order SET status='expired', note=? WHERE id=?", (f"最低 {b['low']:.2f} 没碰到限价 {lim:.2f}", o["id"]))
                continue
            if n_pos >= P["max_pos"]:
                cx.execute("UPDATE q_order SET status='expired', note='持仓已满 15 只' WHERE id=?", (o["id"],))
                continue
            px = min(b["open"], lim)
            sh = int(o["budget"] / px / LOT) * LOT
            while sh > 0 and sh * px + _fee(sh * px, False, False) > cash:
                sh -= LOT
            if sh <= 0:
                cx.execute("UPDATE q_order SET status='expired', note='现金不足' WHERE id=?", (o["id"],))
                continue
            amt = sh * px
            fee = _fee(amt, False, False)
            cash -= amt + fee
            fees_day += fee
            nt += 1
            cx.execute("INSERT INTO q_pos(account_id,symbol,line_id,shares,cost_total,buy_date,buy_px,age,cut,last_px,last_adj) VALUES(?,?,?,?,?,?,?,0,0,?,?)",
                       (acc["id"], o["symbol"], o["line_id"], sh, amt + fee, T, px, b["close"], b["hfq"] / b["close"] if b["hfq"] else None))
            n_pos += 1
            _trade(cx, acc["id"], T, o["symbol"], o["line_id"], "buy", sh, px, fee, 0.0, o["reason"])
            cx.execute("UPDATE q_order SET status='filled', note=?, updated_at=datetime('now','localtime') WHERE id=?",
                       (f"成交 {sh} 股 @ {px:.2f}", o["id"]))
            ln = db.q1("SELECT cands FROM q_line WHERE id=?", (o["line_id"],))
            if ln:
                cs = json.loads(ln["cands"])
                for c in cs:
                    if c["symbol"] == o["symbol"]:
                        c["bought"] = T
                cx.execute("UPDATE q_line SET cands=? WHERE id=?", (json.dumps(cs, ensure_ascii=False), o["line_id"]))
        # 4) 持有天数 + 估值
        if first:
            cx.execute("UPDATE q_pos SET age=age+1 WHERE account_id=? AND buy_date<?", (acc["id"], T))
        mv = 0.0
        for p in db.q("SELECT * FROM q_pos WHERE account_id=?", (acc["id"],)):
            b = _bar(p["symbol"], T)
            px = b["close"] if b else p["last_px"]
            cx.execute("UPDATE q_pos SET last_px=? WHERE account_id=? AND symbol=?", (px, acc["id"], p["symbol"]))
            mv += p["shares"] * (px or 0)
        n_pos = cx.execute("SELECT COUNT(*) FROM q_pos WHERE account_id=?", (acc["id"],)).fetchone()[0]
        hs = db.q1("SELECT close FROM board_bar WHERE code='IDX000300' AND date=?", (T,))
        sh_ = db.q1("SELECT close FROM board_bar WHERE code=? AND date=?", (SH, T))
        cx.execute("INSERT OR REPLACE INTO q_nav(account_id,date,nav,cash,mv,n_pos,fees,hs300,sh,note) VALUES(?,?,?,?,?,?,?,?,?,?)",
                   (acc["id"], T, cash + mv, cash, mv, n_pos, fees_day, hs["close"] if hs else None, sh_["close"] if sh_ else None, "；".join(notes)))
        cx.execute("UPDATE q_account SET cash=? WHERE id=?", (cash, acc["id"]))
    return {"nav": cash + mv, "n_pos": n_pos, "trades": nt, "note": "；".join(notes)}


def _factor_ok(g, n=25):
    """近 n 天后复权系数（后复权 / 不复权）是否连贯：只会在除权日变大，变小说明混了不同来源的数据。"""
    t = g.tail(n)
    if t.empty or not t.hfq.notna().all():
        return False
    f = (t.hfq.astype(float) / t.close.astype(float)).to_numpy()
    return bool((f[1:] >= f[:-1] * 0.998).all())


def _basis(g):
    """算均线用的序列和当天的复权系数：近 25 天后复权齐全且连贯就用后复权，否则用不复权（当天不识别除权）。"""
    if not g.empty and _factor_ok(g):
        return g.hfq.astype(float), float(g.hfq.iloc[-1]) / float(g.close.iloc[-1])
    if not g.empty and g.hfq.tail(25).notna().all():
        log.warning("后复权系数不连贯（混了不同来源）%s，按不复权算", g.attrs.get("symbol", ""))
        health.mark("hfq", "est", "后复权数据混了不同来源，均线按不复权算")
    return g.close.astype(float), 1.0


def _adj_change(symbol, d0, d1):
    """d0 → d1 的复权系数变化（> 1 表示中间除权）；两天都用库里当前这批数据（同一来源）。取不到或不合理返回 None。"""
    a = db.q1("SELECT close, hfq FROM q_bar WHERE symbol=? AND date=?", (symbol, d0))
    b = db.q1("SELECT close, hfq FROM q_bar WHERE symbol=? AND date=?", (symbol, d1))
    if not a or not b or not a["hfq"] or not b["hfq"] or not a["close"] or not b["close"]:
        return None
    k = (b["hfq"] / b["close"]) / (a["hfq"] / a["close"])
    if k < 0.998 or k > 3.5:
        log.warning("复权系数变化不合理 %s %s→%s：%.4f，忽略", symbol, d0, d1, k)
        return None
    return k


def _ma(series, n):
    s = series.dropna()
    return float(s.tail(n).mean()) if len(s) >= n else None


def _plan(acc, T):
    """生成下一交易日的计划：持仓的卖出判断、各主线的 10 日线限价买单。返回计划条数。"""
    N = next_trading_day(T)
    nav = db.q1("SELECT nav FROM q_nav WHERE account_id=? AND date=?", (acc["id"], T))["nav"]
    rows = []
    lines = {ln["id"]: ln for ln in db.q("SELECT * FROM q_line WHERE account_id=?", (acc["id"],))}
    pending_sell = {r["symbol"] for r in db.q("SELECT symbol FROM q_order WHERE account_id=? AND side='sell' AND status='open'", (acc["id"],))}
    positions = db.q("SELECT * FROM q_pos WHERE account_id=?", (acc["id"],))
    for p in positions:
        if p["symbol"] in pending_sell:
            continue
        g = bars(p["symbol"], T)
        if g.empty or g.date.iloc[-1] != T:
            continue                                    # 停牌：当天不判断
        c = float(g.close.iloc[-1])
        h, _ = _basis(g)
        m_cut, m_clear = _ma(h, P["cut_ma"]), _ma(h, P["clear_ma"])        # 减半线（5 日）、离场线（10 日）
        ln = lines.get(p["line_id"])
        bs = board_state(ln["code"], T) if ln else None
        kind, why = None, None
        hc = float(h.iloc[-1])
        if c * p["shares"] <= p["cost_total"] * (1 + P["stop"]):
            kind, why = "all", "收盘低于成本 10%，止损"
        elif p["age"] + 1 >= P["hold"]:
            kind, why = "all", f"持有满 {P['hold']} 个交易日"
        elif p["age"] >= 1:
            if m_clear and hc < m_clear:
                kind, why = "all", f"收盘跌破 {P['clear_ma']} 日线，离场"
            elif bs and bs[0] < bs[1]:
                kind, why = "all", f"板块「{ln['name']}」跌破 10 日线（退潮），清仓"
            elif not p["cut"] and m_cut:
                if not p["armed"]:
                    if hc >= m_cut:                                   # 买入后先站上 5 日线，之后跌破才算“破 5”
                        db.ex("UPDATE q_pos SET armed=1 WHERE account_id=? AND symbol=?", (acc["id"], p["symbol"]))
                elif hc < m_cut and int(p["shares"] / 2 / LOT) * LOT > 0:
                    kind, why = "half", f"收盘跌破 {P['cut_ma']} 日线，先卖一半"
        if kind:
            qty = p["shares"] if kind == "all" else int(p["shares"] / 2 / LOT) * LOT
            rows.append((acc["id"], T, N, p["symbol"], p["line_id"], "sell", kind, "open", None, None, qty, None, why))
    held = {p["symbol"] for p in positions}
    slots = P["max_pos"] - len(held) + len([r for r in rows if r[6] == "all"])
    for ln in _active_lines(acc["id"]):
        if not ln["start_date"]:
            continue
        k = days_since(ln["start_date"], T)
        if k >= P["window"]:
            continue
        bs = board_state(ln["code"], T)
        if not bs or bs[0] < bs[1]:
            continue                                    # 板块在 10 日线下方（或没有数据）：不挂
        for cnd in json.loads(ln["cands"]):
            s = cnd["symbol"]
            if cnd.get("bought") or s in held or slots <= 0:
                continue
            g = bars(s, T)
            if len(g) < 20 or g.date.iloc[-1] != T or "ST" in _name(s).upper():
                continue
            hs, adj = _basis(g)
            ma = _ma(hs, P["ma"])
            if not ma:
                continue
            lim_adj = ma * (1 + P["touch"])
            lim_raw = round(lim_adj / adj, 2)
            ptype = "limit" if adj != 1.0 else "limit_raw"           # limit_raw：均线按不复权算的，执行时直接用不复权限价
            adv = float(g.amount.tail(20).mean())
            budget = min(nav * P["slot"], adv * P["adv_cap"])
            qty = int(budget / lim_raw / LOT) * LOT
            if qty <= 0:
                continue
            why = (f"主线「{ln['name']}」{cnd['src']}股：近 20 日涨 {cnd['r20'] * 100:.1f}%、换手 {cnd['turn5']:.1f}%，"
                   f"10 日线限价 {lim_raw:.2f}（窗口还剩 {P['window'] - k} 天）")
            rows.append((acc["id"], T, N, s, ln["id"], "buy", "limit", ptype, lim_adj, lim_raw, qty, budget, why))
            held.add(s)
            slots -= 1
    with db.tx() as cx:
        cx.execute("UPDATE q_order SET status='expired', note='过期' WHERE account_id=? AND side='buy' AND status='open' AND exec_date<=?", (acc["id"], T))
        cx.executemany("INSERT INTO q_order(account_id,plan_date,exec_date,symbol,line_id,side,kind,price_type,lim_adj,lim_raw,qty,budget,reason,updated_at) "
                       "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,datetime('now','localtime'))", rows)
    return len(rows)


# ---------------- 页面数据 ----------------

def _fx(*lists):
    """给页面上的股票加因子分（只标注；取不到不影响页面）。"""
    try:
        from . import factors
        for rows in lists:
            factors.attach(rows)
    except Exception as e:      # noqa: BLE001
        log.info("因子分没加上：%s", e)


def view():
    acc = account()
    if not acc:
        return {"account": None, "params": P, "manual": json.loads(db.get_setting("quant_last_manual") or "null")}
    navs = db.q("SELECT * FROM q_nav WHERE account_id=? ORDER BY date", (acc["id"],))
    for n in navs:                          # 结算时沪深300 当天日K还没到的，后来补上了就用补上的
        if not n["hs300"]:
            r = db.q1("SELECT close FROM board_bar WHERE code='IDX000300' AND date=?", (n["date"],))
            if r:
                n["hs300"] = r["close"]
    last = navs[-1] if navs else None
    prev = navs[-2] if len(navs) > 1 else None
    T = last["date"] if last else str(store.expected_date())
    hs0 = next((n["hs300"] for n in navs if n["hs300"]), None)
    nav_series = [[n["date"], round(n["nav"] / acc["init_cash"], 5), round(n["hs300"] / hs0, 5) if hs0 and n["hs300"] else None] for n in navs]
    shs = board_closes(SH, T).tail(250)
    bear = None
    if len(shs) >= 250:
        bear = {"close": float(shs.iloc[-1]), "ma250": float(shs.mean()), "bear": bool(shs.iloc[-1] < shs.mean()), "date": shs.index[-1]}
    lines = []
    for ln in db.q("SELECT * FROM q_line WHERE account_id=? ORDER BY end_date IS NOT NULL, tier, start_date DESC, id DESC LIMIT 40", (acc["id"],)):
        bs = board_state(ln["code"], T)
        k = days_since(ln["start_date"], T) if ln["start_date"] else None
        lines.append({"id": ln["id"], "code": ln["code"], "name": ln["name"], "tier": ln["tier"], "start": ln["start_date"],
                      "end": ln["end_date"], "left": None if k is None else max(0, P["window"] - k),
                      "board": {"close": bs[0], "ma10": bs[1], "dist": bs[0] / bs[1] - 1} if bs else None,
                      "cands": json.loads(ln["cands"]), "info": json.loads(ln["info"] or "{}")})
    pos = []
    for p in db.q("SELECT * FROM q_pos WHERE account_id=? ORDER BY buy_date", (acc["id"],)):
        g = bars(p["symbol"], T)
        h, adj = _basis(g) if not g.empty else (pd.Series(dtype=float), 1.0)
        m_cut, m_clear = _ma(h, P["cut_ma"]), _ma(h, P["clear_ma"])      # 减半线（5 日）、离场线（10 日）
        px = p["last_px"] or p["buy_px"]
        ln = next((x for x in lines if x["id"] == p["line_id"]), None)
        pos.append({"symbol": p["symbol"], "name": _name(p["symbol"]), "line": ln["name"] if ln else "", "shares": p["shares"],
                    "cost": p["cost_total"] / p["shares"], "price": px, "mv": px * p["shares"],
                    "pnl": px * p["shares"] - p["cost_total"], "pnl_pct": px * p["shares"] / p["cost_total"] - 1,
                    "buy_date": p["buy_date"], "age": p["age"], "cut": bool(p["cut"]), "armed": bool(p["armed"]),
                    "m_cut": m_cut / adj if m_cut else None, "m_clear": m_clear / adj if m_clear else None,
                    "stop": p["cost_total"] * (1 + P["stop"]) / p["shares"]})
    orders = [dict(o, name=_name(o["symbol"])) for o in db.q(
        "SELECT * FROM q_order WHERE account_id=? AND (status='open' OR plan_date=(SELECT MAX(plan_date) FROM q_order WHERE account_id=?)) "
        "ORDER BY status='open' DESC, side DESC, id", (acc["id"], acc["id"]))]
    trades = [dict(t, name=_name(t["symbol"])) for t in db.q("SELECT * FROM q_trade WHERE account_id=? ORDER BY id DESC LIMIT 200", (acc["id"],))]
    a = dict(acc)
    a.pop("params", None)
    if last:
        a.update(nav=last["nav"], mv=last["mv"], date=last["date"], ret=last["nav"] / acc["init_cash"] - 1,
                 day_pnl=last["nav"] - (prev["nav"] if prev else acc["init_cash"]), n_pos=last["n_pos"],
                 invested=last["mv"] / last["nav"] if last["nav"] else 0)
    _fx(pos, orders)
    return {"account": a, "nav": nav_series, "bear": bear, "lines": lines, "positions": pos, "orders": orders,
            "trades": trades, "params": P, "manual": json.loads(db.get_setting("quant_last_manual") or "null"),
            "tick": json.loads(db.get_setting("quant_tick_last") or "null")}
