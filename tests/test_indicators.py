"""指标包自检：分数范围、无未来函数（追加未来数据不改变历史分数）。"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from indicators import INDICATORS, compute_all, label  # noqa: E402


def fake_kline(n=320, seed=1):
    rng = np.random.default_rng(seed)
    c = 20 * np.exp(np.cumsum(rng.normal(0, 0.02, n)))
    o = c * (1 + rng.normal(0, 0.005, n))
    h = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.01, n)))
    l = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.01, n)))
    return pd.DataFrame({"date": pd.bdate_range("2024-01-01", periods=n), "open": o, "high": h,
                         "low": l, "close": c, "amount": rng.uniform(1e8, 3e8, n)})


def test_score_range_and_warmup():
    g = compute_all(fake_kline())
    for k in INDICATORS:
        s = g["score_" + k].iloc[120:]          # 量价 v2 前 120 根不打分
        assert s.notna().all(), k
        assert s.between(-100, 100).all(), k
    assert label(g.score_composite.iloc[-1], "composite") in {"顶部区域", "偏顶", "中性", "偏底", "底部区域"}


def test_no_lookahead():
    full = fake_kline()
    a = compute_all(full.iloc[:250])
    b = compute_all(full)
    for k in INDICATORS:
        pd.testing.assert_series_equal(a["score_" + k], b["score_" + k].iloc[:250], check_names=False)
