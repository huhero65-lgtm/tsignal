"""Supabase 中转（2026-12-04 起）：Claude 定时任务运行时没有 GitHub 权限、也连不上这台服务器，
只能用连接的 Supabase。所以：

- 收盘后服务器把跟踪板块的数据（watch.json 同样内容）写进 Supabase 表 tsignal_watch，板块点评任务从那里读；
- 盘后复盘、板块点评任务把文章写进 Supabase 表 tsignal_articles（kind = review / sector，每天一条）；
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
