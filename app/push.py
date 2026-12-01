"""企业微信群机器人推送。所有用户共用一个群，消息按用户分段并 @ 对应成员。"""
import hashlib
import json
import logging
import time

import httpx

from . import config, db, market, params, store
from .signals import DIRECTION_NAMES, REASON_NAMES

log = logging.getLogger("tsignal.push")
MAX_BYTES = 3800          # 企业微信 markdown 上限 4096 字节，留余量
RETRY_WAIT = 60


class PushError(Exception):
    pass


class NotConfigured(PushError):
    pass


def _post(payload):
    url = config.S.wecom_webhook
    if not url:
        raise NotConfigured("企业微信 Webhook 未配置")
    try:
        r = httpx.post(url, json=payload, timeout=15)
        js = r.json()
    except Exception as e:
        raise PushError(f"发送失败：{type(e).__name__}") from None
    if js.get("errcode") != 0:
        raise PushError(f"企业微信返回错误 {js.get('errcode')}：{js.get('errmsg', '')[:60]}")


def send(payloads, retries=3, wait=None):
    """依次发送，失败间隔 wait 秒重试；返回重试次数。"""
    wait = RETRY_WAIT if wait is None else wait
    used = 0
    for p in payloads:
        for attempt in range(retries + 1):
            try:
                _post(p)
                break
            except NotConfigured:
                raise
            except PushError:
                if attempt == retries:
                    raise
                used += 1
                time.sleep(wait)
    return used


def _mention(user):
    at = (user.get("wecom_at") or "").strip()
    if not at or not user.get("mention_on"):
        return "", None
    if at.isdigit() and len(at) == 11:
        return "", at                       # 手机号：正文发完后再用 text 消息 @
    return f"<@{at}>", None


def _users():
    return db.q("SELECT * FROM users WHERE enabled=1 ORDER BY id")


def _user_symbols(uid):
    return [r["symbol"] for r in db.q("SELECT symbol FROM watchlist WHERE user_id=?", (uid,))]


def chunk(sections, header, footer):
    """按用户分段切成多条，每条不超过 MAX_BYTES。"""
    out, cur = [], header
    for s in sections:
        if len((cur + s + footer).encode()) > MAX_BYTES and cur != header:
            out.append(cur + footer)
            cur = header + "（续）\n"
        cur += s
    out.append(cur + footer)
    return out


def _signal_lines(sig_by_symbol, symbols):
    lines = []
    main = params.main_indicator()
    order = {k: i for i, k in enumerate(params.enabled_indicators())}
    rows = [s for sym in symbols for s in sig_by_symbol.get(sym, [])]
    rows.sort(key=lambda s: (s["side"] != "sell", order.get(s["indicator"], 99), s["symbol"]))
    for s in rows:
        name = store.name_of(s["symbol"])
        color = "info" if s["side"] == "sell" else "warning"   # 企业微信：info 绿 = 卖出，warning 橙红 = 买入
        title = params.signal_name(s["indicator"], s["side"])
        dname = DIRECTION_NAMES.get(s.get("direction") or "short", "")
        role = "开仓" if (s.get("role") or "open") == "open" else "平仓"
        sc = "" if s["score"] is None else f"　{s['score']:+.0f}"
        line = f"> <font color=\"{color}\">**{title}**</font>（{dname}{role}）{name}　收 {s['close']:.2f}{sc}"
        if role == "开仓":
            trig = json.loads(s.get("triggers") or "[]")
            back = "买回" if s["side"] == "sell" else "卖出"
            extra = ("、".join(trig[:3]) + " · " if trig else "") + f"之后等{back}"
            line += f"\n> 　<font color=\"comment\">{extra}</font>"
        else:
            pair = s.get("pair")
            extra = REASON_NAMES.get(s["reason"], s["reason"])
            if pair:
                spread = None
                if pair.get("next_open"):
                    spread = ((pair["next_open"] - s["close"]) / pair["next_open"] if s.get("direction") == "short"
                              else (s["close"] - pair["next_open"]) / pair["next_open"])
                extra += f" · 配对 {pair['date'][5:]} {params.signal_name(s['indicator'], pair['side'])}"
                if spread is not None:
                    extra += f" · 这一轮按收盘估 {spread:+.1%}"
            line += f"\n> 　<font color=\"comment\">{extra}</font>"
        lines.append(line)
    return lines


def today_signals(date):
    """推送用：只取 mode = on 的指标。"""
    ks = params.push_indicators()
    if not ks:
        return {}
    ph = ",".join("?" * len(ks))
    rows = db.q(f"SELECT * FROM signal WHERE date=? AND indicator IN ({ph})", (date, *ks))
    by = {}
    for r in rows:
        if r.get("role") == "close":
            r["pair"] = db.q1("SELECT * FROM signal WHERE symbol=? AND indicator=? AND pair_no=? AND role='open'",
                              (r["symbol"], r["indicator"], r["pair_no"]))
        by.setdefault(r["symbol"], []).append(r)
    return by


def build_close(date, failed_symbols=()):
    """15:30 收盘确认消息。返回 (payloads, mobiles, summary_lines)。"""
    sig = today_signals(date)
    sections, mobiles, summary, quiet = [], [], [], []
    for u in _users():
        lines = _signal_lines(sig, _user_symbols(u["id"]))
        if not lines:
            quiet.append(u["display_name"])
            continue
        tag, mobile = _mention(u)
        if mobile:
            mobiles.append(mobile)
        sections.append(f"\n**{u['display_name']} 的自选** {tag}\n" + "\n".join(lines) + "\n")
        summary += [f"{u['username']}|{x}" for x in lines]
    if not sections and not params.push_switches().get("empty"):
        return [], [], []
    header = f"**做T信号 · {date} 收盘确认**\n<font color=\"comment\">建议次日 9:15–9:25 集合竞价执行，是否操作由你决定</font>\n"
    if not sections:
        sections = ["\n今日无信号\n"]
    foot = []
    if quiet:
        foot.append(f"{'、'.join(quiet)} 今日无信号")
    if failed_symbols:
        foot.append(f"未算分 {len(failed_symbols)} 只：{'、'.join(store.name_of(s) for s in list(failed_symbols)[:5])}")
    import indicators
    foot.append(f"数据 {market.now():%H:%M} · 指标包 v{indicators.__version__}")
    if config.S.public_url:
        foot.append(f"[打开信号中心]({config.S.public_url}/signals.html) · [自选日报]({config.S.public_url}/report.html)")
    footer = "\n<font color=\"comment\">" + " · ".join(foot) + "</font>"
    msgs = chunk(sections, header, footer)
    return [{"msgtype": "markdown", "markdown": {"content": m}} for m in msgs], mobiles, summary


def build_intraday(date, est):
    """14:30 预警。est: {symbol: [{indicator, kind('sell'|'buy'|'near_buy'), score, text}]}"""
    sections, mobiles = [], []
    order = {k: i for i, k in enumerate(params.enabled_indicators())}
    for u in _users():
        pk = set(params.push_indicators())
        rows = [(sym, e) for sym in _user_symbols(u["id"]) for e in est.get(sym, []) if e["indicator"] in pk]
        if not rows:
            continue
        rows.sort(key=lambda x: (x[1]["kind"] != "sell", order.get(x[1]["indicator"], 99)))
        tag, mobile = _mention(u)
        if mobile:
            mobiles.append(mobile)
        lines = [f"> {store.name_of(sym)}　{e['text']}" for sym, e in rows]
        sections.append(f"\n**{u['display_name']} 的自选** {tag}\n" + "\n".join(lines) + "\n")
    if not sections:
        return [], []
    header = f"**做T信号 · {date} 14:30 盘中预警**\n"
    footer = "\n<font color=\"comment\">以 15:30 收盘确认为准；回测显示当天操作平均不如次日开盘</font>"
    return [{"msgtype": "markdown", "markdown": {"content": m}} for m in chunk(sections, header, footer)], mobiles


def mobile_mention(mobiles, text="请查看上面的信号"):
    return {"msgtype": "text", "text": {"content": text, "mentioned_mobile_list": sorted(set(mobiles))}}


def admin_mentions():
    tags, mobiles = [], []
    for u in db.q("SELECT * FROM users WHERE enabled=1 AND role='admin'"):
        t, m = _mention({**u, "mention_on": 1})
        if t:
            tags.append(t)
        if m:
            mobiles.append(m)
    return " ".join(tags), mobiles


def already_sent(date, kind):
    return db.q1("SELECT * FROM push_log WHERE date=? AND kind=? AND status='ok' ORDER BY id DESC LIMIT 1",
                 (date, kind))


def record(date, kind, status, retries=0, users="", summary=None, digest=""):
    db.ex("INSERT INTO push_log(date,kind,status,retries,users,summary,digest) VALUES(?,?,?,?,?,?,?)",
          (date, kind, status, retries, users, json.dumps(summary or [], ensure_ascii=False), digest))


def digest_of(lines):
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()[:16]


def correction(date, old_lines, new_lines):
    """重算后清单有变化：只列出变化的部分。"""
    old, new = set(old_lines), set(new_lines)
    added = [x.split("|", 1)[1] for x in new_lines if x not in old]
    removed = [x.split("|", 1)[1] for x in old_lines if x not in new]
    parts = [f"**做T信号 · {date} 更正**（重新算分后清单有变化）"]
    if added:
        parts.append("新增：\n" + "\n".join(added))
    if removed:
        parts.append("撤回（重算后不再成立）：\n" + "\n".join(removed))
    return {"msgtype": "markdown", "markdown": {"content": "\n".join(parts)[:MAX_BYTES]}}


def failure_alert(step, reason, affected=()):
    tags, mobiles = admin_mentions()
    txt = f"**做T信号 · 任务失败** {tags}\n> 步骤：{step}\n> 原因：{reason}"
    if affected:
        txt += f"\n> 影响：{'、'.join(store.name_of(s) for s in list(affected)[:8])}" + (" 等" if len(affected) > 8 else "")
    if config.S.public_url:
        txt += f"\n[查看运行状态]({config.S.public_url}/settings.html)"
    p = [{"msgtype": "markdown", "markdown": {"content": txt}}]
    if mobiles:
        p.append(mobile_mention(mobiles, "任务失败，请查看"))
    return p
