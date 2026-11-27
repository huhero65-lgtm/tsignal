"""信号参数与设置。

阈值等参数带生效日期：修改只影响生效日之后的新信号，已在跟踪中的一轮按卖出当日的参数走完。
回放时按每一天查当天生效的参数，所以历史信号不会因为改参数而变化。
"""
import copy

from indicators import INDICATORS, SHORT_NAMES, THRESHOLDS, TRACK_PARAMS

from . import db

BASE = {"thresholds": {k: list(v) for k, v in THRESHOLDS.items()}, **TRACK_PARAMS}
DEFAULT_PUSH = {"intraday": True, "close": True, "failure": True, "empty": False}
# 新指标上线默认“只上排行榜”，实盘表现稳定后由管理员改为“启用”（docs/strategy.md 第 7 节）
DEFAULT_MODES = {"chan2": "board"}


def indicator_keys():
    return list(INDICATORS)


def short(k):
    return SHORT_NAMES.get(k, k)


def full_name(k):
    return INDICATORS[k][0] if k in INDICATORS else k


def signal_name(k, side):
    return short(k) + ("卖出" if side == "sell" else "买入")


def main_indicator():
    m = db.get_setting("main_indicator", "composite")
    return m if m in INDICATORS else "composite"


def modes():
    """每个指标的用途：on = 推送 + 今日信号；board = 只上排行榜。"""
    m = db.get_setting("indicator_modes", {}) or {}
    return {k: (m.get(k) if m.get(k) in ("on", "board") else DEFAULT_MODES.get(k, "on")) for k in INDICATORS}


def enabled_indicators():
    """启用的指标，主指标排在最前。"""
    md = modes()
    main = main_indicator()
    ks = [k for k in INDICATORS if md[k] == "on"]
    return sorted(ks, key=lambda k: (k != main, list(INDICATORS).index(k)))


def history():
    h = db.get_setting("param_history")
    if not h:
        h = [{"from": "1900-01-01", **copy.deepcopy(BASE)}]
    return h


def at(date):
    """date（YYYY-MM-DD）当天生效的参数。"""
    cur = history()[0]
    for h in history():
        if h["from"] <= date:
            cur = h
    out = copy.deepcopy(BASE)
    out.update({k: v for k, v in cur.items() if k not in ("thresholds", "from")})
    out["thresholds"].update(cur.get("thresholds", {}))
    return out


def current():
    return at("9999-12-31")


def differs_from_backtest():
    c = current()
    return any(c["thresholds"][k] != BASE["thresholds"][k] for k in INDICATORS) or any(
        c[k] != BASE[k] for k in TRACK_PARAMS)


def update(new, effective_from):
    """写入一条新参数，从 effective_from（通常是下一个交易日）起生效。"""
    h = [x for x in history() if x["from"] < effective_from]
    entry = {"from": effective_from, **copy.deepcopy(current())}
    if "thresholds" in new:
        for k, v in new["thresholds"].items():
            if k in INDICATORS:
                s, b = float(v[0]), float(v[1])
                if not (-100 <= b < s <= 100):
                    raise ValueError(f"{short(k)} 阈值不合理：卖出 {s}，底部 {b}")
                entry["thresholds"][k] = [s, b]
    for k, lo, hi in (("tp_atr", 0.5, 10), ("sl_atr", 0.5, 10), ("max_days", 5, 250)):
        if k in new:
            v = float(new[k])
            if not lo <= v <= hi:
                raise ValueError(f"{k} 超出范围 {lo}–{hi}")
            entry[k] = int(v) if k == "max_days" else v
    h.append(entry)
    db.put_setting("param_history", h)


def reset_to_backtest(effective_from):
    update({"thresholds": BASE["thresholds"], **TRACK_PARAMS}, effective_from)


def push_switches():
    p = dict(DEFAULT_PUSH)
    p.update(db.get_setting("push_switches", {}) or {})
    return p
