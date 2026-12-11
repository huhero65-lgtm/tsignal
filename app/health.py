"""数据源健康（2026-12-07 起）：每类数据每天记一个状态，设置页“数据源”表展示，关键时点数据不全就提醒管理员。

状态从好到坏：ok 正常 / fallback 用了备用来源（数据是真的）/ est 估算（不是真实数据）/ missing 缺失。
同一天里 status 是最近一次的状态，worst 是当天最差的状态，last_ok 是最近一次正常（或备用）的时间。
记录很轻（同一项 1 分钟内状态不变就不重复写），任何地方出错都不影响业务。
"""
import logging
import threading
import time

from . import db, market

log = logging.getLogger("tsignal.health")
RANK = {"ok": 0, "fallback": 1, "est": 2, "missing": 3}
LABEL = {"ok": "正常", "fallback": "备用来源", "est": "估算", "missing": "缺失"}
ITEMS = [  # (代码, 名称, 用在哪)
    ("quotes", "个股实时行情（腾讯）", "14:30 预警、盘中到价提醒、量化撮合"),
    ("daily", "个股日K", "收盘算分、日报"),
    ("minutes", "分钟线", "日报分时、做T回放"),
    ("board_quote", "板块实时行情（东方财富）", "板块热点页、日报概念涨跌"),
    ("board_members", "板块成分股（东方财富）", "板块详情、量化选股"),
    ("board_bar", "板块日K（东方财富）", "板块 5 / 20 日强弱、量化“板块在 10 日线上才买”"),
    ("hs300", "沪深300 日K", "板块相对强弱、量化净值对比"),
    ("catalog", "全部概念涨跌（东方财富）", "加板块的下拉列表排序"),
    ("market_pool", "涨停 / 跌停 / 炸板池（东方财富）", "板块情绪周期"),
    ("hfq", "后复权日K（量化）", "量化均线、除权识别"),
    ("stockctx", "概念 / 公告 / 业绩（东方财富数据中心）", "日报“今日总结”"),
    ("feed", "Supabase 中转", "大盘复盘、板块点评同步"),
]
_last = {}
_lock = threading.Lock()


def mark(item, status, note=""):
    """记一次状态。出错只写日志。"""
    try:
        now = time.time()
        with _lock:
            prev = _last.get(item)
            if prev and prev[0] == status and now - prev[1] < 60:
                return
            _last[item] = (status, now)
        d, ts = str(market.today()), f"{market.now():%Y-%m-%d %H:%M:%S}"
        row = db.q1("SELECT worst, n, last_ok FROM src_health WHERE date=? AND item=?", (d, item))
        worst = status if not row or RANK.get(status, 3) > RANK.get(row["worst"], 0) else row["worst"]
        last_ok = ts if status in ("ok", "fallback") else (row["last_ok"] if row else None)
        if last_ok is None:
            p = db.q1("SELECT last_ok FROM src_health WHERE item=? AND last_ok IS NOT NULL ORDER BY date DESC LIMIT 1", (item,))
            last_ok = p["last_ok"] if p else None
        db.ex("INSERT OR REPLACE INTO src_health(date,item,status,worst,note,n,last_ok,ts) VALUES(?,?,?,?,?,?,?,?)",
              (d, item, status, worst, (note or "")[:200], (row["n"] if row else 0) + 1, last_ok, ts))
    except Exception as e:      # noqa: BLE001
        log.info("数据源状态没记上 %s：%s", item, e)


def today():
    d = str(market.today())
    rows = {r["item"]: dict(r) for r in db.q("SELECT * FROM src_health WHERE date=?", (d,))}
    week = {}
    for r in db.q("SELECT item, date, worst FROM src_health WHERE date>=date(?, '-10 day') ORDER BY date", (d,)):
        week.setdefault(r["item"], []).append({"date": r["date"], "worst": r["worst"]})
    out = []
    for code, name, use in ITEMS:
        r = rows.get(code)
        out.append({"item": code, "name": name, "use": use, "status": r["status"] if r else None, "worst": r["worst"] if r else None,
                    "label": LABEL.get(r["status"]) if r else "今天还没用到", "note": r["note"] if r else "",
                    "last_ok": r["last_ok"] if r else None, "ts": r["ts"] if r else None, "days": week.get(code, [])[-7:]})
    return {"date": d, "items": out, "labels": LABEL}


def problems(items=None, at_least="est"):
    """今天状态（最近一次）达到 at_least 及更差的项：[(名称, 状态说明, 备注)]。"""
    th = RANK[at_least]
    rows = db.q("SELECT * FROM src_health WHERE date=?", (str(market.today()),))
    names = {c: n for c, n, _ in ITEMS}
    return [(names.get(r["item"], r["item"]), LABEL.get(r["status"], r["status"]), r["note"] or "")
            for r in rows if RANK.get(r["status"], 3) >= th and (items is None or r["item"] in items)]


def alert_once(key, title, lines):
    """同一个 key 一天只提醒一次。"""
    from . import push
    d = str(market.today())
    k = f"health_alert:{key}"
    if db.get_setting(k) == d:
        return False
    try:
        payloads = push.admin_alert(title, lines)
        if payloads:
            push.send(payloads, retries=1, wait=5)
        db.put_setting(k, d)
        return True
    except Exception as e:      # noqa: BLE001
        log.warning("数据源提醒没发出去：%s", e)
        return False
