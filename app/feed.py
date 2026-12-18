"""Supabase 中转（2026-12-04 起）：Claude 定时任务运行时没有 GitHub 权限、也连不上这台服务器，
只能用连接的 Supabase。所以：

- 收盘后服务器把跟踪板块的数据（watch.json 同样内容）写进 Supabase 表 tsignal_watch，板块点评任务从那里读；
- 盘后复盘、板块点评任务把文章写进 Supabase 表 tsignal_articles（kind = review / sector，每天一条）；
- 底部放量选股任务（每个交易日 14:24 左右）把 10 只选股写进 tsignal_picks（date, symbol, name, rank, data），服务器盘中取回；
- 服务器每 5 分钟（18:00–22:00）取回最近几天的文章，存成 reviews/YYYY-MM-DD.md、reviews/sectors/YYYY-MM-DD.md，
  页面照旧读服务器上的文件；当天的复盘第一次取到时推一次企业微信群。

服务器只用 Supabase 的公开（publishable）密钥：表开了行级权限，文章表只能读，板块数据表只能写这一张。
地址和密钥在 secrets.env（SUPABASE_URL / SUPABASE_KEY），不写进代码和日志。
"""
import datetime as dt
import json
import logging

import httpx

from . import config, market

log = logging.getLogger("tsignal.feed")


class FeedError(Exception):
    pass


def _conf():
    """(地址, 公开密钥)：优先 secrets.env；没有就用管理员在设置页填的（存在服务器数据库里，接口不回显）。"""
    if config.S.supabase_url and config.S.supabase_key:
        return config.S.supabase_url, config.S.supabase_key
    from . import db
    try:
        return (db.get_setting("feed_supabase_url") or ""), (db.get_setting("feed_supabase_key") or "")
    except Exception:              # noqa: BLE001
        return "", ""


def configured():
    u, k = _conf()
    return bool(u and k)


def set_conf(url, key):
    """管理员设置中转地址和公开密钥（只接受 Supabase 项目地址和公开密钥）。"""
    import re
    from . import db
    url, key = (url or "").strip().rstrip("/"), (key or "").strip()
    if not re.fullmatch(r"https://[a-z0-9]{20}\.supabase\.co", url):
        raise ValueError("地址应为 https://<项目>.supabase.co")
    if not (key.startswith("sb_publishable_") or key.startswith("eyJ")) or len(key) > 400:
        raise ValueError("只接受 Supabase 的公开（publishable / anon）密钥，不要填 service_role / secret 密钥")
    db.put_setting("feed_supabase_url", url)
    db.put_setting("feed_supabase_key", key)


def _client():
    u, k = _conf()
    h = {"apikey": k, "Content-Type": "application/json"}
    if k.startswith("eyJ"):                       # 旧版 anon 密钥（JWT）也放进 Authorization；新版 sb_publishable_ 只放 apikey
        h["Authorization"] = f"Bearer {k}"
    return httpx.Client(base_url=u.rstrip("/") + "/rest/v1", timeout=20, headers=h)


def push_watch(data):
    """把当天跟踪板块的数据写进 tsignal_watch（同一天覆盖）。"""
    if not configured():
        return False
    try:
        with _client() as c:
            r = c.post("/tsignal_watch", params={"on_conflict": "date"},
                       headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
                       content=json.dumps({"date": data["date"], "content": data}, ensure_ascii=False).encode("utf-8"))
        if r.status_code >= 300:
            raise FeedError(f"HTTP {r.status_code}：{r.text[:120]}")
        return True
    except (httpx.HTTPError, FeedError) as e:
        log.warning("板块数据写进 Supabase 失败：%s", e)
        return False


ML_KEYS = ("theme", "stage", "note", "lb", "lbNames", "zt", "dt", "mainlines")


def pull_mainlines(days=7):
    """取回 Claude 每天写在 study_market 里的主线（theme、mainlines 等），存进本地 claude_mainline。返回这次新存或变了的日期。
    本地还没有时取最近 120 天。"""
    from . import db
    if not configured():
        return []
    if not db.q1("SELECT 1 FROM claude_mainline LIMIT 1"):
        days = 120
    since = (market.today() - dt.timedelta(days=days)).isoformat()
    try:
        with _client() as c:
            r = c.get("/study_market", params={"select": "date,data", "date": f"gte.{since}", "order": "date.asc"})
    except httpx.HTTPError as e:
        raise FeedError(f"连不上 Supabase：{type(e).__name__}") from e
    if r.status_code >= 300:
        raise FeedError(f"Supabase 返回 HTTP {r.status_code}：{r.text[:120]}")
    got = []
    for x in r.json():
        d, data = str(x.get("date") or "")[:10], x.get("data") or {}
        keep = {k: data[k] for k in ML_KEYS if data.get(k) not in (None, "", [])} | ({"mainlines": []} if data.get("mainlines") == [] else {})
        if not keep.get("theme") and "mainlines" not in keep:
            continue                                   # 那天 Claude 没写主线（只有自动取的涨停数据）
        text = json.dumps(keep, ensure_ascii=False, sort_keys=True)
        old = db.q1("SELECT data FROM claude_mainline WHERE date=?", (d,))
        if old and old["data"] == text:
            continue
        db.ex("INSERT OR REPLACE INTO claude_mainline(date, data, updated_at) VALUES(?,?,datetime('now','localtime'))", (d, text))
        got.append(d)
    return got


def pull_picks(days=3):
    """取回 Claude 定时任务（每个交易日 14:24 左右）写在 tsignal_picks 里的底部放量选股。返回 [{date, symbol, name, rank, data}]。"""
    if not configured():
        raise FeedError("没有配置 Supabase（SUPABASE_URL / SUPABASE_KEY）")
    since = (market.today() - dt.timedelta(days=days)).isoformat()
    try:
        with _client() as c:
            r = c.get("/tsignal_picks", params={"select": "date,symbol,name,rank,data", "date": f"gte.{since}", "order": "date.asc,rank.asc"})
    except httpx.HTTPError as e:
        raise FeedError(f"连不上 Supabase：{type(e).__name__}") from e
    if r.status_code >= 300:
        raise FeedError(f"Supabase 返回 HTTP {r.status_code}：{r.text[:120]}")
    return r.json()


def mainlines(limit=30):
    """最近 limit 天 Claude 认定的主线，新的在前。mainlines 里的板块名对得上东方财富概念的，带上板块代码。"""
    from . import db
    rows = db.q("SELECT date, data FROM claude_mainline ORDER BY date DESC LIMIT ?", (limit,))
    names = {r["name"]: r["code"] for r in db.q("SELECT code, name FROM board")}
    out = []
    for r in rows:
        x = json.loads(r["data"])
        for m in x.get("mainlines") or []:
            if isinstance(m, dict) and m.get("board") in names:
                m["code"] = names[m["board"]]
        out.append({"date": r["date"], **x})
    return out


def pull(days=7):
    """取回最近 days 天的文章，有新的或变了的就存下来。返回 {"review": [日期...], "sector": [日期...]}（这次新存的）。"""
    if not configured():
        raise FeedError("没有配置 Supabase（SUPABASE_URL / SUPABASE_KEY）")
    from . import reviews, sectors
    since = (market.today() - dt.timedelta(days=days)).isoformat()
    try:
        with _client() as c:
            r = c.get("/tsignal_articles", params={"select": "kind,date,content", "date": f"gte.{since}", "order": "date.asc"})
    except httpx.HTTPError as e:
        raise FeedError(f"连不上 Supabase：{type(e).__name__}") from e
    if r.status_code >= 300:
        raise FeedError(f"Supabase 返回 HTTP {r.status_code}：{r.text[:120]}")
    got = {"review": [], "sector": []}
    for x in r.json():
        kind, date, text = x.get("kind"), str(x.get("date") or "")[:10], (x.get("content") or "").replace("\r\n", "\n").strip() + "\n"
        if kind not in got or not reviews.DATE_RE.match(date) or len(text.strip()) < 20:
            continue
        p = reviews._path(date) if kind == "review" else sectors.notes_dir() / f"{date}.md"
        if p.is_file() and p.read_text(encoding="utf-8") == text:
            continue
        try:
            if kind == "review":
                reviews.save(date, text)
            else:
                p.parent.mkdir(parents=True, exist_ok=True)
                tmp = p.with_suffix(".tmp")
                tmp.write_text(text, encoding="utf-8")
                tmp.replace(p)
            got[kind].append(date)
        except (ValueError, OSError) as e:
            log.warning("文章没存上 %s %s：%s", kind, date, e)
    return got
