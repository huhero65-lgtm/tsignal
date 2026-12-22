"""同花顺数据服务客户端：错误码处理、不泄露钥匙。"""
import httpx
import pytest

from app import config, hithink
from test_app import app_env, client  # noqa: F401


class R:
    def __init__(self, status, body):
        self.status_code, self._b = status, body

    def json(self):
        if isinstance(self._b, Exception):
            raise self._b
        return self._b


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setattr(config, "S", config.S.__class__(**{**config.S.__dict__, "hithink_key": "SECRET-KEY-123"}))
    monkeypatch.setattr(hithink, "MIN_GAP", 0)
    monkeypatch.setattr(hithink.time, "sleep", lambda s: None)


def test_not_configured(monkeypatch):
    monkeypatch.setattr(config, "S", config.S.__class__(**{**config.S.__dict__, "hithink_key": ""}))
    assert not hithink.configured()
    with pytest.raises(hithink.HithinkError, match="没有配置"):
        hithink.get("/api/x")
    assert hithink.probe() == {"configured": False}


def test_codes(key, monkeypatch):
    seen = []

    def fake(url, params=None, headers=None, timeout=None, follow_redirects=None):
        seen.append(headers["X-api-key"])
        return queue.pop(0)
    monkeypatch.setattr(hithink.httpx, "get", fake)
    queue = [R(200, {"code": 0, "data": {"item": [1]}})]
    assert hithink.get("/api/x") == {"item": [1]}
    assert seen == ["SECRET-KEY-123"]
    queue = [R(200, {"code": 2002, "message": "bad key"})]
    with pytest.raises(hithink.HithinkError) as e:
        hithink.get("/api/x")
    assert "SECRET" not in str(e.value)
    queue = [R(429, {"code": 4001, "message": "User quota exceeded: rate_limited"}), R(200, {"code": 0, "data": 5})]
    assert hithink.get("/api/x") == 5
    queue = [R(429, {"code": 4001, "message": "User quota exceeded: daily_limited;明日再试"})]
    with pytest.raises(hithink.QuotaError):
        hithink.get("/api/x")
    queue = [R(200, {"code": 4040, "message": "not ready"})]
    with pytest.raises(hithink.NotReady):
        hithink.get("/api/x")
    queue = [R(302, {})]
    with pytest.raises(hithink.HithinkError, match="跳转"):
        hithink.get("/api/x")
    queue = [R(503, ValueError()), R(503, ValueError()), R(503, ValueError())]
    with pytest.raises(hithink.HithinkError):
        hithink.get("/api/x")


def test_dump_rejects_non_https(key, monkeypatch, tmp_path):
    monkeypatch.setattr(hithink, "get", lambda path, params=None: {"presigned_url": "http://evil/x.parquet"})
    with pytest.raises(hithink.HithinkError, match="https"):
        hithink.dump("daily-k-10d", tmp_path / "a.parquet")
    with pytest.raises(ValueError):
        hithink.dump("nope", tmp_path / "a.parquet")


def test_probe_endpoint_admin_only(app_env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(config, "S", config.S.__class__(**{**config.S.__dict__, "hithink_key": ""}))
    c = client(app_env, "admin", "Admin1234")
    assert c.post("/api/admin/hithink/probe").json() == {"configured": False}
    c2 = client(app_env, "lisi", "Lisi12345")
    assert c2.post("/api/admin/hithink/probe").status_code == 403


def test_tencent_daily_falls_back_to_baostock(monkeypatch):
    """腾讯日K接口出错（HTTP 错误）→ 重试一次 → 改用 BaoStock 前复权日K；报错里写明是哪只、几号错误。"""
    import httpx
    from app import datasource

    class R:
        status_code = 403
        text = "forbidden"
        def raise_for_status(self):
            raise httpx.HTTPStatusError("x", request=None, response=self)
    src = datasource.TencentSource()
    monkeypatch.setattr(src.http, "get", lambda *a, **k: R())
    monkeypatch.setattr(datasource.time, "sleep", lambda s: None)
    try:
        src._page("sz300386", "2026-11-01", None)
        raise AssertionError("应该报错")
    except datasource.SourceError as e:
        assert "sz300386" in str(e) and "HTTP 403" in str(e)

    class RS:
        def __init__(self, rows):
            self.rows, self.i, self.error_code, self.error_msg = rows, -1, "0", ""
        def next(self):
            self.i += 1
            return self.i < len(self.rows)
        def get_row_data(self):
            return self.rows[self.i]

    class BS:
        def login(self):
            return RS([])
        def logout(self):
            pass
        def query_history_k_data_plus(self, code, fields, start_date=None, end_date=None, frequency="d", adjustflag="3"):
            assert code == "sz.300386" and frequency == "d" and adjustflag == "2"
            return RS([["2026-12-17", "10", "10.5", "9.8", "10.2", "1e8"], ["2026-12-18", "10.2", "10.6", "10.1", "10.4", "1.2e8"]])
        def query_stock_basic(self, code=""):
            return RS([[code, "飞天诚信"]])
    orig = datasource.baostock_daily
    monkeypatch.setattr(datasource, "baostock_daily", lambda s, start, end=None: orig(s, start, end, bs=BS()))
    df, meta = src.daily("300386.SZ", "2026-12-01")
    assert list(df["date"]) == ["2026-12-17", "2026-12-18"] and meta["name"] == "飞天诚信" and meta["source"] == "baostock"
    assert df["close"].iloc[-1] == 10.4 and not df["is_live"].any()
