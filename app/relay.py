"""学习站聊天窗口 ↔ 用户自己电脑上的 Claude Code（2026-12-24 用户要求：手机打开学习站就能和电脑的 Claude 说话）。

手机网页 —(管理员登录)→ 本服务 ←(配对密钥，电脑主动来取)— 电脑上的 claude-bridge.py → 本机 `claude -p`。
- 电脑只往外连，不开端口；密钥只存哈希，每个用户一台电脑，重新下载就换新密钥、旧的作废。只有配对的那个用户能用自己的电脑。
- 电脑端只放开网页搜索 / 打开网页两个工具，不能读写电脑文件、不能执行命令（在 bridge 里限制，服务器改不了）。
"""
import hashlib
import json
import secrets
import ssl
from pathlib import Path

from . import config, db

ONLINE, STALE, WAIT = 45, 90, 600          # 秒：多久没来取算离线；回答中多久没动静算断线；排队多久作废
MAX_Q, MAX_CTX, MAX_A, PER_HOUR = 4000, 8000, 200_000, 60


class RelayError(Exception):
    def __init__(self, msg, code=400):
        super().__init__(msg)
        self.code = code


def _h(t):
    return hashlib.sha256(t.encode()).hexdigest()


def _ago(s):
    return f"datetime('now','-{int(s)} seconds')"


def pair(uid):
    """换新密钥并生成电脑端程序（密钥、服务器地址、证书都写在里面）。"""
    base = config.S.public_url
    if not base.startswith("https://"):
        raise RelayError("服务器没有配置 https 访问地址")
    tok = secrets.token_urlsafe(32)
    host = base[8:].split("/")[0]; h, _, p = host.partition(":")
    pem = ssl.get_server_certificate(("127.0.0.1", int(p or 443)))
    db.ex("INSERT INTO relay_dev(user_id, token_hash, created_at) VALUES(?,?,datetime('now')) "
          "ON CONFLICT(user_id) DO UPDATE SET token_hash=excluded.token_hash, created_at=excluded.created_at, last_seen=NULL, host=NULL", (uid, _h(tok)))
    src = (Path(__file__).parent / "assets_bridge" / "claude-bridge.py").read_text(encoding="utf-8")
    return src.replace('"@@CONF@@"', json.dumps({"url": base, "token": tok, "cert": pem}))


def unpair(uid):
    db.ex("DELETE FROM relay_dev WHERE user_id=?", (uid,))


def device(token):
    r = db.q1("SELECT * FROM relay_dev WHERE token_hash=?", (_h(token or ""),))
    if not r:
        raise RelayError("密钥无效或已换新，请在学习站重新下载", 401)
    return r["user_id"]


def status(uid):
    r = db.q1(f"SELECT host, last_seen, last_seen >= {_ago(ONLINE)} ok FROM relay_dev WHERE user_id=?", (uid,))
    return {"paired": bool(r), "online": bool(r and r["ok"]), "host": (r or {}).get("host") if r else None, "last_seen": r["last_seen"] if r else None}


def ask(uid, chat, text, title="", page=""):
    text = (text or "").strip()
    if not text or len(text) > MAX_Q:
        raise RelayError(f"问题要在 1–{MAX_Q} 字之间")
    if not (8 <= len(chat) <= 64 and chat.replace("-", "").isalnum()):
        raise RelayError("会话编号不对")
    if not status(uid)["paired"]:
        raise RelayError("还没有连接电脑")
    _expire(uid)
    if db.q1("SELECT 1 x FROM relay_msg WHERE user_id=? AND chat=? AND status IN ('queued','running')", (uid, chat)):
        raise RelayError("上一条还在回答", 409)
    if db.q1("SELECT COUNT(*) n FROM relay_msg WHERE user_id=? AND role='user' AND created_at >= datetime('now','-1 hour')", (uid,))["n"] >= PER_HOUR:
        raise RelayError(f"一小时最多 {PER_HOUR} 条", 429)
    title, page = (title or "").strip()[:200], (page or "").strip()[:MAX_CTX]
    prompt = text if not page else f"【我正在看的学习页：{title}】\n<页面内容>\n{page}\n</页面内容>\n\n我的问题：{text}"
    with db.tx() as c:
        c.execute("INSERT INTO relay_msg(user_id, chat, role, text, status, title, created_at, updated_at) VALUES(?,?,'user',?,'done',?,datetime('now'),datetime('now'))", (uid, chat, text, title))
        cur = c.execute("INSERT INTO relay_msg(user_id, chat, role, text, status, prompt, created_at, updated_at) VALUES(?,?,'assistant','','queued',?,datetime('now'),datetime('now'))", (uid, chat, prompt))
        return cur.lastrowid


def _expire(uid):
    db.ex(f"UPDATE relay_msg SET status='error', error='电脑中途断线了，请重发' WHERE user_id=? AND status='running' AND updated_at < {_ago(STALE)}", (uid,))
    db.ex(f"UPDATE relay_msg SET status='error', error='电脑一直不在线，没有发出去' WHERE user_id=? AND status='queued' AND created_at < {_ago(WAIT)}", (uid,))


def messages(uid, chat, after=0):
    """after 之后的消息；还没说完的那条每次都给（文字一直在变长）。"""
    _expire(uid)
    return db.q("SELECT id, role, text, status, error, title, created_at FROM relay_msg WHERE user_id=? AND chat=? AND id>? ORDER BY id LIMIT 400", (uid, chat, after))


def chats(uid):
    return db.q("SELECT chat, MIN(created_at) at, MAX(id) last, (SELECT text FROM relay_msg b WHERE b.user_id=a.user_id AND b.chat=a.chat AND role='user' ORDER BY id LIMIT 1) first "
                "FROM relay_msg a WHERE user_id=? GROUP BY chat ORDER BY last DESC LIMIT 30", (uid,))


def delete(uid, chat):
    db.ex("DELETE FROM relay_msg WHERE user_id=? AND chat=?", (uid, chat))


def cancel(uid, chat):
    db.ex("UPDATE relay_msg SET status='cancelled' WHERE user_id=? AND chat=? AND status IN ('queued','running')", (uid, chat))


def take(uid, host=""):
    """电脑来取一条。没有返回 None。"""
    db.ex("UPDATE relay_dev SET last_seen=datetime('now'), host=? WHERE user_id=?", (str(host)[:60], uid))
    _expire(uid)
    with db.tx() as c:
        r = c.execute("SELECT id, chat, prompt FROM relay_msg WHERE user_id=? AND status='queued' ORDER BY id LIMIT 1", (uid,)).fetchone()
        if not r or not c.execute("UPDATE relay_msg SET status='running', updated_at=datetime('now') WHERE id=? AND status='queued'", (r["id"],)).rowcount:
            return None
    s = db.q1("SELECT session FROM relay_msg WHERE user_id=? AND chat=? AND session IS NOT NULL ORDER BY id DESC LIMIT 1", (uid, r["chat"]))
    hist = db.q("SELECT role, text FROM relay_msg WHERE user_id=? AND chat=? AND id<? AND status='done' ORDER BY id DESC LIMIT 11", (uid, r["chat"], r["id"]))[1:]
    return {"id": r["id"], "prompt": r["prompt"], "session": s["session"] if s else None, "history": [{"role": x["role"], "text": x["text"][:3000]} for x in hist[::-1]]}


def reply(uid, mid, text, done=False, error="", session=None):
    """电脑传回目前为止的全文。返回 False = 用户点了停止 / 已作废，电脑应当停下。"""
    db.ex("UPDATE relay_dev SET last_seen=datetime('now') WHERE user_id=?", (uid,))
    st = "error" if error else "done" if done else "running"
    with db.tx() as c:
        n = c.execute("UPDATE relay_msg SET text=?, status=?, error=?, session=COALESCE(?, session), prompt=CASE WHEN ?='running' THEN prompt ELSE NULL END, updated_at=datetime('now') "
                      "WHERE id=? AND user_id=? AND status='running'", ((text or "")[:MAX_A], st, (error or "")[:300] or None, session, st, mid, uid)).rowcount
    return bool(n)
