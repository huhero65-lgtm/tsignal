import os
import socket
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


# 测试一律不联网：本地沙箱连不上外网、GitHub 上连得上，以前同一个测试两边结果不一样（12-16 收盘等待测试就是这样挂的）。
# 连外网一律当“连不上”（OSError，和真断网一样走各模块自己的出错分支），并在测试结束时提示是哪个测试想联网。
_LOCAL = {"localhost", "127.0.0.1", "::1", "testserver", "", None}
_real_gai, _real_connect = socket.getaddrinfo, socket.socket.connect
_tried = []


def _gai(host, *a, **k):
    h = host.decode() if isinstance(host, bytes) else host
    if h in _LOCAL:
        return _real_gai(host, *a, **k)
    _tried.append(h)
    raise socket.gaierror(f"测试不联网：{h}")


def _connect(self, addr):
    h = addr[0] if isinstance(addr, tuple) else None
    if h is None or h in _LOCAL or self.family == getattr(socket, "AF_UNIX", -1):
        return _real_connect(self, addr)
    _tried.append(h)
    raise ConnectionRefusedError(f"测试不联网：{h}")


@pytest.fixture(autouse=True)
def _no_network(monkeypatch, request):
    for k in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "https_proxy", "http_proxy", "all_proxy"):
        monkeypatch.delenv(k, raising=False)     # 走本机代理也算联网
    monkeypatch.setattr(socket, "getaddrinfo", _gai)
    monkeypatch.setattr(socket.socket, "connect", _connect)
    _tried.clear()
    yield
    if _tried:
        warnings.warn(f"{request.node.name} 想联网（已拦下，当作连不上）：{sorted(set(map(str, _tried)))}")


def fake_bars(n=520, seed=3, start="2021-01-04"):
    rng = np.random.default_rng(seed)
    # 带周期的随机游走，保证能产生顶底信号
    t = np.arange(n)
    c = 20 * np.exp(np.cumsum(rng.normal(0, 0.018, n)) + 0.15 * np.sin(t / 9))
    o = c * (1 + rng.normal(0, 0.006, n))
    h = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.01, n)))
    l = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.01, n)))
    dates = pd.bdate_range(start, periods=n).strftime("%Y-%m-%d")
    return pd.DataFrame({"date": dates, "open": o, "high": h, "low": l, "close": c,
                         "amount": rng.uniform(1e8, 3e8, n)})


class FakeSource:
    """测试用数据源：每只股票一段假日K，可注入实时蜡烛。"""

    def __init__(self, n=520):
        self.data = {}
        self.n = n
        self.live = {}

    def bars(self, symbol):
        if symbol not in self.data:
            self.data[symbol] = fake_bars(self.n, seed=sum(map(ord, symbol)))
        return self.data[symbol]

    def daily(self, symbol, start, end=None):
        b = self.bars(symbol)
        from app import market
        b = b[(b.date >= str(start)) & (b.date <= str(end or market.today()))].copy()
        b["is_live"] = False
        if symbol in self.live:
            row = dict(self.live[symbol], is_live=True)
            b = pd.concat([b, pd.DataFrame([row])], ignore_index=True)
        return b.reset_index(drop=True), {"name": "测试" + symbol[:6], "list_date": "2001-01-01"}

    def search(self, q, limit=20):
        return [{"symbol": "600519.SH", "name": "贵州茅台", "code": "600519"}]


@pytest.fixture()
def env(tmp_path, monkeypatch):
    """独立数据库 + 假数据源，“今天”固定在假数据最后一天。"""
    src = FakeSource()
    last = src.bars("600519.SH").date.iloc[-1]
    monkeypatch.setenv("TSIGNAL_DB", str(tmp_path / "t.db"))
    monkeypatch.setenv("TSIGNAL_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("TSIGNAL_BACKUP_DIR", str(tmp_path / "bk"))
    monkeypatch.setenv("TSIGNAL_REVIEW_DIR", str(tmp_path / "reviews"))
    monkeypatch.setenv("TSIGNAL_TODAY", last)
    monkeypatch.setenv("TSIGNAL_SOURCE", "parquet")   # 测试不联网（证券列表也不下载）
    monkeypatch.setenv("WECOM_WEBHOOK", "https://example.invalid/hook")
    monkeypatch.delenv("HITHINK_FINANCE_API_KEY", raising=False)   # 部署流程的测试步骤能看到真钥匙：测试一律当没配，不联网
    from app import config, datasource, db, push
    config.reload()
    db.reset_for_tests()
    datasource.set_source(src)
    sent = []
    monkeypatch.setattr(push, "_post", lambda p: sent.append(p))
    import chinese_calendar
    monkeypatch.setattr(chinese_calendar, "is_holiday", lambda d: d.weekday() >= 5)
    yield {"src": src, "sent": sent, "today": last}
    db.reset_for_tests()
    datasource.set_source(None)
