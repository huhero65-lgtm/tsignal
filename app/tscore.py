"""持仓分时图上的“相对大盘强弱分”和“今日高抛 / 低吸参考价”（2026-12-22，用户同意：先这么做）。

- 相对大盘强弱分：评分模型 v2（app/tmodel.py，一年 5 分钟线训练，学“接下来 60 分钟比大盘多涨 / 多跌多少”）每根走完的 5 分钟K打一次分，
  按训练时预测值的百分位换算成 −100（明显弱于大盘）～ +100（明显强于大盘）；≥ 98 分位标“偏强”、≤ 2 分位标“偏弱”。
  只在 9:50–14:25 打分（和训练时一样）。
  一年回测里它能判断相对大盘的强弱（后半年排序相关 0.06），但判断不了绝对涨跌——大盘往哪走要自己判断。
  实时的大盘用中证 1000 分钟线（训练时用的是 125 只票的平均走势，量级接近）。
- 参考价：平常的日内振幅 = 前 5 天振幅（最高 / 最低 − 1）中位数；今天低点出来后，高抛参考价 = 今日最低 ×（1 + 平常振幅），
  高点出来后，低吸参考价 = 今日最高 ÷（1 + 平常振幅）——“如果今天按平常的振幅走，高点 / 低点大概在这儿”。
- 波段延续提醒：最后一根走完的K线见顶 / 见底分 ≥ 5 时提示——一年数据里这种时候多半波段还会继续，别急着逆着做。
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


def live(symbol, m5=None, closed_until=None):
    """今天每根走完的 5 分钟K的强弱分 + 参考价 + 延续提醒。"""
    from . import tmodel
    m5 = m5 if m5 is not None else intraday.fetch(symbol, "m5")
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
    out = {"ok": True, "day": day, "series": [], "marks": [], "latest": None, "amp": amp}
    # 参考价（用走完的K线）
    if use:
        hi = max(tb[x["j"]]["high"] for x in use)
        lo = min(tb[x["j"]]["low"] for x in use)
        out["refs"] = {"high_sell": round(lo * (1 + amp), 3) if amp else None, "low_buy": round(hi / (1 + amp), 3) if amp else None,
                       "day_high": hi, "day_low": lo, "amp_today": hi / lo - 1 if lo else None, "amp_usual": amp}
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
    rows = tmodel.day_features(hist, day, _ctx(symbol, day), intraday.market_series(day))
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
