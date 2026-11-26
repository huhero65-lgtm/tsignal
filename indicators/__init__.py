"""做T顶底指标包：输入单只股票日K，输出各指标 -100~100 的分数（高=偏顶，低=偏底）。"""
from .core import INDICATORS, SIGNAL_NAMES, THRESHOLDS, base_features, compute_all, label

__version__ = "1.0.0"
