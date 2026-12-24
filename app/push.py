"""企业微信推送。

两条路（2026-12-01 起）：
- 自建应用（配置了 WECOM_CORP_ID / WECOM_AGENT_ID / WECOM_APP_SECRET）：按成员账号单独发，每人只收到自己自选的信号。
  用户在“企业微信 @”里填成员账号（UserID）；填手机号时用应用接口换成成员账号（需要应用对该成员可见）。
- 群机器人（WECOM_WEBHOOK）：只发管理员自己的信号和任务失败提醒。普通用户不再进群，避免互相看到自选。
  普通用户没配好单独推送时，只在网页上看信号。
"""
import hashlib
import json
import re
import logging
import time

import httpx

from . import config, db, market, params, store
from .signals import DIRECTION_NAMES, REASON_NAMES

log = logging.getLogger("tsignal.push")
MAX_BYTES = 3800          # 群机器人 markdown 上限 4096 字节，留余量
APP_MAX_BYTES = 1900      # 应用消息 markdown 上限 2048 字节
RETRY_WAIT = 60
QYAPI = "https://qyapi.weixin.qq.com/cgi-bin"
_TOKEN = {"v": None, "exp": 0.0}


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


def _app_token(force=False):
    if not force and _TOKEN["v"] and time.time() < _TOKEN["exp"]:
        return _TOKEN["v"]
    S = config.S
    try:
        js = httpx.get(f"{QYAPI}/gettoken", params={"corpid": S.wecom_corp_id, "corpsecret": S.wecom_app_secret}, timeout=15).json()
    except Exception as e:
        raise PushError(f"取企业微信应用凭证失败：{type(e).__name__}") from None
    if js.get("errcode") != 0:
        raise PushError(f"企业微信应用凭证错误 {js.get('errcode')}：{str(js.get('errmsg', ''))[:60]}")
    _TOKEN.update(v=js["access_token"], exp=time.time() + int(js.get("expires_in", 7200)) - 300)
    return _TOKEN["v"]


def _app_call(path, body):
    """调企业微信应用接口；凭证过期自动换一次。异常信息里不带凭证。"""
    js = {}
    for attempt in (0, 1):
        tok = _app_token(force=attempt == 1)
        try:
            js = httpx.post(f"{QYAPI}/{path}", params={"access_token": tok}, json=body, timeout=15).json()
        except Exception as e:
            raise PushError(f"发送失败：{type(e).__name__}") from None
        if js.get("errcode") in (40014, 41001, 42001) and attempt == 0:
            continue
        break
    return js


def _post_app(userids, payload):
    if not config.S.app_configured:
        raise NotConfigured("企业微信应用未配置")
    js = _app_call("message/send", {"touser": "|".join(userids), "agentid": int(config.S.wecom_agent_id), **payload})
    if js.get("errcode") != 0:
        hint = "（服务器 IP 不在应用的“企业可信 IP”里）" if js.get("errcode") == 60020 else ""
        raise PushError(f"企业微信应用返回错误 {js.get('errcode')}{hint}：{str(js.get('errmsg', ''))[:60]}")
    if js.get("invaliduser"):
        log.warning("应用消息里有 %d 个成员账号无效", len(str(js["invaliduser"]).split("|")))


def app_userid(user):
    """这个用户在企业微信里的成员账号；没配应用或换不到时返回 None。"""
    at = (user.get("wecom_at") or "").strip()
    if not at or not config.S.app_configured:
        return None
    if not (at.isdigit() and len(at) == 11):
        return at
    key = f"wecom_uid:{user['id']}:{hashlib.sha256(at.encode()).hexdigest()[:12]}"
    v = db.get_setting(key)
    if v:
        return v
    try:
        js = _app_call("user/getuserid", {"mobile": at})
    except PushError:
        return None
    if js.get("errcode") == 0 and js.get("userid"):
        db.put_setting(key, js["userid"])
        return js["userid"]
    log.warning("手机号换企业微信成员账号失败（用户 %s）：%s", user.get("display_name"), js.get("errcode"))
    return None


def route(user):
    """推送走哪条路：("app", 成员账号) 单独发；("group", None) 进群（只有管理员）；None 不推送（只看网页）。"""
    uid = app_userid(user)
    if uid:
        return ("app", uid)
    if user.get("role") == "admin" and config.S.wecom_webhook:
        return ("group", None)
    return None


def channel_of(user, resolve=True):
    """页面显示用的推送方式。resolve=False 时不调企业微信接口（列表页用）。"""
    if not resolve:
        if config.S.app_configured and (user.get("wecom_at") or "").strip():
            return "单独推送"
        return "群机器人" if user.get("role") == "admin" and config.S.wecom_webhook else "不推送（只看网页）"
    r = route(user)
    return "单独推送" if r and r[0] == "app" else "群机器人" if r else "不推送（只看网页）"


def _deliver(p):
    to = p.get("_to", "group")
    body = {k: v for k, v in p.items() if k != "_to"}
    if to == "group":
        _post(body)
    else:
        _post_app(to, body)


def send(payloads, retries=3, wait=None):
    """依次发送（payload 里的 _to：group = 群机器人，成员账号列表 = 应用单独发），失败间隔 wait 秒重试；返回重试次数。"""
    wait = RETRY_WAIT if wait is None else wait
    used = 0
    for p in payloads:
        for attempt in range(retries + 1):
            try:
                _deliver(p)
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
    return [r["symbol"] for r in db.q("SELECT symbol FROM watchlist WHERE user_id=? UNION SELECT symbol FROM holding WHERE user_id=?", (uid, uid))]


def chunk(sections, header, footer, limit=MAX_BYTES):
    """按段切成多条，每条不超过 limit 字节。"""
    out, cur = [], header
    for s in sections:
        if len((cur + s + footer).encode()) > limit and cur != header:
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


def _md(content, to):
    return {"msgtype": "markdown", "markdown": {"content": content}, "_to": to}


def _assemble(per_user, header, foot, empty_ok):
    """per_user: [(user, 行列表)]。管理员进群（带 @），配了应用的人单独发。返回 (payloads, mobiles)。"""
    group, mobiles, quiet, payloads = [], [], [], []
    for u, lines in per_user:
        rt = route(u)
        if rt is None:
            continue
        if rt[0] == "app":
            if lines or empty_ok:
                secs = ["\n" + ("\n".join(lines) if lines else "今日无信号") + "\n"]
                footer = ("\n<font color=\"comment\">" + " · ".join(foot) + "</font>") if foot else ""
                payloads += [_md(m, [rt[1]]) for m in chunk(secs, header, footer, APP_MAX_BYTES)]
            continue
        if not lines:
            quiet.append(u["display_name"])
            continue
        tag, mobile = _mention(u)
        if mobile:
            mobiles.append(mobile)
        group.append(f"\n**{u['display_name']} 的自选** {tag}\n" + "\n".join(lines) + "\n")
    if group or (empty_ok and quiet):
        gfoot = ([f"{'、'.join(quiet)} 今日无信号"] if quiet and group else []) + foot
        footer = ("\n<font color=\"comment\">" + " · ".join(gfoot) + "</font>") if gfoot else ""
        payloads = [_md(m, "group") for m in chunk(group or ["\n今日无信号\n"], header, footer)] + payloads
    return payloads, mobiles


def vp_today(date):
    """今天出现、检验成立的见顶类量价形态：{symbol: [key, ...]}（量价提醒用）。"""
    from indicators import VP_INFO
    keys = [k for k, x in VP_INFO.items() if x["side"] == "top" and x["verdict"] == "成立"]
    import datetime as dt
    prev = str(market.prev_trading_day(dt.date.fromisoformat(date)))
    ph = ",".join("?" * len(keys))
    seen = {(r["symbol"], r["key"]) for r in db.q(f"SELECT symbol, key FROM vp_flag WHERE date=? AND key IN ({ph})", (prev, *keys))}
    out = {}
    for r in db.q(f"SELECT symbol, key FROM vp_flag WHERE date=? AND key IN ({ph})", (date, *keys)):
        if (r["symbol"], r["key"]) not in seen:      # 一段走势只在第一天提醒
            out.setdefault(r["symbol"], []).append(r["key"])
    return out


def _vp_lines(vp, symbols):
    """量价提醒：持仓出现见顶类形态，提示先高抛一部分（只提醒，不是信号）。"""
    from indicators import VP_INFO
    lines = []
    for sym in symbols:
        ks = vp.get(sym)
        if not ks:
            continue
        ks = sorted(ks, key=lambda k: VP_INFO[k]["x10"])
        names = "、".join(VP_INFO[k]["name"] for k in ks)
        k0 = ks[0]
        if k0 == "VP_limit_consensus":
            tip = f"明天如果不是一字开盘，历史上之后 10 天平均少涨 {abs(VP_INFO[k0]['x10']):.1f}%"
        else:
            tip = f"历史上之后 10 天平均少涨 {abs(VP_INFO[k0]['x10']):.1f}%"
        lines.append(f"> <font color=\"info\">**量价提醒**</font> {store.name_of(sym)}　{names}\n> 　<font color=\"comment\">{tip}，持仓可考虑先高抛一部分</font>")
    return lines


def build_close(date, failed_symbols=()):
    """15:30 收盘确认消息。返回 (payloads, mobiles, summary_lines)。summary 记全部用户的信号（用来判断重算后是否要更正）。"""
    sig = today_signals(date)
    vp = vp_today(date)
    per_user, summary = [], []
    for u in _users():
        lines = _signal_lines(sig, _user_symbols(u["id"])) + _vp_lines(vp, _user_symbols(u["id"]))
        per_user.append((u, lines))
        summary += [f"{u['username']}|{x}" for x in lines]
    empty_ok = bool(params.push_switches().get("empty"))
    if not summary and not empty_ok:
        return [], [], []
    header = f"**做T信号 · {date} 收盘确认**\n<font color=\"comment\">建议次日 9:15–9:25 集合竞价执行，是否操作由你决定</font>\n"
    foot = []
    if failed_symbols:
        foot.append(f"未算分 {len(failed_symbols)} 只")
    import indicators
    foot.append(f"数据 {market.now():%H:%M} · 指标包 v{indicators.__version__}")
    if config.S.public_url:
        foot.append(f"[打开信号中心]({config.S.public_url}/signals.html) · [自选日报]({config.S.public_url}/report.html)")
    payloads, mobiles = _assemble(per_user, header, foot, empty_ok)
    return payloads, mobiles, summary


def build_intraday(date, est, slot="14:30", firm=()):
    """盘中预警（11:00 / 14:30）。est: {symbol: [{indicator, kind('sell'|'buy'|'near_buy'), score, text}]}，接近阈值的；
    firm：按现价收盘就会出的信号（run_intraday 的 est_sig），用户当天就按它下单（2026-12-24），放最前面。"""
    from . import orders
    from .orders import KEEP
    from .signals import DIRECTION_NAMES, REASON_NAMES
    order = {k: i for i, k in enumerate(params.enabled_indicators())}
    pk = set(params.push_indicators())
    F = sorted((r for r in firm if r[2] in pk), key=lambda r: (r[3] != "sell", order.get(r[2], 99), r[1]))
    done = {(r[1], r[2]) for r in F}
    H = orders.history([r[1] for r in F]) if F else {}

    def past(sym, direction, role, price):       # 这只票过去同类信号的结果，帮着决定要不要下单
        if role == "close":
            v = orders.round_now(sym, price)
            return "" if v is None else f"\n> 这一轮到现在 {v:+.1%}"
        h = H.get((sym, direction))
        if not h:
            return ""
        me = f"这只过去 {h['n']} 次赚 {h['win']} 次，平均 {h['avg']:+.1%}" if h["n"] else "这只以前没有出过"
        return f"\n> <font color=\"comment\">{me}；全部票平均 {h['all']['avg']:+.1%}</font>" if h["all"]["n"] else f"\n> <font color=\"comment\">{me}</font>"
    per_user = []
    for u in _users():
        mine = _user_symbols(u["id"]); ms = set(mine); lines = []
        for _, sym, k, side, direction, role, reason, _, price in F:
            if sym in ms:
                why = f"平仓{'，' + REASON_NAMES[reason] if REASON_NAMES.get(reason) else ''}" if role == "close" else "开仓"
                lines.append(f"> <font color=\"{'info' if side == 'sell' else 'warning'}\">**{store.name_of(sym)}　{params.signal_name(k, side)}　{price:.2f}**</font>　{DIRECTION_NAMES.get(direction, '')}{why}" + past(sym, direction, role, price))
        near = [(sym, e) for sym in mine for e in est.get(sym, []) if e["indicator"] in pk and (sym, e["indicator"]) not in done]
        near.sort(key=lambda x: (x[1]["kind"] != "sell", order.get(x[1]["indicator"], 99)))
        lines += [f"> 接近，还没出：{store.name_of(sym)}　{e['text']}" for sym, e in near]
        if lines:
            per_user.append((u, lines))
    if not per_user:
        return [], []
    header = f"**日K做T · {date} {slot} 预信号**\n"
    foot = [f"加粗的 = 按现价收盘就会出信号；{slot} 的预信号约 {KEEP[slot]:.0%} 到收盘还在，15:30 收盘确认"]
    return _assemble(per_user, header, foot, False)


def review_markdown(body_lines):
    """复盘正文 → 企业微信 markdown 片段列表（一行一段，小标题和它下面第一行粘在一起，避免标题落在上一条末尾）。"""
    from . import reviews
    units, head = [], ""
    for raw in body_lines:
        s = raw.strip()
        if not s:
            continue
        if reviews._HEAD.match(s):
            head += f"\n**{reviews._HEAD.sub('', s)}**\n"
            continue
        if reviews._LIST.match(s):
            s = "· " + reviews._LIST.sub("", s)
        s = re.sub(r"(【[^【】]{1,200}】)", r'<font color="warning">\1</font>', s)
        units.append(head + s + "\n")
        head = ""
    if head:
        units.append(head)
    return units


def review_head(date):
    """复盘推送开头：当天的大盘温度和情绪周期（app/marketmood.py）+ Claude 认定的当日热点主线。取不到的部分不写。"""
    from . import feed, marketmood
    out = []
    try:
        m = marketmood.mood(date)
        if not m.get("error") and m["date"] == date:
            t = m["today"]
            dir_s = "" if m["dir"] is None else f" {m['dir']:+d}"
            out.append(f"\n**大盘情绪：{m['stage']} {m['temp']}°**（比昨天{m['dir_txt']}{dir_s}）")
            bits = [f"涨停 {t['zt']}", f"跌停 {t['dt']}"]
            if t.get("zbr") is not None:
                bits.append(f"炸板率 {t['zbr']}%")
            bits.append(f"最高 {t['lb']} 板" + (f"（{'、'.join(t['lb_names'][:2])}）" if t.get("lb_names") else ""))
            out.append("> " + " · ".join(bits))
            bits = []
            if t.get("prem") is not None:
                bits.append(f"昨日涨停今日 {t['prem']:+.2f}%，晋级率 {t['promo']}%")
            if t.get("vr") is not None:
                bits.append(f"成交 {t['vr']} 倍均量")
            if t.get("up") is not None:
                bits.append(f"上涨占 {t['up']:.0f}%")
            if bits:
                out.append("> " + " · ".join(bits))
    except Exception as e:      # noqa: BLE001  大盘情绪出错不影响推送复盘
        log.warning("复盘推送没带上大盘情绪：%s", e)
    try:
        x = next((r for r in feed.mainlines(10) if r["date"] == date), None)
        if x:
            ms = x.get("mainlines")
            if isinstance(ms, list):
                lines = [f"> {mm.get('name', '')}" + (f"（龙头 {mm['lead']}）" if mm.get("lead") else "") + (f"：{mm['reason']}" if mm.get("reason") else "")
                         for mm in ms] or ["> 今天没有明确主线"]
            else:
                lines = [f"> {x.get('theme', '')}"]
            out += ["**今日热点主线**"] + lines
    except Exception as e:      # noqa: BLE001
        log.warning("复盘推送没带上主线：%s", e)
    return ("\n".join(out) + "\n") if out else ""


def build_review(date):
    """每日大盘复盘：全文直接发群（按小标题切段，超过单条上限自动分几条），末尾附网页链接。只发群（管理员）。"""
    from . import reviews
    p = reviews._path(date)
    if not p.is_file() or not config.S.wecom_webhook:
        return []
    title, body = reviews.parse(p.read_text(encoding="utf-8", errors="replace"))
    header = f"**每日大盘复盘 · {date}**\n> {title}\n" + review_head(date)
    foot = f"\n[网页版]({config.S.public_url}/review.html?date={date})" if config.S.public_url else ""
    msgs = chunk(review_markdown(body), header, "", MAX_BYTES - len(foot.encode()))
    msgs[-1] += foot
    return [_md(m, "group") for m in msgs]


def mobile_mention(mobiles, text="请查看上面的信号"):
    return {"msgtype": "text", "text": {"content": text, "mentioned_mobile_list": sorted(set(mobiles))}, "_to": "group"}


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
    """重算后清单有变化：每个人只收到自己那部分的变化（走各自的推送渠道）。返回 payload 列表。"""
    old, new = set(old_lines), set(new_lines)
    out = []
    for u in _users():
        pre = u["username"] + "|"
        added = [x[len(pre):] for x in new_lines if x.startswith(pre) and x not in old]
        removed = [x[len(pre):] for x in old_lines if x.startswith(pre) and x not in new]
        rt = route(u)
        if not (added or removed) or rt is None:
            continue
        parts = [f"**做T信号 · {date} 更正**（重新算分后清单有变化）"]
        if added:
            parts.append("新增：\n" + "\n".join(added))
        if removed:
            parts.append("撤回（重算后不再成立）：\n" + "\n".join(removed))
        lim = APP_MAX_BYTES if rt[0] == "app" else MAX_BYTES
        txt = "\n".join(parts).encode()[:lim].decode("utf-8", "ignore")
        out.append(_md(txt, [rt[1]] if rt[0] == "app" else "group"))
    return out


def failure_alert(step, reason, affected=()):
    """任务失败提醒：只发给管理员（配了应用的单独发，否则进群并 @）。"""
    body = f"> 步骤：{step}\n> 原因：{reason}"
    if affected:
        body += f"\n> 影响：{'、'.join(store.name_of(s) for s in list(affected)[:8])}" + (" 等" if len(affected) > 8 else "")
    if config.S.public_url:
        body += f"\n[查看运行状态]({config.S.public_url}/settings.html)"
    p, tags, mobiles, app_ids = [], [], [], []
    for u in db.q("SELECT * FROM users WHERE enabled=1 AND role='admin'"):
        rt = route(u)
        if rt and rt[0] == "app":
            app_ids.append(rt[1])
        else:
            t, m = _mention({**u, "mention_on": 1})
            tags += [t] if t else []
            mobiles += [m] if m else []
    if app_ids:
        p.append(_md(f"**做T信号 · 任务失败**\n{body}", sorted(set(app_ids))))
    if not app_ids or tags or mobiles:
        if config.S.wecom_webhook:
            p.append(_md(f"**做T信号 · 任务失败** {' '.join(tags)}\n{body}", "group"))
            if mobiles:
                p.append(mobile_mention(mobiles, "任务失败，请查看"))
    return p


def admin_alert(title, lines):
    """给管理员的提醒（数据源异常等）：配了应用的单独发，否则进群并 @。返回待发的消息列表。"""
    body = "\n".join(f"> {x}" for x in lines)
    if config.S.public_url:
        body += f"\n[查看运行状态]({config.S.public_url}/settings.html)"
    p, tags, app_ids = [], [], []
    for u in db.q("SELECT * FROM users WHERE enabled=1 AND role='admin'"):
        rt = route(u)
        if rt and rt[0] == "app":
            app_ids.append(rt[1])
        else:
            t, _m = _mention({**u, "mention_on": 1})
            tags += [t] if t else []
    if app_ids:
        p.append(_md(f"**做T信号 · {title}**\n{body}", sorted(set(app_ids))))
    if (not app_ids or tags) and config.S.wecom_webhook:
        p.append(_md(f"**做T信号 · {title}** {' '.join(tags)}\n{body}", "group"))
    return p
