"""持仓分时图上的“相对大盘强弱分”和“今日高抛 / 低吸参考价”（2026-12-22，用户同意：先这么做）。

- 相对大盘强弱分：评分模型 v2（app/tmodel.py，一年 5 分钟线训练，学“接下来 60 分钟比大盘多涨 / 多跌多少”）每根走完的 5 分钟K打一次分，
  按训练时预测值的百分位换算成 −100（明显弱于大盘）～ +100（明显强于大盘）；≥ 98 分位标“偏强”、≤ 2 分位标“偏弱”。
  只在 9:50–14:25 打分（和训练时一样）。
  一年回测里它能判断相对大盘的强弱（后半年排序相关 0.06），但判断不了绝对涨跌——大盘往哪走要自己判断。
  实时的大盘用中证 1000 分钟线（训练时用的是 125 只票的平均走势，量级接近）。
- 参考价：平常的日内振幅 = 前 5 天振幅（最高 / 最低 − 1）中位数；今天低点出来后，高抛参考价 = 今日最低 ×（1 + 平常振幅），
  高点出来后，低吸参考价 = 今日最高 ÷（1 + 平常振幅）——“如果今天按平常的振幅走，高点 / 低点大概在这儿”。
- 波段延续提醒：最后一根走完的K线见顶 / 见底分 ≥ 5 时提示——一年数据里这种时候多半波段还会继续，别急着逆着做。
- 2026-12-22 用户：线会变就没参考价值 → 改成 10:00 定线、当天不变：10:00 均价线 ±（预计振幅 / 2）。
  一年数据后半年：离 10:00 后实际最高 / 最低的中位误差约 1.1% / 1.0%（跟着最高最低移动的旧画法 1.0%，开盘价 ± 半个平常振幅 1.5%）；
  两边挂单做T（先碰到的开仓、碰到另一条或 14:50 还原）毛收益 −0.06%/轮（旧画法 −0.15%），扣万一成本还是亏——只作参考。
- 2026-12-22 用户：参考线结合偏离和量能做得更准：
  · 预计振幅 = 平常振幅 × exp(a + b·ln(头 30 分钟振幅 / 平常) + c·ln(量能节奏) + d·缺口 / 平常)，系数用前半年拟合（data/b5/tresearch4.json），
    后半年误差比直接用平常振幅小约四分之一；
  · 碰线结论（10:00 定线后重新统计，run6 groups）：压力线缩量（< 0.8 倍）且离均价线不远时回头 55% / 59%（前 / 后半年）；
    放量（> 1.5 倍）冲线回头约一半、平均亏 0.3% 左右；离均价线超过半个振幅的猛冲回头不到一半。
    支撑线各组回头都在 44%～49%，没有可靠的好条件，只提示别急着吸。
  · 就算条件好，扣掉万一成本后也只是小赚，所以只作参考，不推送。
"""
import bisect
import json
import logging
import math

from . import db, intraday

log = logging.getLogger("tsignal.tscore")
_cache = {"mtime": None, "bst": None, "meta": None}


def model():
    """(booster, meta)；模型还没训练返回 (None, None)。按文件修改时间缓存。"""
    from . import bsdata
    p, j = bsdata.folder() / "tmodel_v2.txt", bsdata.folder() / "tmodel_v2.json"
    if not p.exists() or not j.exists():
        return None, None
    mt = p.stat().st_mtime
    if _cache["mtime"] != mt:
        import lightgbm as lgb
        meta = json.loads(j.read_text())
        _cache.update(mtime=mt, bst=lgb.Booster(model_file=str(p)), meta=meta)
    return _cache["bst"], _cache["meta"]


def _pct(pred, qs):
    k = bisect.bisect_left(qs, pred)
    return max(0.0, min(100.0, float(k)))


def _ctx(symbol, day):
    ctx = intraday.daily_ctx(symbol, day)
    r = db.q("SELECT close FROM bars WHERE symbol=? AND date<? ORDER BY date DESC LIMIT 2", (symbol, day))
    if len(r) == 2:
        ctx["prev2_close"] = r[1]["close"]
    return ctx


_amp_cache = {"mtime": None, "coef": None}


def amp_coef():
    from . import bsdata
    p = bsdata.folder() / "tresearch4.json"
    if not p.exists():
        return None
    mt = p.stat().st_mtime
    if _amp_cache["mtime"] != mt:
        try:
            _amp_cache.update(mtime=mt, coef=(json.loads(p.read_text()).get("amp_model") or {}).get("coef"))
        except Exception:      # noqa: BLE001
            _amp_cache.update(mtime=mt, coef=None)
    return _amp_cache["coef"]


def predicted_amp(tb, amp, pc, avg_amt, coef):
    """10:00 后（头 6 根走完）按开盘 30 分钟修正的预计振幅；之前或没有系数就用平常振幅。"""
    if not coef or not amp or len(tb) < 6:
        return amp, False
    f6 = tb[:6]
    hi6, lo6 = max(b["high"] for b in f6), min(b["low"] for b in f6)
    r30 = hi6 / lo6 - 1 if lo6 > 0 else amp
    amt6 = sum(b["close"] * (b["vol"] or 0) for b in f6)
    pace = amt6 / (avg_amt * intraday._frac(f6[-1]["dt"][11:16])) if avg_amt else 1.0
    gap = abs(tb[0]["open"] / pc - 1) if pc else 0
    x = (math.log(max(r30, 1e-4) / amp), math.log(max(pace, 0.05)), gap / amp)
    return amp * math.exp(coef[0] + coef[1] * x[0] + coef[2] * x[1] + coef[3] * x[2]), True


def touch_note(side, dev, vr):
    """碰线时的经验结论（10:00 定线，一年数据前后半年都看过，app/tresearch.py run6 groups）。
    side：hi 压力线 / lo 支撑线；dev：线离当时均价线几个振幅；vr：最近 3 根平均量 / 当天之前的中位数。返回 (quality, 短标签, 说明)。"""
    big = abs(dev) > 0.5
    if side == "hi":
        if vr > 1.5:
            return "bad", "放量冲线", "放量冲到压力线——一年数据里回头只有一半左右，在这里抛平均亏 0.3% 上下，多半要突破，别急着抛"
        if big:
            return "bad", "猛冲到线", "从低位一口气冲到压力线（离均价线超过半个振幅）——这种猛冲回头不到一半，别急着抛"
        if vr < 0.8:
            return "good", "碰压力·可抛", "缩量摸到压力线——一年数据里 55%～59% 一小时后回到线下（前后半年都成立），可以考虑高抛"
        return "mid", "碰压力", "平量碰到压力线——回头和突破大约一半一半"
    if big and vr < 0.8:
        return "bad", "缩量下跌", "离均价线很远还在缩量阴跌——回头不到一半，多半还会继续跌，别急着吸"
    return "mid", "碰支撑", "碰到支撑线——一年数据里支撑线回头不到一半，各种量能情况都没有明显优势，别急着吸，等止跌再说"


_live_cache = {}


def live(symbol, m5=None, closed_until=None):
    """今天每根走完的 5 分钟K的强弱分 + 参考价 + 延续提醒。同一批K线 60 秒内只算一次（切换周期时不用重算）。"""
    import time as _t
    m5 = m5 if m5 is not None else intraday.fetch(symbol, "m5")
    if not m5:
        return _live(symbol, m5, closed_until)
    day = m5[-1]["dt"][:10]
    cu = closed_until if closed_until is not None else intraday._closed_until(day)
    key = (len(m5), m5[-1]["dt"], m5[-1]["close"], sum(b["close"] for b in m5[-48:]), cu)
    hit = _live_cache.get(symbol)
    if hit and hit[0] == key and _t.time() - hit[1] < 60:
        return hit[2]
    out = _live(symbol, m5, cu)
    _live_cache[symbol] = (key, _t.time(), out)
    return out


def _live(symbol, m5, closed_until=None):
    from . import tmodel
    days = intraday.split_days(m5)
    if not days:
        return {"ok": False, "msg": "还没有分钟K"}
    ds = sorted(days)
    day = ds[-1]
    hist = [b for d in ds[-7:] for b in days[d]]
    sc = intraday.score_bars(hist, day)
    tb, bars, amp = sc["day_bars"], sc["bars"], sc["amp"]
    cu = closed_until if closed_until is not None else intraday._closed_until(day)
    use = [x for x in bars if not cu or x["t"] <= cu]
    out = {"ok": True, "day": day, "series": [], "marks": [], "touches": [], "latest": None, "amp": amp}
    ctx = _ctx(symbol, day)
    pc = ctx.get("prev_close") or (tb[0]["open"] if tb else None)
    done = [tb[x["j"]] for x in use]
    A, adj = predicted_amp(done, amp, pc, ctx.get("avg_amt"), amp_coef()) if amp else (amp, False)
    # 参考价：10:00（头 6 根 5 分钟K走完）定下来，当天不再变——10:00 均价线 ±（预计振幅 / 2）（app/tresearch.py run6 比过几种画法）
    if use and A:
        hi = max(b["high"] for b in done)
        lo = min(b["low"] for b in done)
        out["refs"] = {"day_high": hi, "day_low": lo, "amp_today": hi / lo - 1 if lo else None, "amp_usual": amp,
                       "amp_pred": A, "amp_adjusted": adj, "fixed": len(done) >= 6}
        if len(done) >= 6:          # 10:00 那根走完（没有振幅模型系数时用平常振幅）
            f6 = tb[:6]
            vv = sum((b["vol"] or 0) for b in f6)
            vw10 = sum(b["close"] * (b["vol"] or 0) for b in f6) / vv if vv else f6[-1]["close"]
            hs, lb = vw10 * (1 + A / 2), vw10 / (1 + A / 2)
            out["refs"].update(high_sell=round(hs, 3), low_buy=round(lb, 3), vwap10=round(vw10, 3))
            # 10:00 后第一次碰到压力线 / 支撑线：按偏离均价线和量能给经验比例
            vols, seen = [tb[j]["vol"] or 0 for j in range(6)], set()
            for x in use:
                if x["j"] < 6:
                    continue
                b = tb[x["j"]]
                med = sorted(vols)[len(vols) // 2] if vols else 1
                vr = (sum(vols[-2:]) + (b["vol"] or 0)) / 3 / med if med else 1
                for side, hit, line in (("hi", b["high"] >= hs, hs), ("lo", b["low"] <= lb, lb)):
                    if hit and side not in seen:
                        seen.add(side)
                        prev_vw = use[max(0, use.index(x) - 1)]["vwap"]
                        dev = (line / prev_vw - 1) / A
                        q, tag, note = touch_note(side, dev, vr)
                        out["touches"].append({"t": x["t"], "side": side, "line": round(line, 3), "dev": dev, "vr": vr, "quality": q, "tag": tag, "note": note})
                vols.append(b["vol"] or 0)
        last = use[-1]
        if last["top"] >= 5 and last["top_ok"]:
            out["trend_note"] = f"{last['t']} 出现明显见顶形态（{last['top']} 分：{'、'.join(last['top_why'])}）——一年数据里这种时候多半还会继续往上走，别急着高抛"
        elif last["bot"] >= 5 and last["bot_ok"]:
            out["trend_note"] = f"{last['t']} 出现明显见底形态（{last['bot']} 分：{'、'.join(last['bot_why'])}）——一年数据里这种时候多半还会继续往下走，别急着低吸"
    bst, meta = model()
    if bst is None:
        out["msg"] = "评分模型还没训练"
        return out
    names = meta["meta"]["features"]
    keep = [tmodel.FEATURES.index(n) for n in names]
    qs = meta.get("pred_quantiles")
    if not qs:
        out["msg"] = "评分模型缺分位数据，需要重训"
        return out
    rows = tmodel.day_features(hist, day, ctx, intraday.market_series(day))
    # 和训练时一样：开盘头 3 根（9:50 前）和 14:30 以后不打分（模型没学过这两段，分数会乱跳）
    rows = [r for r in rows if (not cu or r[1] <= cu) and r[0] >= 3 and r[1] < intraday.RULES["last_open"]]
    if not rows:
        return out
    X = [[(f[k] if f[k] is not None else math.nan) for k in keep] for _, _, _, f in rows]
    preds = bst.predict(X)
    prev = None
    for (j, t, c, _), p in zip(rows, preds):
        pc = _pct(float(p), qs)
        s = round((pc - 50) * 2)
        lab = "偏强" if pc >= 98 else "偏弱" if pc <= 2 else None
        out["series"].append({"t": t, "score": s, "pct": pc, "pred": float(p)})
        if lab and lab != prev:
            out["marks"].append({"t": t, "label": lab, "score": s, "price": c})
        prev = lab
    out["latest"] = out["series"][-1]
    return out
