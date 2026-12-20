"""因子分：日K更新（同花顺数据包 + 腾讯补当天）、复权、打分、账户买入跟踪、接口。用假数据，不联网。"""
import datetime as dt

import numpy as np
import pandas as pd
import pytest

from test_app import app_env, client  # noqa: F401

N, D = 160, 330


def _days(end, n):
    out, d = [], dt.date.fromisoformat(end)
    while len(out) < n:
        if d.weekday() < 5:
            out.append(str(d))
        d -= dt.timedelta(days=1)
    return out[::-1]


def _bars(dates, syms, seed=1):
    rng = np.random.default_rng(seed)
    rows = []
    for j, s in enumerate(syms):
        p = 10 + j % 7
        for d in dates:
            r = rng.normal(0, 0.02)
            o = p * (1 + rng.normal(0, 0.005))
            p *= 1 + r
            h, lo = max(o, p) * (1 + abs(rng.normal(0, 0.01))), min(o, p) * (1 - abs(rng.normal(0, 0.01)))
            v = rng.uniform(1e6, 5e6)
            rows.append((s, d, o, h, lo, p, v, v * (o + h + lo + p) / 4))
    return pd.DataFrame(rows, columns=["symbol", "date", "open", "high", "low", "close", "vol", "amt"])


def _dump(df):
    """转成同花顺数据包的列名。"""
    ms = df.date.map(lambda d: int(pd.Timestamp(d, tz="Asia/Shanghai").timestamp() * 1000))
    return pd.DataFrame({"thscode": df.symbol, "currency": "CNY", "interval": "1d", "adjusted": "none", "date_ms": ms,
                         "open_price": df.open, "high_price": df.high, "low_price": df.low, "close_price": df.close,
                         "volume": df.vol, "turnover": df.amt})


@pytest.fixture
def fx(app_env, monkeypatch, tmp_path):  # noqa: F811
    from app import config, factors, hithink, quotes
    today = app_env["today"]
    dates = _days(today, D)
    syms = [f"{600000 + j:06d}.SH" for j in range(N)]
    full = _bars(dates, syms)
    names = {s: f"股票{s[:6]}" for s in syms}
    names[syms[3]] = "*ST测试"
    monkeypatch.setattr(factors, "_names", lambda: names)
    monkeypatch.setattr(config, "S", config.S.__class__(**{**config.S.__dict__, "hithink_key": "K"}))
    adj = pd.DataFrame({"thscode": [syms[0]], "ticker": [syms[0][:6]],
                        "ex_date_ms": [int(pd.Timestamp(dates[-50], tz="Asia/Shanghai").timestamp() * 1000)],
                        "dividend_per_share": [0.0], "per_share_bonus": [1.0], "allotment_ratio": [0.0], "allotment_price": [0.0], "currency": ["CNY"]})
    # 除权：第 0 只在倒数第 50 天 10 送 10，不复权价格从那天起减半
    full.loc[(full.symbol == syms[0]) & (full.date >= dates[-50]), ["open", "high", "low", "close"]] /= 2
    calls = []

    def dump(kind, dest):
        calls.append(kind)
        if kind == "adjustment-factors":
            adj.to_parquet(dest, index=False)
        elif kind == "daily-k":
            _dump(full[full.date < today]).to_parquet(dest, index=False)
        else:
            _dump(full[full.date.isin(dates[-11:-1])]).to_parquet(dest, index=False)
        return dest, 1
    monkeypatch.setattr(hithink, "dump", dump)
    last = full[full.date == today].set_index("symbol")

    def qget(ss):
        out = {}
        for s in ss:
            if s in last.index:
                b = last.loc[s]
                out[s] = {"price": b.close, "prev_close": None, "open": b.open, "high": b.high, "low": b.low, "amount": b.amt,
                          "turnover": b.vol / 1e8 * 100, "float_shares": 1e8, "time": f"{today} 15:00:03", "halted": False}
        return out
    monkeypatch.setattr(quotes, "get", qget)
    return {"factors": factors, "dates": dates, "syms": syms, "calls": calls, "today": today, "full": full}


def test_refresh_panel_and_score(fx):
    F, dates, syms, today = fx["factors"], fx["dates"], fx["syms"], fx["today"]
    r = F.refresh(today)
    assert r["full"] and r["tx_today"] == N and r["last"] == today and r["days"] == D
    assert fx["calls"] == ["daily-k", "adjustment-factors"]
    P = F.FxPanel()
    assert P.T == F.LOOK and P.N == N
    j = list(P.syms).index(syms[0])
    i = list(P.dates).index(dates[-50])
    raw = fx["full"].set_index(["symbol", "date"]).close
    # 复权后除权日前后连续：除权前的价格乘 0.5
    assert P.close[i - 1, j] == pytest.approx(raw[(syms[0], dates[-51])] * 0.5)
    assert P.close[i, j] == pytest.approx(raw[(syms[0], dates[-50])])
    assert not P.U[-1, list(P.syms).index(syms[3])]               # ST 不进股票池
    assert P.U[-1].sum() == N - 1
    assert P.to[-1, j] == pytest.approx(raw.index.size and fx["full"].set_index(["symbol", "date"]).vol[(syms[0], today)] / 1e8 * 100)
    n = F.score(P=P)
    assert n == N - 1
    got = F.latest(syms)
    v = [x["lgb"] for x in got.values()]
    assert len(got) == N - 1 and 0 < min(v) and max(v) == 1.0
    assert sum(x["low"] for x in got.values()) == pytest.approx((N - 1) * 0.2, abs=2)
    # 第二天：10 日增量包 + 已有数据
    r2 = F.refresh(today)
    assert not r2["full"] and fx["calls"][-2:] == ["daily-k-10d", "adjustment-factors"] and r2["rows"] == r["rows"]


def test_daily_tag_track_and_api(fx, app_env):  # noqa: F811
    from app import db, dbl
    F, syms, dates, today = fx["factors"], fx["syms"], fx["dates"], fx["today"]
    F.daily(today, back=12)
    assert db.q1("SELECT COUNT(DISTINCT date) n FROM fx_score")["n"] == 12
    dbl.init()
    b1, b2 = dates[-11], dates[-3]
    with db.tx() as cx:
        for d, s in ((b1, syms[5]), (b2, syms[6])):
            cx.execute("INSERT INTO dbl_trade(date,symbol,side,shares,price,amount,fee) VALUES(?,?,'buy',100,10,1000,1)", (d, s))
    assert F.tag(today) == 2 and F.tag(today) == 0
    t = db.q1("SELECT * FROM fx_tag WHERE symbol=?", (syms[5],))
    assert t["ref_date"] == dates[-12] and t["lgb"] is not None and t["account"] == "dbl"
    out = F.track_all()
    rows = {r["symbol"]: r for r in out["dbl"]["rows"]}
    assert rows[syms[5]]["r5"] is not None and rows[syms[5]]["r10"] is not None
    assert rows[syms[6]]["r5"] is None                               # 买入后还不满 5 天
    c = client(app_env, "admin", "Admin1234")
    js = c.get("/api/fx/track?account=dbl").json()
    assert len(js["rows"]) == 2 and js["low"] == 0.2
    assert c.get("/api/fx/track?account=nope").status_code == 400
    st = c.get("/api/fx/status").json()
    assert st["score_days"] == 12 and st["n_features"] == 49
    c2 = client(app_env, "lisi", "Lisi12345")
    assert c2.get("/api/fx/track?account=bvol").status_code == 200
    assert c2.get("/api/fx/status").status_code == 403
    assert c2.post("/api/admin/fx/rebuild").status_code == 403
    v = c.get("/api/dbl").json()
    assert "watch" in v
