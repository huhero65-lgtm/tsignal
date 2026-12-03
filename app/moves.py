"""大涨大跌的分类和全市场历史统计（个股分析“今天为什么涨 / 跌”“后续怎么走”用）。

分类只看当天日K：涨停 / 冲板回落（盘中摸到涨停、收盘没封住）/ 大涨（≥5%）/ 跌停 / 大跌（≤−5%），
再按量能（成交额是前 5 日均额的 2 倍以上算放量）、60 日区间位置（≥80% 高位、≤20% 低位）、涨跌幅限制（10% / 20%）分组。
全市场统计由 research/exp_moves.py 生成 app/move_stats.json（2016–2023 全部 A 股 + 2024-01~2026-12 全部 A 股）。
"""
import json
from functools import lru_cache
from pathlib import Path

import numpy as np

KINDS = ("涨停", "冲板回落", "大涨", "跌停", "大跌")
BIG = 0.05


def limit_pct(symbol, name=""):
    """涨跌幅限制：北交所 30%；创业板、科创板 20%（ST 也是 20%）；主板 10%，主板 ST 5%。"""
    code = symbol.split(".")[0]
    if symbol.endswith(".BJ"):
        return 0.30
    if code.startswith(("300", "301", "688", "689")):
        return 0.20
    return 0.05 if "ST" in (name or "").upper() else 0.10


def kind_of(pc, h, c, lim):
    """当天类型；不是大涨大跌返回 None。pc 昨收，h 最高，c 收盘（同一复权口径）。"""
    if not (pc > 0):
        return None
    chg, hi = c / pc - 1, h / pc - 1
    if chg >= lim - 0.003:
        return "涨停"
    if chg <= -lim + 0.003:
        return "跌停"
    if hi >= lim - 0.003:
        return "冲板回落"
    if chg >= BIG:
        return "大涨"
    if chg <= -BIG:
        return "大跌"
    return None


def vol_bucket(vr):
    return "放量" if vr is not None and np.isfinite(vr) and vr >= 2 else "常量"


def pos_bucket(pos):
    if pos is None or not np.isfinite(pos):
        return "中部"
    return "高位" if pos >= 0.8 else "低位" if pos <= 0.2 else "中部"


def key(kind, vb, pb, lim):
    return f"{'20cm' if lim >= 0.195 else '10cm'}|{kind}|{vb}|{pb}"


@lru_cache(maxsize=1)
def _stats():
    f = Path(__file__).with_name("move_stats.json")
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def lookup(kind, vb, pb, lim):
    """全市场同类事件之后的表现 {n, r1, up1, r5, up5, r10, up10} 和同口径的全部交易日基准。"""
    s = _stats()
    cell = (s.get("cells") or {}).get(key(kind, vb, pb, lim))
    base = (s.get("base") or {}).get("20cm" if lim >= 0.195 else "10cm")
    return cell, base, s.get("span")
