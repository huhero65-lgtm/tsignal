"""同花顺金融数据服务（fuyao.aicubes.cn，官方开源项目 HiThink-Tech/Financial-API；2026-12-20 起）。

钥匙：HITHINK_FINANCE_API_KEY（GitHub Secrets → 服务器 secrets.env），只放在请求头 X-api-key，不写日志、不出现在页面。
- REST：返回 {"code": 0, "data": ...}；2002 / 2004 = 钥匙不对；4001 = 限流（rate_limited 降频重试，daily_limited 今天额度用完、不再重试）；
  4040 = 数据还没准备好；5xxx = 服务端错误（可重试）
- 全市场数据包（Market Dumps）：先拿 5 分钟有效的预签名下载链接，再下载 Parquet
  daily-k = 全 A 股约 10 年不复权日K（约 945 万行）；daily-k-10d = 最近 10 个交易日（每天增量）；adjustment-factors = 全部复权事件
  日K列：thscode, date_ms（上海时区零点的毫秒）, open/high/low/close_price, volume（股）, turnover（成交额，元）
预签名链接也是临时凭据，同样不写日志。
"""
import logging
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from . import config

log = logging.getLogger(__name__)
BASE = "https://fuyao.aicubes.cn"
DUMPS = ("daily-k", "daily-k-10d", "adjustment-factors")
MIN_GAP = 0.25                     # 两次请求至少隔 0.25 秒（官方建议避免突发和高并发）
_lock = threading.Lock()
_last = {"t": 0.0}
state = {"ok": None, "at": None, "error": None, "calls": 0, "quota": None}


class HithinkError(Exception):
    pass


class QuotaError(HithinkError):
    """今天的额度用完了（daily_limited）。"""


class NotReady(HithinkError):
    """数据还没准备好（4040）。"""


def configured():
    return bool(config.S.hithink_key)


def _headers():
    return {"X-api-key": config.S.hithink_key, "Accept": "application/json", "User-Agent": "tsignal/1.0"}


def _throttle():
    with _lock:
        gap = time.time() - _last["t"]
        if gap < MIN_GAP:
            time.sleep(MIN_GAP - gap)
        _last["t"] = time.time()


def _mark(ok, error=None):
    state.update(ok=ok, at=time.strftime("%Y-%m-%d %H:%M:%S"), error=error)
    state["calls"] += 1
    try:
        from . import health
        health.mark("hithink", "ok" if ok else "missing", "" if ok else (error or "")[:120])
    except Exception:       # noqa: BLE001
        pass


def get(path, params=None, timeout=20, retries=2):
    """GET /api/...，返回 data。出错抛 HithinkError（子类 QuotaError / NotReady）。"""
    if not configured():
        raise HithinkError("没有配置 HITHINK_FINANCE_API_KEY")
    last = None
    for k in range(retries + 1):
        _throttle()
        try:
            r = httpx.get(BASE + path, params=params or {}, headers=_headers(), timeout=timeout, follow_redirects=False)
        except httpx.HTTPError as e:
            last = f"网络错误 {type(e).__name__}"
            time.sleep(1.5 * (k + 1))
            continue
        if 300 <= r.status_code < 400:
            _mark(False, f"接口返回跳转 {r.status_code}，没有跟")
            raise HithinkError(f"接口返回跳转 {r.status_code}")
        try:
            body = r.json()
        except ValueError:
            last = f"HTTP {r.status_code}，不是 JSON"
            if r.status_code >= 500:
                time.sleep(1.5 * (k + 1))
                continue
            break
        code, msg = body.get("code"), str(body.get("message") or "")
        if code == 0:
            _mark(True)
            return body.get("data")
        if code in (2002, 2004):
            _mark(False, "API Key 无效或没有权限")
            raise HithinkError(f"API Key 无效或没有权限（{code}）")
        if code == 4001:
            if msg.partition(";")[0].endswith("daily_limited"):
                state["quota"] = time.strftime("%Y-%m-%d")
                _mark(False, "今天额度用完了")
                raise QuotaError("同花顺接口今天额度用完了")
            last = "请求太快，被限流"
            time.sleep(2.0 * (k + 1))
            continue
        if code == 4040:
            raise NotReady(msg or "数据还没准备好")
        last = f"code={code} {msg[:80]}"
        if isinstance(code, int) and code >= 5000:
            time.sleep(1.5 * (k + 1))
            continue
        break
    _mark(False, last)
    raise HithinkError(last or "请求失败")


def dump(kind, dest, timeout=600):
    """下载全市场数据包到 dest（Parquet）。返回 dest 路径和文件大小。"""
    if kind not in DUMPS:
        raise ValueError(kind)
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    for k in range(2):                                   # 链接只有 5 分钟有效：下载失败就重新签一次
        data = get(f"/api/dump/market-dumps/{kind}/download-url") or {}
        url = data.get("presigned_url") or ""
        p = urlsplit(url)
        if p.scheme != "https" or not p.hostname or p.username or p.password:
            raise HithinkError("下载链接不合规（不是 https）")
        part = dest.with_suffix(dest.suffix + ".part")
        try:
            with httpx.stream("GET", url, timeout=timeout, follow_redirects=False) as r:
                if r.status_code != 200:
                    raise HithinkError(f"下载 HTTP {r.status_code}")
                with open(part, "wb") as f:
                    for chunk in r.iter_bytes(1 << 20):
                        f.write(chunk)
            part.replace(dest)
            return dest, dest.stat().st_size
        except (httpx.HTTPError, HithinkError) as e:
            log.warning("同花顺数据包 %s 下载失败（第 %s 次）：%s", kind, k + 1, type(e).__name__)
            part.unlink(missing_ok=True)
            last = e
    raise HithinkError(f"数据包 {kind} 下载失败：{type(last).__name__}")


def probe():
    """管理员检查：钥匙在不在、接口通不通、10 日包能不能下（返回不含钥匙和链接的摘要）。"""
    out = {"configured": configured()}
    if not configured():
        return out
    try:
        d = get("/api/a-share/prices/snapshot", {"thscodes": "600519.SH,000001.SZ"})
        items = (d or {}).get("item") or (d if isinstance(d, list) else [])
        out["snapshot"] = {"n": len(items), "keys": sorted(items[0].keys()) if items else []}
    except HithinkError as e:
        out["snapshot_error"] = str(e)
    try:
        import pandas as pd
        path, size = dump("daily-k-10d", Path(config.S.db_path).parent / "fx" / "probe-10d.parquet")
        df = pd.read_parquet(path)
        dates = pd.to_datetime(df.date_ms, unit="ms", utc=True).dt.tz_convert("Asia/Shanghai").dt.strftime("%Y-%m-%d")
        out["daily_k_10d"] = {"bytes": size, "rows": len(df), "symbols": int(df.thscode.nunique()), "columns": list(df.columns),
                              "dates": sorted(dates.unique().tolist()),
                              "sample": df[df.thscode == "600519.SH"].assign(date=dates).drop(columns=["date_ms"]).tail(2).to_dict("records")}
        path.unlink(missing_ok=True)
    except Exception as e:      # noqa: BLE001
        out["dump_error"] = f"{type(e).__name__}: {e}"[:200]
    out["state"] = {k: v for k, v in state.items()}
    return out
