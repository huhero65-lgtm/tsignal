"""做T顶底指标包：输入单只股票日K，输出各指标 -100~100 的分数（高=偏顶，低=偏底）。"""
from .core import (INDICATORS, SHORT_NAMES, SIGNAL_NAMES, THRESHOLDS, TRACK_PARAMS, base_features,
                   compute_all, label, vp_patterns, VP_INFO)

__version__ = "1.5.0"
