"""账号与会话：bcrypt 密码哈希，随机会话令牌（库里只存哈希），HttpOnly Cookie。"""
import datetime as dt
import hashlib
import secrets

import bcrypt

from . import db

COOKIE = "tsid"
LOCK_FAILS, LOCK_MINUTES = 5, 15


def hash_pw(pw):
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt(rounds=12)).decode()


def check_pw(pw, h):
    try:
        return bcrypt.checkpw(pw.encode(), h.encode())
    except ValueError:
        return False


def validate_new_password(pw):
    if len(pw) < 8:
        raise ValueError("密码至少 8 位")
    if pw.isdigit() or pw.isalpha():
        raise ValueError("密码需同时包含字母和数字")


def _th(token):
    return hashlib.sha256(token.encode()).hexdigest()


def locked(username):
    r = db.q1("SELECT COUNT(*) n FROM login_failures WHERE username=? AND ts>=datetime('now','localtime',?)",
              (username, f"-{LOCK_MINUTES} minutes"))
    return r["n"] >= LOCK_FAILS, LOCK_FAILS - r["n"]


def login(username, pw, remember=True):
    """返回 (token, user, 错误信息)。"""
    username = (username or "").strip()
    is_locked, left = locked(username)
    if is_locked:
        return None, None, f"连续输错 {LOCK_FAILS} 次，请 {LOCK_MINUTES} 分钟后再试"
    u = db.q1("SELECT * FROM users WHERE username=?", (username,))
    if not u or not u["enabled"] or not check_pw(pw or "", u["pw_hash"]):
        db.ex("INSERT INTO login_failures(username) VALUES(?)", (username,))
        _, left = locked(username)
        if left <= 0:
            return None, None, f"连续输错 {LOCK_FAILS} 次，请 {LOCK_MINUTES} 分钟后再试"
        return None, None, f"用户名或密码不对，还可以再试 {left} 次"
    db.ex("DELETE FROM login_failures WHERE username=?", (username,))
    token = secrets.token_urlsafe(32)
    days = 30 if remember else 7
    exp = (dt.datetime.now() + dt.timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    db.ex("INSERT INTO sessions(token_hash,user_id,expires_at) VALUES(?,?,?)", (_th(token), u["id"], exp))
    db.ex("UPDATE users SET last_login=datetime('now','localtime') WHERE id=?", (u["id"],))
    db.ex("DELETE FROM sessions WHERE expires_at < datetime('now','localtime')")
    return token, u, None


def user_from_token(token):
    if not token:
        return None
    r = db.q1("SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id "
              "WHERE s.token_hash=? AND s.expires_at>=datetime('now','localtime') AND u.enabled=1", (_th(token),))
    return r


def logout(token):
    if token:
        db.ex("DELETE FROM sessions WHERE token_hash=?", (_th(token),))


def logout_user(user_id):
    db.ex("DELETE FROM sessions WHERE user_id=?", (user_id,))


def create_user(username, display_name, role="user", password=None, wecom_at="", must_change=True):
    username = username.strip()
    if not username or len(username) > 32 or not username.replace("_", "").replace(".", "").isalnum():
        raise ValueError("用户名只能用字母、数字、下划线和点，最长 32 位")
    if role not in ("admin", "user"):
        raise ValueError("角色只能是管理员或普通用户")
    if db.q1("SELECT 1 FROM users WHERE username=?", (username,)):
        raise ValueError("用户名已存在")
    pw = password or generate_password()
    validate_new_password(pw)
    db.ex("INSERT INTO users(username,pw_hash,display_name,role,wecom_at,must_change_pw) VALUES(?,?,?,?,?,?)",
          (username, hash_pw(pw), display_name.strip() or username, role, wecom_at.strip(), int(must_change)))
    return pw


def generate_password():
    alphabet = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789"
    while True:
        p = "".join(secrets.choice(alphabet) for _ in range(10))
        if any(c.isdigit() for c in p) and any(c.isalpha() for c in p):
            return p[:4] + "-" + p[4:]


def public(u):
    return {k: u[k] for k in ("id", "username", "display_name", "role", "wecom_at", "mention_on", "crm_user_id",
                              "enabled", "must_change_pw", "last_login")}
