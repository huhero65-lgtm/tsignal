"""学习站聊天中转：配对、权限、取题、边答边传、停止、断线、电脑端程序（用假的 claude 跑一遍真流程）。"""
import json
import os
import stat
import sys
import types

from test_app import app_env, client  # noqa: F401


def _pair(a, monkeypatch):
    import ssl
    from app import config
    monkeypatch.setattr(ssl, "get_server_certificate", lambda addr: "CERT")
    object.__setattr__(config.S, "public_url", "https://1.2.3.4:8444") if hasattr(config.S, "__dataclass_fields__") else None
    r = a.post("/api/relay/pair")
    assert r.status_code == 200, r.text
    line = next(x for x in r.text.splitlines() if x.startswith("CONF = "))
    return r.text, json.loads(line[7:])


def test_relay_flow(app_env, monkeypatch):  # noqa: F811
    from app import db, relay
    a = client(app_env, "admin", "Admin1234"); C = {"chat": "abcd-1234-ef"}
    assert a.post("/api/relay/ask", json={**C, "text": "你好"}).status_code == 400          # 还没配对
    src, conf = _pair(a, monkeypatch); H = {"Authorization": "Bearer " + conf["token"]}
    compile(src, "bridge", "exec"); assert conf["token"] not in json.dumps(db.q("SELECT * FROM relay_dev"))
    assert a.post("/api/relay/dev/hello", json={}).status_code == 401 and a.post("/api/relay/dev/hello", json={}, headers=H).status_code == 200
    st = a.get("/api/relay/status").json(); assert st["paired"] and not st["online"]
    mid = a.post("/api/relay/ask", json={**C, "text": "什么是冰点", "title": "养家 · 第一章", "page": "情绪周期……"}).json()["id"]
    assert a.post("/api/relay/ask", json={**C, "text": "再问"}).status_code == 409
    job = a.post("/api/relay/dev/next", json={"host": "Mac"}, headers=H).json()["job"]
    assert job["id"] == mid and "情绪周期" in job["prompt"] and job["prompt"].endswith("什么是冰点") and job["session"] is None
    assert relay.status(1)["online"] or a.get("/api/relay/status").json()["online"]
    assert a.post("/api/relay/dev/reply", json={"id": mid, "text": "冰点是"}, headers=H).json()["ok"]
    rows = a.get("/api/relay/messages?chat=abcd-1234-ef").json()["rows"]; assert rows[0]["text"] == "什么是冰点" and rows[1]["status"] == "running" and rows[1]["text"] == "冰点是"
    assert a.post("/api/relay/dev/reply", json={"id": mid, "text": "冰点是最冷的时候", "done": True, "session": "s1"}, headers=H).json()["ok"]
    mid2 = a.post("/api/relay/ask", json={**C, "text": "然后呢"}).json()["id"]; uid = db.q1("SELECT user_id u FROM relay_dev")["u"]
    job = relay.take(uid); assert job["session"] == "s1" and [x["role"] for x in job["history"]] == ["user", "assistant"]
    a.post("/api/relay/cancel", json=C); assert relay.reply(uid, mid2, "x") is False                          # 点停止 → 电脑停
    mid3 = a.post("/api/relay/ask", json={**C, "text": "断线"}).json()["id"]; relay.take(uid)
    db.ex("UPDATE relay_msg SET updated_at=datetime('now','-200 seconds') WHERE id=?", (mid3,))
    assert "断线" in a.get("/api/relay/messages?chat=abcd-1234-ef&after=%d" % (mid3 - 1)).json()["rows"][0]["error"]
    assert len(a.get("/api/relay/chats").json()["rows"]) == 1; a.post("/api/relay/delete", json=C); assert a.get("/api/relay/chats").json()["rows"] == []
    _pair(a, monkeypatch); assert a.post("/api/relay/dev/hello", json={}, headers=H).status_code == 401       # 换新密钥，旧的作废


def test_relay_needs_admin(app_env):  # noqa: F811
    a = client(app_env, "admin", "Admin1234")
    a.post("/api/admin/users", json={"username": "wang", "display_name": "王", "password": "Wang12345", "role": "user"})
    w = client(app_env, "wang", "Wang12345")
    assert w.post("/api/relay/pair").status_code in (401, 403) and w.get("/api/relay/messages?chat=abcd-1234-ef").status_code in (401, 403)


def test_bridge_program(tmp_path, monkeypatch):
    """电脑端：只放开两个网页工具；边答边传；旧会话接不上时带历史重开；停止时杀掉进程。"""
    from pathlib import Path
    src = (Path(__file__).parents[1] / "app/assets_bridge/claude-bridge.py").read_text(encoding="utf-8").replace('"@@CONF@@"', json.dumps({"url": "https://x", "token": "t", "cert": ""}))
    b = types.ModuleType("bridge"); exec(compile(src, "bridge", "exec"), b.__dict__)
    fake = tmp_path / "claude"
    fake.write_text(f"""#!{sys.executable}
import sys, json, time
a = sys.argv; q = sys.stdin.read()
p = lambda **k: print(json.dumps(k), flush=True)
if "--resume" in a and a[a.index("--resume")+1] == "old":
    p(type="result", is_error=True, result="No conversation found", session_id="old"); sys.exit(1)
p(type="stream_event", session_id="new", event=dict(type="content_block_start", content_block=dict(type="text")))
for t in ("答：", q[-2:]):
    p(type="stream_event", session_id="new", event=dict(type="content_block_delta", delta=dict(type="text_delta", text=t))); time.sleep(.8)
if "慢" in q: time.sleep(60)
p(type="result", is_error=False, result="", session_id="new")
""")
    os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC); b.HOME = str(tmp_path / "h"); sent = []
    monkeypatch.setitem(b.__dict__, "call", lambda path, body=None, timeout=0: sent.append(body["text"]) or {"ok": "停" not in body["text"]})
    cmd = b.command("claude", None); assert cmd[cmd.index("--tools") + 1] == "WebSearch,WebFetch" == cmd[cmd.index("--allowedTools") + 1] and "--strict-mcp-config" in cmd
    assert not any(x in " ".join(cmd) for x in ("Bash", "Edit", "Write", "bypass", "dangerously"))
    assert b.answer(str(fake), {"id": 1, "prompt": "问冰点"}) == ("答：冰点", "new", "") and sent and sent[0].startswith("答：")
    assert b.answer(str(fake), {"id": 2, "prompt": "接着", "session": "old", "history": [{"role": "user", "text": "前面"}]})[0] == "答：接着"
    assert b.answer(str(fake), {"id": 3, "prompt": "慢慢停停"}) == (None, None, None)
