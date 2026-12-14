"""TRS 股票限制名单：合规每天发的“限制名单”邮件 → 解析入库 → 管理员页面“TRS股票限制名单”查询。

邮件是一张大表：项目类型代码 | 股份代码 | 名单公司名称 | 限制范围（经纪 / 自有资金 / 资产管理 / 研究 四栏）。
两种导入方式：
  1. 上传邮件的 HTML（Gmail“显示原始邮件/下载”或浏览器“另存为网页”）：按表格的列解析，四栏对得最准。（parse_html）
  2. 从邮件里复制粘贴的纯文本：表格结构没了，按条款关键词和“栏目只往后走”的顺序把每条规则归到四栏里。（parse_text）
TRS（收益互换）对冲用的是自有资金账户，所以页面上的“TRS 限制”看自有资金那一栏：
  禁止买卖 / 未经合规事前审批不得买卖 / 只限制参与发行、减持 / 不限制。
"""
import datetime
import json
import re
from html import unescape
from html.parser import HTMLParser

from . import db

CODE_RE = re.compile(r"^\s*(SH|SZ|BJ|NEEQ|HK)\s*[:：]\s*([0-9]{4,6})\s*$", re.I)
DEAL_RE = re.compile(r"^\s*([A-Z]\d{1,2}(?:-\d{1,2})?)\s*$")
CJK = re.compile(r"[\u4e00-\u9fff]")
NOTE_RE = re.compile(r"([^\s，,。；;：:（(提示]{2,40}?)\s*[（(]\s*(SH|SZ|BJ|NEEQ|HK)\s*[:：]\s*(\d{4,6})\s*[)）]\s*(今日出单|今日入单|出单|入单|调整)")
ASOF_RE = re.compile(r"[（(]\s*(20\d\d-\d\d-\d\d)\s*[)）]")
FOOTER_KEYS = ("限制名单中的标的均是以公司维度列入", "Legal and Compliance")
EN_RULE = ("prohibit", "accounts for", "without the pre-approval", "participating", "investors who", "1. ", "2. ", "3. ",
           "no restriction", "note:", "the research reports", "since the launch")
CN_RULE_KEYS = ("禁止", "未经", "融资融券及转融通", "严格遵守", "战略配售", "无限制", "注：", "可以按照以往合理规律", "自项目发行启动")
COLS = ("broker", "prop", "am", "research")
LEVELS = {"ban": "禁止买卖", "approval": "需合规事前审批", "ipo": "仅限制参与发行/减持", "none": "自营不限制", "unknown": "原文不完整"}
LEVEL_ORDER = ["ban", "approval", "ipo", "unknown", "none"]


def _sentence_level(t):
    if "无限制" in t:
        return "none"
    trade = any(k in t for k in ("买入或卖出", "买卖", "交易名单公司的证券"))
    if "未经" in t and "批准" in t and trade:
        return "approval"
    if trade and "禁止" in t and not t.startswith("注"):
        return "ban"
    if any(k in t for k in ("发行", "申购", "减持", "配售")):
        return "ipo"
    return None


def _level(prop, complete):
    """自有资金一栏 → TRS 限制级别（取最严的一条）。"""
    lv = [x for x in (_sentence_level(t) for t in prop) if x]
    level = min(lv, key=LEVEL_ORDER.index) if lv else ("none" if complete else "unknown")
    if not complete and level in ("ipo", "none"):      # 截断在自有资金那几行之前/中间：看不全，不下结论
        level = "unknown"
    ipo = any(k in " ".join(t for t in prop if not t.startswith("注")) for k in ("发行", "申购", "减持", "配售"))
    return level, ipo


def _cands(t):
    """纯文本模式：一条中文条款可能属于哪几栏（0 经纪 1 自营 2 资管 3 研究）。"""
    if "公募证券投资基金" in t or "战略配售" in t or "获豁免基金经理" in t:
        return [2]
    if "获豁免自营买卖商" in t:
        return [1]
    if "招揽" in t or "融资融券" in t or "未公开价格敏感信息的材料" in t:
        return [0]
    if "研究报告" in t and "可以按照" in t:
        return [3]
    if "评论" in t:
        return [0, 3]
    if "本次发行" in t and "名单公司" not in t:
        return [1, 2] if "未经" in t else [2]
    if any(k in t for k in ("买入或卖出", "买卖", "交易名单公司", "名单公司本次发行", "名单公司股东减持", "不得参与本次发行")) or t.startswith("注"):
        return [1, 2]
    return None


def _split_cols(cn_rules):
    cols, p = [[], [], [], []], 0
    for t in cn_rules:
        if t.strip() in ("无限制",):
            c = p if not cols[p] else p + 1
        else:
            cand = _cands(t) or [p]
            ok = [c for c in cand if c > p or (c == p and t not in cols[c])]
            c = ok[0] if ok else p
        c = min(c, 3)
        cols[c].append(t); p = c
    return dict(zip(COLS, cols))


def _notes(text):
    notes, seen = [], set()
    for m in NOTE_RE.finditer(text):
        k = (m.group(2).upper(), m.group(3), m.group(4))
        if (k[0], k[1]) not in seen:
            seen.add((k[0], k[1]))
            notes.append({"name": m.group(1).strip(), "mk": k[0], "code": k[1], "act": "出单" if "出" in k[2] else ("入单" if "入" in k[2] else k[2])})
    return notes


def _pair_names(lines):
    comps, pend = [], None
    for nm in lines:
        if CJK.search(nm):
            comps.append((pend, nm)); pend = None
        else:
            if pend is not None:
                comps.append((pend, None))
            pend = nm
    if pend is not None:
        comps.append((pend, None))
    return comps


def _build(secs, notes, text):
    """secs：[{deal, slots:[(mk,code)|None], comps:[(en,cn)], rules:{broker..}, complete}] → 统一结果。"""
    items, out, warnings = [], [], []
    for s in secs:
        slots, comps = s["slots"], s["comps"]
        if not slots and not comps:
            continue
        level, ipo = _level(s["rules"]["prop"], s["complete"])
        if len(slots) != len(comps):
            warnings.append(f"{s['deal']}：股份代码 {len(slots)} 个，公司名 {len(comps)} 家，对不上，按顺序配对，请核对")
        if not s["complete"]:
            warnings.append(f"{s['deal']}：限制范围不完整（邮件在这一段被截断了？），这一段的 TRS 限制标为“原文不完整”")
        n, seen = max(len(slots), len(comps)), set()
        for i in range(n):
            sl = slots[i] if i < len(slots) else None
            en, cn = comps[i] if i < len(comps) else (None, None)
            name = cn or en or (f"{sl[0]}:{sl[1]}" if sl else "")
            if not name:
                continue
            mk, code = (sl if sl else (None, None))
            ukey = f"{mk}:{code}" if code else name
            if ukey in seen:
                continue
            seen.add(ukey)
            items.append({"deal": s["deal"], "mk": mk, "code": code, "ukey": ukey, "name": name,
                          "name_en": en if cn else None, "level": level, "ipo": ipo, "complete": s["complete"], "rules": s["rules"]})
        out.append({"deal": s["deal"], "n": n, "listed": sum(1 for x in slots if x), "level": level,
                    "level_txt": LEVELS[level], "ipo": ipo, "complete": s["complete"]})
    if not out:
        warnings.append("没认出任何项目类型（A1-1 这样的代码），请确认是限制名单邮件")
    m = ASOF_RE.search(text)
    full = bool(out) and all(x["complete"] for x in out) and any(k in text for k in FOOTER_KEYS)
    return {"sections": out, "items": items, "notes": notes, "warnings": warnings, "as_of": m.group(1) if m else None,
            "full": full, "parsed_at": datetime.date.today().isoformat()}


# ---------------- 纯文本（复制粘贴） ----------------
def _is_rule(line):
    s = line.strip()
    if not s:
        return False
    if CJK.search(s):
        return s.startswith(("1、", "2、", "3、")) or any(k in s for k in CN_RULE_KEYS)
    return s.lower().startswith(EN_RULE)


def parse_text(text):
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n").replace("\u3000", " ")
    secs, cur, state = [], None, None
    for ln in text.split("\n"):
        m = DEAL_RE.match(ln)
        if m:
            cur = {"deal": m.group(1), "slots": [], "names": [], "cn": []}
            secs.append(cur); state = "codes"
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
        if state == "rules" and ln.strip() and CJK.search(ln):
            cur["cn"].append(ln.strip())
    out = []
    for s in secs:
        rules = _split_cols(s["cn"])
        out.append({"deal": s["deal"], "slots": s["slots"], "comps": _pair_names(s["names"]), "rules": rules,
                    "complete": bool(rules["research"])})
    return _build(out, _notes(text), text)


# ---------------- HTML（按表格列解析） ----------------
class _Node:
    __slots__ = ("tag", "kids", "parent")

    def __init__(self, tag, parent):
        self.tag, self.kids, self.parent = tag, [], parent


class _Tree(HTMLParser):
    VOID = {"br", "hr", "img", "meta", "link", "input", "wbr", "col", "area", "base", "source"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _Node("root", None); self.cur = self.root

    def handle_starttag(self, tag, attrs):
        if tag in self.VOID:
            self.cur.kids.append("\n" if tag == "br" else ""); return
        node = _Node(tag, self.cur); self.cur.kids.append(node); self.cur = node

    def handle_endtag(self, tag):
        n = self.cur
        while n is not self.root and n.tag != tag:
            n = n.parent
        if n is not self.root:
            self.cur = n.parent

    def handle_data(self, data):
        self.cur.kids.append(re.sub(r"\s+", " ", data))


def _text(n):
    return "".join(k if isinstance(k, str) else _text(k) for k in n.kids)


def _find(n, tag):
    """n 下所有 tag 节点（含嵌套）。"""
    for k in n.kids:
        if isinstance(k, _Node):
            if k.tag == tag:
                yield k
            yield from _find(k, tag)


def _cells(tr):
    out = []
    for k in tr.kids:
        if isinstance(k, _Node):
            if k.tag in ("td", "th"):
                out.append(k)
            elif k.tag not in ("table",):
                out += _cells(k)
    return out


def _lines(n):
    return [x.strip() for x in unescape(_text(n)).replace("\xa0", " ").split("\n") if x.strip()]


def parse_html(html):
    t = _Tree(); t.feed(html or ""); t.close()
    secs = []
    for tr in _find(t.root, "tr"):
        cells = _cells(tr)
        if len(cells) < 3:
            continue
        deal = _text(cells[0]).replace("\xa0", " ").strip()
        if not DEAL_RE.match(deal):
            continue
        sub_codes = [c for c in _find(cells[1], "td")]
        slots = []
        for c in sub_codes:
            m = CODE_RE.match(_text(c).replace("\xa0", " ").strip())
            slots.append((m.group(1).upper(), m.group(2)) if m else None)
        comps = []
        for c in _find(cells[2], "td"):
            ls = _lines(c)
            cn = next((x for x in ls if CJK.search(x)), None)
            en = next((x for x in ls if not CJK.search(x)), None)
            if cn or en:
                comps.append((en, cn))
        scopes = cells[3:7]
        rules = {k: [x for x in _lines(scopes[i]) if CJK.search(x)] if i < len(scopes) else [] for i, k in enumerate(COLS)}
        secs.append({"deal": deal, "slots": slots, "comps": comps, "rules": rules, "complete": len(scopes) == 4})
    text = re.sub(r"<[^>]+>", "", unescape(html or "")).replace("\xa0", " ")
    return _build(secs, _notes(text), text)


def parse(text):
    """自动判断：HTML 走表格解析，否则按纯文本。返回 {sections, items, notes, warnings, as_of, full}。"""
    s = text or ""
    if re.search(r"<t[dr][\s>]", s, re.I):
        return parse_html(s)
    return parse_text(s)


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
    # 完整的整封邮件（每段都全、有结尾说明）本身就是全量名单：合并也以邮件为准，邮件里没有的项目类型一并移出
    keep = {} if (mode == "replace" or p["full"]) else {k: v for k, v in old.items() if k[0] not in complete_deals}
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
        c.execute("INSERT INTO rl_log (by_user, mode, n, added, removed, notes, warnings, as_of) VALUES (?,?,?,?,?,?,?,?)",
                  (by, mode, len(keep), json.dumps(pl["diff"]["added"], ensure_ascii=False), json.dumps(pl["diff"]["removed"], ensure_ascii=False),
                   json.dumps(pl["notes"], ensure_ascii=False), json.dumps(pl["warnings"], ensure_ascii=False), pl.get("as_of")))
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
            "updated": last["at"] if last else None, "as_of": last.get("as_of") if last else None, "logs": logs}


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


TOKEN_SPLIT = re.compile(r"[\s,，、;；|/]+")
CODE_TOKEN = re.compile(r"^(?:(SH|SZ|BJ)\.?)?(\d{6})(?:\.(SH|SZ|BJ))?$", re.I)


def check(q, limit=300):
    """“我要买的股票在不在限制名单里”：输入代码或名称（可多个，空格 / 逗号 / 换行分隔），逐个给结论。
    名单按公司维度列入，所以按 6 位代码匹配（不管交易所前缀），名称按包含匹配。"""
    from . import instruments
    items = current()
    by_code = {}
    for r in items:
        if r["code"]:
            by_code.setdefault(r["code"], []).append(r)
    out, seen = [], set()
    for tok in [t for t in TOKEN_SPLIT.split(q or "") if t][:limit]:
        m = CODE_TOKEN.match(tok)
        if m:
            code = m.group(2)
            if code in seen:
                continue
            seen.add(code)
            hits = by_code.get(code, [])
            name = hits[0]["name"] if hits else ""
            if not name:
                try:
                    r = next((x for x in instruments.search(code, 3) if x["code"] == code), None)
                    name = r["name"] if r else ""
                except Exception:
                    name = ""
            out.append(_verdict(tok, code, name, hits))
        else:
            if len(tok) < 2 or tok in seen:
                continue
            seen.add(tok)
            tl = tok.lower()
            hits = [r for r in items if tl in r["name"].lower() or tl in (r["name_en"] or "").lower()]
            if not hits:                         # 名单里没有这个名字：看看证券列表里它是哪只、代码在不在名单
                try:
                    cand = instruments.search(tok, 1)
                except Exception:
                    cand = []
                if cand:
                    c = cand[0]
                    out.append(_verdict(tok, c["code"], c["name"], by_code.get(c["code"], [])))
                    continue
                out.append(_verdict(tok, None, "", []))
                continue
            groups = {}
            for r in hits:
                groups.setdefault(r["code"] or r["name"], []).append(r)
            for k, hs in groups.items():
                out.append(_verdict(tok, hs[0]["code"], hs[0]["name"], hs))
    return {"results": out, "n": len(out), "n_hit": sum(1 for x in out if x["hit"]),
            "levels": LEVELS, "as_of": (view_meta() or {}).get("as_of")}


def _verdict(tok, code, name, hits):
    worst = min(hits, key=lambda r: LEVEL_ORDER.index(r["level"])) if hits else None
    return {"input": tok, "code": code, "name": name, "hit": bool(hits),
            "level": worst["level"] if worst else None, "level_txt": worst["level_txt"] if worst else None,
            "mk": worst["mk"] if worst else None,
            "hits": [{"deal": h["deal"], "ukey": h["ukey"], "mk": h["mk"], "level": h["level"], "level_txt": h["level_txt"],
                      "ipo": h["ipo"]} for h in hits]}


def view_meta():
    return db.q1("SELECT at, as_of FROM rl_log ORDER BY id DESC LIMIT 1")
