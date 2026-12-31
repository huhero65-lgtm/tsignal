"""放量见顶：规则、突破标记、收盘记录。用假数据，不联网。"""
from test_app import app_env  # noqa: F401


def _day(d, spike=None, after=None, mult=2.5, k0=20):
    from app.tresearch10 import SLOT
    out = []
    for t, i in SLOT.items():
        p = 10 if spike is None else 10 + .6 * min(i, k0) / k0
        b = {"dt": f"{d} {t}", "open": p, "high": p + .01, "low": p - .01, "close": p + .005, "vol": 1000}
        if spike is not None and i == k0:
            b.update(open=p, high=p + .2, low=p - .05, close=p - .03, vol=1000 * mult)
        elif spike is not None and i > k0:
            b.update(open=10.5, high=after or 10.5, low=10.3, close=10.4)
        out.append(b)
    return out


def test_voltop(app_env, monkeypatch):  # noqa: F811
    from app import db, intraday, quotes, voltop
    A, B = "2026-12-22", "2026-12-23"; S = "688371.SH"; prev = _day(A)
    ev = voltop.scan(_day(B, 1), 10, .2)
    assert len(ev) == 1 and ev[0]["t"] == "11:15" and not ev[0]["strong"] and ev[0]["ratio"] == 2.5 and ev[0]["broken"] is None
    assert voltop.scan(_day(B, 1, mult=3.2), 10, .2)[0]["strong"] and voltop.scan(_day(B, 1, after=10.9), 10, .2)[0]["broken"] == "11:20"
    d = _day(B, 1); assert not ev[0]["shape"]
    for x in d[:8]:
        x["vol"] = 2800
    assert voltop.scan(d, 10, .2)[0]["shape"]                   # 开盘量大、越涨越缩、最后又放出来
    assert voltop.scan(_day(B, 1, mult=1.8), 10, .2) == [] and voltop.scan(_day(B, 1), 10.5, .2) == [] and voltop.scan(_day(B, 1), 10, .08) == []      # 量不够 / 涨幅不够 / 碰到涨停
    assert voltop.scan(_day(B, 1)[1:], 10, .2) == [] and voltop.scan(_day(B, 1, k0=3), 10, .2) == []      # 缺K线 / 太早
    r = voltop.compute(S, "m5", m5=prev + _day(B, 1), closed_until="11:10"); assert r["ok"] and r["events"] == []      # 那根还没走完
    assert len(voltop.compute(S, "line", m5=prev + _day(B, 1), closed_until="11:15")["events"]) == 1
    monkeypatch.setattr(quotes, "get", lambda x: {}); monkeypatch.setattr(intraday, "stored", lambda s, f: prev + _day(B, 1))
    assert voltop.record(B, [S]) == (1, 1) and voltop.record(B, [S]) == (1, 1)
    x = db.q1("SELECT * FROM vol_top"); assert x["is_top"] == 1 and abs(x["ret"] - (1 - 10.4 / 10.5 - .0013)) < 1e-9 and voltop.stats()["n"] == 1
