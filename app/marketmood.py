"""大盘情绪：温度 + 和前一天比的方向 → 养家六阶段（2026-12-12 起）。

七项指标：涨停家数、最高连板、昨日涨停今日（平均涨跌 + 晋级率 + 大面）、炸板率、两市成交（比近 20 日均量）、
涨跌家数（上涨占比）、跌停家数。
- 温度 0–100：今天绝对有多热（各项打分见 _temp）。
- 方向 -100–100：七项逐一和前一天比，变好 +1、变差 -1、持平 0，按权重加权（见 _direction）；
  养家看情绪重在变化：冰点里开始变好是启动，高位开始变差是分歧。
- 阶段：温度区间 + 方向定“当天数字单看像哪个阶段”（温度 80 以上只是小幅变差仍算高潮；高潮要有 5 板以上），再按 冰点→启动→发酵→高潮→分歧→退潮 的顺序走（和板块同一套，sectors._next）。

数据：涨停 / 跌停 / 炸板 / 昨日涨停今日 来自每天的涨停池（app/pools.py）；两市成交用腾讯上证、深证成指日K的成交量
（只比相对值）；涨跌家数没有历史，2026-12-11 起 Supabase 每天收盘存一份（market_pool.data.mk），盘中取腾讯实时。
门槛和权重是经验值，不是养家原话。
"""
import logging
import math
import time

import numpy as np

from . import db, market

log = logging.getLogger("tsignal.marketmood")
DAYS = 10
WARM = 6
_mem = {}


def _c01(v):
    return float(np.clip(v, 0, 1))


# ---------------- 数据 ----------------
def _vols():
    """{日期: (两市成交量合计（手）, 上证收盘)}，最近约 60 个交易日。腾讯指数日K；收盘后的存 cache 表，盘中 2 分钟内复用。"""
    today = str(market.today())
    hit = db.get_cache("mkt:vols")
    if hit and hit.get("day") == today and hit.get("final"):
        return {d: tuple(v) for d, v in hit["v"].items()}
    m = _mem.get("vols")
    if m and time.time() - m[0] < 120:
        return m[1]
    from .sectors import _client
    out = {}
    try:
        got = {}
        for key in ("sh000001", "sz399001"):
            r = _client().get("https://web.ifzq.gtimg.cn/appstock/app/kline/kline", params={"param": f"{key},day,,,70"})
            got[key] = {x[0]: (float(x[5]), float(x[2])) for x in ((r.json().get("data") or {}).get(key) or {}).get("day") or []}
        for d, (v, c) in got["sh000001"].items():
            if d in got["sz399001"]:
                out[d] = (v + got["sz399001"][d][0], c)
    except Exception as e:      # noqa: BLE001  成交取不到，这一项按中性算
        log.warning("两市成交量取不到：%s", e)
        if hit:
            return {d: tuple(v) for d, v in hit["v"].items()}
        return {}
    final = not market.is_trading_day(market.today()) or market.now().hour * 60 + market.now().minute >= 15 * 60 + 10
    db.put_cache("mkt:vols", {"day": today, "final": final, "v": out})
    _mem["vols"] = (time.time(), out)
    return out


def _breadth(d, p):
    """当天涨跌家数 {up, flat, down}；取不到 None。"""
    if p and p.get("mk"):
        return p["mk"]
    key = f"mkt:br:{d}"
    hit = db.get_cache(key)
    if hit:
        return hit
    m = _mem.get(key)
    if m and time.time() - m[0] < 600:
        return m[1]
    br = None
    today = str(market.today())
    try:
        if d == today:
            br = _breadth_live()
        elif d >= "2026-12-11":
            from . import feed
            if feed.configured():
                with feed._client() as c:
                    r = c.get("/market_pool", params={"select": "mk:data->mk", "date": f"eq.{d}"})
                rows = r.json() if r.status_code < 300 else []
                br = (rows[0].get("mk") if rows else None) or None
    except Exception as e:      # noqa: BLE001
        log.info("涨跌家数取不到 %s：%s", d, e)
    if br and (d < today or market.now().hour * 60 + market.now().minute >= 15 * 60 + 10):
        db.put_cache(key, br)
    _mem[key] = (time.time(), br)
    return br


def _breadth_live():
    from .sectors import _client
    out = {"up": 0, "flat": 0, "down": 0}
    for key in ("sh000001", "sz399001"):
        r = _client().get("https://web.ifzq.gtimg.cn/appstock/app/kline/kline", params={"param": f"{key},day,,,1"})
        z = ((((r.json().get("data") or {}).get(key) or {}).get("qt") or {}).get("zhishu")) or []
        if len(z) < 5:
            return None
        out["up"] += int(z[2]); out["flat"] += int(z[3]); out["down"] += int(z[4])
    return out


def _metrics(d, p, vols, ds_vol):
    """一天的七项原始数字。"""
    zt = p.get("zt") or []
    zt_codes = {x[0] for x in zt}
    yz = p.get("yz") or []
    zb = p.get("zb")
    lb = max((int(x[2] or 1) for x in zt), default=0)
    m = {"zt": len(zt), "dt": len(p.get("dt") or []), "lb": lb,
         "lb_names": [x[1] for x in zt if int(x[2] or 1) == lb][:3] if lb else [],
         "zbr": round(len(zb) * 100 / (len(zt) + len(zb)), 1) if zb is not None and (len(zt) + len(zb)) else None,
         "prem": round(float(np.mean([v for c, v in yz])), 2) if yz else None,
         "promo": round(sum(1 for c, v in yz if c in zt_codes) * 100 / len(yz), 1) if yz else None,
         "big": sum(1 for c, v in yz if v <= -5), "n_yz": len(yz)}
    # 两市成交：比前 20 个交易日的平均量；盘中按已交易时间折算成全天
    i = ds_vol.index(d) if d in ds_vol else -1
    m["vr"] = m["vol_d"] = m["sh"] = None
    if i >= 1:
        v = vols[d][0]
        if d == str(market.today()):
            frac = market.elapsed_trading_fraction()
            if 0 < frac < 1:
                v = v / frac
        prev = [vols[x][0] for x in ds_vol[max(0, i - 20):i]]
        m["vr"] = round(v / float(np.mean(prev)), 2) if prev else None
        m["vol_d"] = round(v / vols[ds_vol[i - 1]][0], 2)          # 比昨天
        m["sh"] = round((vols[d][1] / vols[ds_vol[i - 1]][1] - 1) * 100, 2)
    br = _breadth(d, p)
    tot = sum(br.values()) if br else 0
    m["up"] = round(br["up"] * 100 / tot, 1) if tot else None
    m["n_up"], m["n_down"] = (br["up"], br["down"]) if br else (None, None)
    return m


# ---------------- 打分 ----------------
def _temp(m, prev):
    """温度 0–100：加分 100，跌停最多扣 20。分项存进 m["parts"]。"""
    p = {}
    p["涨停"] = 20 * _c01(math.log(max(m["zt"], 1) / 30) / math.log(5))                  # 按对数：30 家 0、50 家 6、100 家 15、150 家满
    h = m["lb"]
    hp = 15 * _c01(math.log2(h) / math.log2(10)) if h >= 2 else 0.0                     # 2 板 4.5、5 板 10.5、10 板满
    if prev and prev.get("lb") and h <= prev["lb"] - 2:
        hp = max(0.0, hp - 3)                                                            # 高度被打下来两板以上
    p["高度"] = hp
    if m["n_yz"]:
        p["接力"] = 12 * _c01((m["prem"] + 2) / 6) + 8 * _c01((m["promo"] / 100 - 0.10) / 0.25) \
            + 5 * (1 - _c01(m["big"] / m["n_yz"] / 0.3))
    else:
        p["接力"] = 0.0
    p["炸板"] = 10 * _c01((45 - m["zbr"]) / 30) if m["zbr"] is not None else 5.0           # 15% 以下满，45% 以上 0
    p["成交"] = 15 * _c01((m["vr"] - 0.8) / 0.4) if m["vr"] is not None else 7.5           # 0.8 倍 0，1.2 倍满
    p["涨跌"] = 15 * _c01((m["up"] / 100 - 0.3) / 0.4) if m["up"] is not None else 7.5     # 上涨占 30% 0，70% 满
    p["跌停"] = -20 * _c01((m["dt"] - 5) / 25)                                             # 5 家以内不扣，30 家扣满
    m["parts"] = {k: round(v, 1) for k, v in p.items()}
    return int(round(float(np.clip(sum(p.values()), 0, 100))))


# 方向：每项和前一天比。(名称, 权重, 怎么比)；返回 +1 变好 / -1 变差 / 0 持平 / None 没数据
DIR = (
    ("涨停", 20, lambda a, b: _cmp(a["zt"] - b["zt"], 5, a["zt"] / max(b["zt"], 1) - 1, 0.15)),
    ("高度", 15, lambda a, b: _sgn(a["lb"] - b["lb"], 1)),
    ("接力", 15, lambda a, b: None if a["prem"] is None or b["prem"] is None else _sgn(a["prem"] - b["prem"], 1.0)),
    ("晋级率", 10, lambda a, b: None if a["promo"] is None or b["promo"] is None else _sgn(a["promo"] - b["promo"], 5)),
    ("炸板", 10, lambda a, b: None if a["zbr"] is None or b["zbr"] is None else -_sgn(a["zbr"] - b["zbr"], 5)),
    ("成交", 10, lambda a, b: None if a["vol_d"] is None else _sgn(a["vol_d"] - 1, 0.05)),
    ("涨跌", 10, lambda a, b: None if a["up"] is None or b["up"] is None else _sgn(a["up"] - b["up"], 8)),
    ("跌停", 10, lambda a, b: -_cmp(a["dt"] - b["dt"], 5, 0, 0) if max(a["dt"], b["dt"]) >= 8 else 0),
)


def _sgn(x, th):
    return 1 if x >= th else -1 if x <= -th else 0


def _cmp(diff, th_abs, ratio, th_ratio):
    """变化同时超过绝对门槛和比例门槛才算变好 / 变差。"""
    if diff >= th_abs and ratio >= th_ratio:
        return 1
    if diff <= -th_abs and ratio <= -th_ratio:
        return -1
    return 0


def _direction(m, prev):
    """(方向分 -100–100 或 None, {指标: +1/0/-1})"""
    if not prev:
        return None, {}
    ch, num, den = {}, 0, 0
    for k, w, f in DIR:
        s = f(m, prev)
        if s is None:
            continue
        ch[k] = s
        num += w * s
        den += w
    return (round(num * 100 / den) if den else None), ch


def _raw_stage(sc, prev_sc, dirv, m):
    """温度区间 + 方向 → 当天数字单看像哪个阶段。方向持平时按温度比前一天升降。"""
    if dirv is None:
        up = prev_sc is None or sc >= prev_sc - 3
    else:
        up = dirv > 15 or (-15 <= dirv <= 15 and (prev_sc is None or sc >= prev_sc - 3))
        if sc >= 80 and dirv > -40:
            up = True               # 极热区：比前一天小幅变差还是高潮（比如 417 家涨停后一天还有 226 家），明显变差才算分歧
    if m["dt"] >= 20 and m["dt"] > m["zt"]:
        return "退潮"
    if sc < 15:
        return "冰点"
    if sc < 40:
        return "启动" if up else "退潮"
    if sc < 70 or m["lb"] < 5:      # 大盘的高潮要有 5 板以上的高度
        return "发酵" if up else "分歧"
    return "高潮" if up else "分歧"


DIR_TXT = lambda v: "—" if v is None else ("升温" if v > 15 else "降温" if v < -15 else "持平")


# ---------------- 汇总 ----------------
def mood(date=None, days=DAYS):
    """大盘情绪：截至 date（默认最新一天）的那一天和它之前 days 个交易日。整段 60 秒内复用。"""
    full = _all()
    if full.get("error"):
        return full
    hist = [h for h in full["hist"] if not date or h["date"] <= date]
    if not hist:
        return {"error": "这一天没有大盘情绪数据（2026-11-23 起才有）"}
    hist = hist[-days:]
    cur = hist[-1]
    from .sectors import ADVICE
    today = str(market.today())
    return {"stage": cur["stage"], "temp": cur["temp"], "dir": cur["dir"], "dir_txt": cur["dir_txt"], "date": cur["date"],
            "live": cur["date"] == today and market.now().hour * 60 + market.now().minute < 15 * 60,
            "today": cur, "prev": hist[-2] if len(hist) > 1 else None, "advice": ADVICE[cur["stage"]], "note": cur["note"],
            "hist": hist, "trail": [[h["date"], h["stage"], h["note"]] for h in hist]}


def _all():
    """从 2026-11-23 起每天的大盘情绪（按顺序走的阶段要从头算）。60 秒内复用。"""
    m = _mem.get("mood")
    if m and time.time() - m[0] < 60:
        return m[1]
    from . import pools
    from .sectors import _NOTE, _next
    vols = _vols()
    ds_vol = sorted(vols)
    today = str(market.today())
    cands = [d for d in ds_vol if d >= "2026-11-23"]
    if market.is_trading_day(market.today()) and today not in cands and market.now().hour * 60 + market.now().minute >= 9 * 60 + 30:
        cands.append(today)
    out, prev, prev_sc, prev_st = [], None, None, None
    for d in cands:
        p = pools.get(d)
        if p is None:
            continue
        x = _metrics(d, p, vols, ds_vol)
        sc = _temp(x, prev)
        dirv, ch = _direction(x, prev)
        raw = _raw_stage(sc, prev_sc, dirv, x)
        st = _next(prev_st, raw)
        note = "；".join(t for t in (_NOTE.get((prev_st, st)), f"单看当天数字像{raw}，按顺序记{st}" if st != raw else "") if t)
        out.append({"date": d, "stage": st, "raw": raw, "note": note, "temp": sc, "dir": dirv, "dir_txt": DIR_TXT(dirv), "ch": ch, **x})
        prev, prev_sc, prev_st = x, sc, st
    res = {"error": "涨停池数据取不到"} if not out else {"hist": out}
    _mem["mood"] = (time.time(), res)
    return res
