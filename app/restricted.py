"""TRS 股票限制名单：合规每天发的“限制名单”邮件 → 解析入库 → 管理员页面“TRS股票限制名单”查询。

邮件从 Outlook 复制成纯文本后的结构：
  提示行，例如“浙江海亮股份有限公司(SZ:002203)今日出单。”
  表头：项目类型代码、股份代码、名单公司名称、限制范围（经纪 / 自有资金 / 资产管理 / 研究 四类业务）
  每个项目类型一段：
    A1-1                         ← 项目类型代码
     SH:688261 / NEEQ:834082 / 空  ← 每家公司一行股份代码（还没上市的是空行），顺序和下面的公司名一一对应
    英文名 / 中文名               ← 每家两行
    限制范围：英文一行、中文一行、空一行……依次是 经纪类（招揽、评论、两融账户）→ 自有资金 → 资产管理 → 研究
TRS（收益互换）对冲用的是自有资金账户，所以页面上的“TRS 限制”看自有资金那一栏：
  禁止买卖 / 未经合规事前审批不得买卖 / 只限制参与新股发行。
"""
import datetime
import json
import re

from . import db

CODE_RE = re.compile(r"^\s*(SH|SZ|BJ|NEEQ|HK)\s*[:：]\s*([0-9]{4,6})\s*$", re.I)
DEAL_RE = re.compile(r"^\s*([A-Z]\d{1,2}-\d{1,2})(?:\s|$)")
CJK = re.compile(r"[一-鿿]")
NOTE_RE = re.compile(r"([^\s，,。；;：:（(提示]{2,40}?)\s*[（(]\s*(SH|SZ|BJ|NEEQ|HK)\s*[:：]\s*(\d{4,6})\s*[)）]\s*(今日出单|今日入单|出单|入单|调整)")
EN_RULE = ("prohibit", "accounts for", "without the pre-approval", "participating", "investors who", "1. ", "2. ", "3. ")
CN_RULE_KEYS = ("禁止", "未经", "融资融券及转融通", "严格遵守", "战略配售")
LEVELS = {"ban": "禁止买卖", "approval": "需合规事前审批", "ipo": "仅限制参与新股发行", "none": "自营不限制", "unknown": "原文不完整"}
LEVEL_ORDER = ["ban", "approval", "ipo", "unknown", "none"]


def _is_rule(line):
    s = line.strip()
    if not s:
        return False
    if CJK.search(s):
        return s.startswith(("1、", "2、", "3、")) or any(k in s for k in CN_RULE_KEYS)
    return s.lower().startswith(EN_RULE)


def _classify(cn_rules):
    """把一段的中文限制条款按业务归类，并给出自有资金（TRS）那一栏的限制级别。"""
    cols = {"broker": [], "prop": [], "am": [], "research": []}
    seen_prop = False
    for t in cn_rules:
        if "主动招揽" in t or "融资融券及转融通账户" in t:
            cols["broker"].append(t)
        elif "禁止评论" in t:
            (cols["research"] if (seen_prop or cols["am"]) else cols["broker"]).append(t)
        elif "未经法律合规部" in t or "禁止买入或卖出" in t or "名单公司本次发行" in t:
            cols["prop"].append(t); seen_prop = True
        elif "本次发行" in t or "战略配售" in t:
            cols["am"].append(t)
        else:
            (cols["prop"] if seen_prop and not cols["am"] else cols["broker"]).append(t)
    complete = bool(cols["research"])
    p = " ".join(cols["prop"])
    if "禁止买入或卖出" in p:
        level = "ban"
    elif "未经法律合规部" in p:
        level = "approval"
    elif "发行" in p:
        level = "ipo"
    else:
        level = "none"
    if not complete and level in ("ipo", "none"):   # 截断在自有资金那几行之前/中间：看不全，不下结论
        level = "unknown"
    return cols, level, ("发行" in p), complete


def parse(text):
    """返回 {sections, items, notes, warnings}。items 每项：deal, mk, code, ukey, name, name_en, level, ipo, complete, rules。"""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n").replace("　", " ")
    lines = text.split("\n")
    notes, seen_note = [], set()
    for m in NOTE_RE.finditer(text):
        k = (m.group(2).upper(), m.group(3), m.group(4))
        if k not in seen_note:
            seen_note.add(k)
            notes.append({"name": m.group(1).strip(), "mk": k[0], "code": k[1], "act": "出单" if "出" in k[2] else ("入单" if "入" in k[2] else k[2])})
    secs, cur, state = [], None, None
    for ln in lines:
        m = DEAL_RE.match(ln)
        if m and not CJK.search(ln):
            cur = {"deal": m.group(1), "slots": [], "names": [], "cn": [], "en": []}
            secs.append(cur); state = "codes"
            rest = ln[m.end():].strip()
            if rest:
                cm = CODE_RE.match(rest)
                if cm:
                    cur["slots"].append((cm.group(1).upper(), cm.group(2)))
            continue
        if cur is None:
            continue
        if state == "codes":
            cm = CODE_RE.match(ln)
            if cm:
                cur["slots"].append((cm.group(1).upper(), cm.group(2))); continue
            if not ln.strip():
                if ln != "":                  # 只有空格的一行 = 还没上市、没有代码的那家
                    cur["slots"].append(None)
                continue
            state = "names"
        if state == "names":
            if _is_rule(ln):
                state = "rules"
            elif ln.strip():
                cur["names"].append(ln.strip()); continue
            else:
                continue
        if state == "rules" and ln.strip():
            (cur["cn"] if CJK.search(ln) else cur["en"]).append(ln.strip())
    items, out_secs, warnings = [], [], []
    today = datetime.date.today().isoformat()
    for s in secs:
        comps, pend = [], None
        for nm in s["names"]:
            if CJK.search(nm):
                comps.append((pend, nm)); pend = None
            else:
                if pend is not None:
                    comps.append((pend, None))
                pend = nm
        if pend is not None:
            comps.append((pend, None))
        slots = s["slots"]
        if not slots and not comps:
            continue
        cols, level, ipo, complete = _classify(s["cn"])
        if len(slots) != len(comps):
            warnings.append(f"{s['deal']}：股份代码 {len(slots)} 行，公司名 {len(comps)} 家，对不上，按顺序配对，请核对")
        if not complete:
            warnings.append(f"{s['deal']}：限制范围不完整（邮件在这一段被截断了？），这一段的 TRS 限制标为“原文不完整”")
        n = max(len(slots), len(comps))
        for i in range(n):
            sl = slots[i] if i < len(slots) else None
            en, cn = comps[i] if i < len(comps) else (None, None)
            name = cn or en or (f"{sl[0]}:{sl[1]}" if sl else "")
            if not name:
                continue
            mk, code = (sl if sl else (None, None))
            items.append({"deal": s["deal"], "mk": mk, "code": code, "ukey": f"{mk}:{code}" if code else name,
                          "name": name, "name_en": en if cn else None, "level": level, "ipo": ipo, "complete": complete,
                          "rules": cols})
        out_secs.append({"deal": s["deal"], "n": n, "listed": sum(1 for x in slots if x), "level": level,
                         "level_txt": LEVELS[level], "ipo": ipo, "complete": complete})
    if not secs:
        warnings.append("没认出任何项目类型（A1-1 这样的代码），请确认粘贴的是限制名单邮件正文")
    return {"sections": out_secs, "items": items, "notes": notes, "warnings": warnings, "parsed_at": today}


def _key(it):
    return (it["deal"], it["ukey"])


def current():
    rows = db.q("SELECT * FROM rl_item ORDER BY deal, code IS NULL, mk, code, name")
    for r in rows:
        r["rules"] = json.loads(r["rules"] or "{}")
        r["ipo"] = bool(r["ipo"]); r["complete"] = bool(r["complete"])
        r["level_txt"] = LEVELS.get(r["level"], r["level"])
    return rows


def plan(text, mode="merge"):
    """预览：解析结果 + 和库里现有名单的差异（不写库）。
    merge（合并，默认）：邮件里完整的项目类型以邮件为准（这一类里不在邮件上的移出）；被截断的那一类、邮件里没出现的项目类型保留原样；
                        邮件提示“今日出单”的再移出。每天的完整邮件用这个就行。
    replace（全量替换）：整张名单换成这封邮件，邮件上没有的全部移出。"""
    p = parse(text)
    old = {_key(r): r for r in current()}
    new = {_key(it): it for it in p["items"]}
    complete_deals = {s["deal"] for s in p["sections"] if s["complete"]}
    out_codes = {(n["mk"], n["code"]) for n in p["notes"] if n["act"] == "出单"}
    truncated = any(not s["complete"] for s in p["sections"])
    keep = {} if mode == "replace" else {k: v for k, v in old.items() if k[0] not in complete_deals}
    for k, it in new.items():
        # 被截断那段解析出来的限制范围不全；库里已有完整记录就沿用原来的限制，不拿残缺的覆盖
        keep[k] = old[k] if (not it["complete"] and k in old and old[k]["complete"]) else it
    for k in [k for k, v in keep.items() if v.get("code") and (v.get("mk"), v.get("code")) in out_codes and k not in new]:
        keep.pop(k, None)
    added = [k for k in keep if k not in old]
    removed = [k for k in old if k not in keep]
    changed = [k for k in keep if k in old and (old[k]["level"] != keep[k]["level"] or old[k]["name"] != keep[k]["name"])]
    lab = lambda k, src: {"deal": k[0], "name": src[k]["name"], "code": src[k].get("code"), "mk": src[k].get("mk")}
    return {**p, "mode": mode, "truncated": truncated,
            "diff": {"added": [lab(k, keep) for k in added], "removed": [lab(k, old) for k in removed],
                     "changed": [lab(k, keep) for k in changed], "total_after": len(keep), "total_before": len(old)},
            "_keep": keep}


def apply(text, mode="merge", by=""):
    pl = plan(text, mode)
    if not pl["items"] and mode == "replace":
        raise ValueError("没解析出任何公司，全量替换会清空名单，已取消")
    keep, now = pl["_keep"], datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    old = {_key(r): r for r in current()}
    seen = {_key(x) for x in pl["items"]}
    with db.tx() as c:
        c.execute("DELETE FROM rl_item")
        for k, it in keep.items():
            o = old.get(k)
            c.execute("INSERT INTO rl_item (deal, ukey, mk, code, name, name_en, level, ipo, complete, rules, added, updated) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                      (it["deal"], it["ukey"], it.get("mk"), it.get("code"), it["name"], it.get("name_en"), it["level"], int(bool(it.get("ipo"))),
                       int(bool(it.get("complete"))), json.dumps(it.get("rules") or {}, ensure_ascii=False),
                       (o or {}).get("added") or now, now if (o is None or k in seen) else o["updated"]))
        c.execute("INSERT INTO rl_log (by_user, mode, n, added, removed, notes, warnings) VALUES (?,?,?,?,?,?,?)",
                  (by, mode, len(keep), json.dumps(pl["diff"]["added"], ensure_ascii=False), json.dumps(pl["diff"]["removed"], ensure_ascii=False),
                   json.dumps(pl["notes"], ensure_ascii=False), json.dumps(pl["warnings"], ensure_ascii=False)))
    pl.pop("_keep", None)
    return pl


def view():
    items = current()
    logs = db.q("SELECT * FROM rl_log ORDER BY id DESC LIMIT 15")
    for g in logs:
        for f in ("added", "removed", "notes", "warnings"):
            g[f] = json.loads(g[f] or "[]")
    by = {k: 0 for k in LEVEL_ORDER}
    for r in items:
        by[r["level"]] = by.get(r["level"], 0) + 1
    last = logs[0] if logs else None
    return {"items": items, "levels": LEVELS, "by_level": by, "n": len(items),
            "n_listed": sum(1 for r in items if r["code"] and r["mk"] in ("SH", "SZ", "BJ")),
            "n_neeq": sum(1 for r in items if r["mk"] == "NEEQ"), "n_unlisted": sum(1 for r in items if not r["code"]),
            "updated": last["at"] if last else None, "logs": logs}


def lookup(symbols):
    """给别的页面用：symbol（600519.SH）→ 最严的限制级别。"""
    want = {}
    for s in symbols:
        if "." in s:
            code, mk = s.split(".", 1)
            want[(mk.upper(), code)] = s
    if not want:
        return {}
    out = {}
    for r in db.q("SELECT mk, code, level, name, deal FROM rl_item WHERE code IS NOT NULL"):
        s = want.get((r["mk"], r["code"]))
        if s and (s not in out or LEVEL_ORDER.index(r["level"]) < LEVEL_ORDER.index(out[s]["level"])):
            out[s] = {"level": r["level"], "level_txt": LEVELS.get(r["level"]), "deal": r["deal"]}
    return out
