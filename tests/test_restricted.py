"""TRS 股票限制名单：解析合规邮件、合并 / 全量替换、只给管理员看。
邮件是编的（公司名、代码都是假的），只照着真实邮件的排版：代码一行一个、没上市的是只有空格的一行、公司英文中文各一行、限制范围英文中文各一行。"""
from fastapi.testclient import TestClient

from tests.test_app import app_env, client  # noqa: F401  （复用登录夹具）

SOL_EN = "Prohibit any solicitation to clients in buying/selling shares of the Restricted Company"
SOL_CN = "禁止以任何形式主动招揽客户买卖名单公司的股票、股票衍生品"
CMT_EN = "Prohibit comments on the Restricted Company, including but not limited to research report"
CMT_CN = "禁止评论名单公司，包括但不限于研究报告、信息产品、邮件、即时通讯信息"
MRG_EN = "Accounts for securities margin financing transactions are prohibited from participating"
MRG_CN = "融资融券及转融通账户禁止参与名单公司本次发行的询价、网下配售、网上申购"
BAN_EN = "Prohibit buying/selling shares, derivatives of the Restricted Company"
BAN_CN = "禁止买入或卖出名单公司股票、股票衍生品、可以转换为股票的其他证券及非投资级债券"
IPO_EN = "Prohibit participating in the bidding enquiry of the offering of the Restricted Company"
IPO_CN = "禁止参与名单公司本次发行的询价、网下配售、网上申购;严格遵守项目发行公告等发行文件的具体要求"
APV_EN = "Without the pre-approval from Compliance, buying/selling shares is prohibited"
APV_CN = "未经法律合规部事先批准，不得买入或卖出名单公司股票、股票衍生品"
AM_EN = "1. Participating in the bidding enquiry and offline allotment of the offering is prohibited"
AM_CN = "1、禁止参与本次发行的询价和网下配售；2、参与战略配售的投资者不得参与本次公开发行证券网上发行与网下发行"


def rules(*pairs):
    out = []
    for en, cn in pairs:
        out += [en, cn, ""]
    return out


def email(extra_a21=True, truncate=False, note="测试出单股份有限公司(SZ:009901)今日出单。"):
    L = [f"提示：{note}" if note else "提示：无",
         "项目类型代码", "Deal Type Code\t股份代码", "Stock Code\t名单公司名称", "Name of Company in the Restricted List",
         "(Restricted Company)\t限制范围[2]", "Scope of restriction", "经纪、投资顾问业务", "Research Business",
         "A1-1\t", " ", " NEEQ:870001", " ",
         "Alpha Medical Co., Ltd.", "甲乙医疗股份有限公司",
         "Beta Bank Co., Ltd.", "丙丁银行股份有限公司",
         "Gamma Tech Co., Ltd.", "戊己科技股份有限公司"]
    L += rules((SOL_EN, SOL_CN), (CMT_EN, CMT_CN), (MRG_EN, MRG_CN), (BAN_EN, BAN_CN), (IPO_EN, IPO_CN), (AM_EN, AM_CN), (CMT_EN, CMT_CN))
    codes = [" SH:688901", " SZ:009902"] + ([" BJ:830903"] if extra_a21 else [])
    names = ["Delta Semi Co., Ltd.", "庚辛半导体股份有限公司", "Epsilon Power Co., Ltd.", "壬癸电力股份有限公司"]
    if extra_a21:
        names += ["Zeta Tools Co., Ltd.", "子丑工具股份有限公司"]
    L += ["A2-1\t"] + codes + names
    L += rules((SOL_EN, SOL_CN), (CMT_EN, CMT_CN), (MRG_EN, MRG_CN), (IPO_EN, IPO_CN), (APV_EN, APV_CN), (AM_EN, AM_CN), (CMT_EN, CMT_CN))
    L += ["A3-2\t", " SZ:300901", " SH:600902", "Eta Env Co., Ltd", "寅卯环保股份有限公司", "Theta Robot Co., Ltd", "辰巳机器人股份有限公司"]
    if truncate:
        L += rules((SOL_EN, SOL_CN), (CMT_EN, CMT_CN)) + ["Accounts for securities"]
    else:
        L += rules((SOL_EN, SOL_CN), (CMT_EN, CMT_CN), (MRG_EN, MRG_CN), (APV_EN, APV_CN), (IPO_EN, IPO_CN), (AM_EN, AM_CN), (CMT_EN, CMT_CN))
    return "\n".join(L)


def test_parse_levels_codes_and_notes(env):
    from app import restricted as R
    p = R.parse(email())
    secs = {s["deal"]: s for s in p["sections"]}
    assert set(secs) == {"A1-1", "A2-1", "A3-2"}
    assert secs["A1-1"]["n"] == 3 and secs["A1-1"]["listed"] == 1 and secs["A1-1"]["level"] == "ban"
    assert secs["A2-1"]["n"] == 3 and secs["A2-1"]["level"] == "approval" and secs["A2-1"]["ipo"]
    assert secs["A3-2"]["level"] == "approval" and secs["A3-2"]["complete"]
    it = {x["name"]: x for x in p["items"]}
    # 代码和公司按顺序配对：A1-1 第二家（新三板）有代码，第一、三家没上市
    assert it["丙丁银行股份有限公司"]["mk"] == "NEEQ" and it["丙丁银行股份有限公司"]["code"] == "870001"
    assert it["甲乙医疗股份有限公司"]["code"] is None and it["甲乙医疗股份有限公司"]["ukey"] == "甲乙医疗股份有限公司"
    assert it["子丑工具股份有限公司"]["mk"] == "BJ" and it["庚辛半导体股份有限公司"]["name_en"] == "Delta Semi Co., Ltd."
    r = it["庚辛半导体股份有限公司"]["rules"]
    assert any("未经法律合规部" in t for t in r["prop"]) and any("本次发行" in t for t in r["prop"])
    assert len(r["broker"]) == 3 and any("战略配售" in t for t in r["am"]) and len(r["research"]) == 1
    assert p["notes"] == [{"name": "测试出单股份有限公司", "mk": "SZ", "code": "009901", "act": "出单"}]
    assert not p["warnings"]


def test_truncated_section_is_flagged(env):
    from app import restricted as R
    p = R.parse(email(truncate=True))
    s = {x["deal"]: x for x in p["sections"]}["A3-2"]
    assert not s["complete"] and s["level"] == "unknown"
    assert any("A3-2" in w and "不完整" in w for w in p["warnings"])
    assert R.parse("随便一段文字")["warnings"]


def test_merge_replace_and_removal(env):
    from app import restricted as R
    R.apply(email(note=""), "merge", by="admin")
    v = R.view()
    assert v["n"] == 8 and v["by_level"]["ban"] == 3 and v["by_level"]["approval"] == 5
    assert v["n_listed"] == 5 and v["n_neeq"] == 1 and v["n_unlisted"] == 2
    # 第二天：A2-1 少了一家（BJ:830903 出单），A3-2 被截断 → 截断那段沿用原来的完整限制，不被“原文不完整”覆盖
    pl = R.plan(email(extra_a21=False, truncate=True, note="子丑工具股份有限公司(BJ:830903)今日出单。"), "merge")
    assert [x["code"] for x in pl["diff"]["removed"]] == ["830903"] and pl["diff"]["total_after"] == 7
    assert pl["truncated"]
    R.apply(email(extra_a21=False, truncate=True, note="子丑工具股份有限公司(BJ:830903)今日出单。"), "merge", by="admin")
    v = R.view()
    lv = {r["name"]: r["level"] for r in v["items"]}
    assert "子丑工具股份有限公司" not in lv and lv["寅卯环保股份有限公司"] == "approval"
    assert v["logs"][0]["removed"][0]["code"] == "830903" and v["logs"][0]["notes"][0]["act"] == "出单"
    # 只给了 A1-1 一段：合并时其它项目类型保留；全量替换就只剩 A1-1
    only_a11 = "\n".join(email().split("\n")[:34])
    assert R.plan(only_a11, "merge")["diff"]["total_after"] == 7
    assert R.plan(only_a11, "replace")["diff"]["total_after"] == 3
    import pytest
    with pytest.raises(ValueError):
        R.apply("没有名单", "replace")
    assert R.lookup(["688901.SH", "600519.SH"]) == {"688901.SH": {"level": "approval", "level_txt": "需合规事前审批", "deal": "A2-1"}}


def test_api_admin_only(app_env):
    anon = TestClient(app_env["app"])
    assert anon.get("/api/admin/restricted").status_code == 401
    assert anon.get("/restricted.html", follow_redirects=False).status_code == 302
    u = client(app_env, "lisi", "Lisi12345")
    assert u.get("/api/admin/restricted").status_code == 403
    assert u.post("/api/admin/restricted/import", json={"text": email()}).status_code == 403
    a = client(app_env, "admin", "Admin1234")
    assert a.get("/api/admin/restricted").json()["n"] == 0
    r = a.post("/api/admin/restricted/preview", json={"text": email(), "mode": "merge"})
    assert r.status_code == 200 and r.json()["diff"]["total_after"] == 8 and r.json()["items"] == []
    assert a.get("/api/admin/restricted").json()["n"] == 0          # 预览不写库
    assert a.post("/api/admin/restricted/import", json={"text": email(), "mode": "bad"}).status_code == 400
    assert a.post("/api/admin/restricted/import", json={"text": "  "}).status_code == 400
    r = a.post("/api/admin/restricted/import", json={"text": email(), "mode": "merge"})
    assert r.status_code == 200 and r.json()["diff"]["total_after"] == 8
    v = a.get("/api/admin/restricted").json()
    assert v["n"] == 8 and v["logs"][0]["by_user"] == "admin" and v["updated"]
    assert a.get("/api/admin/restricted/check?symbols=009902.SZ,000001.SZ").json() == {"009902.SZ": {"level": "approval", "level_txt": "需合规事前审批", "deal": "A2-1"}}
    assert a.get("/restricted.html").status_code == 200
    assert "TRS股票限制名单" in a.get("/assets/app.js").text


def html_email(extra=True):
    """照着真实邮件 HTML 的表格结构编的：每个项目类型一行，代码、公司名各是一串小表格，后面四栏限制范围。"""
    def sub(vals):
        return "".join(f'<table><tbody><tr><td><strong>&nbsp;</strong><strong>{v}</strong></td></tr></tbody></table>' for v in vals)

    def names(pairs):
        return "".join(f'<table><tbody><tr><td><strong><font>{en + "<br>" if en else ""}</font><font>{cn}<br></font></strong></td></tr></tbody></table>' for en, cn in pairs)

    def col(*rs):
        return "<td>" + "".join(f"<font>{en}</font><br><font>{cn}</font><br><br>" for en, cn in rs) + "</td>"

    NO = ("No restriction", "无限制")
    rows = [
        ("A1-1", ["", "NEEQ:870001"], [("Alpha Medical", "甲乙医疗股份有限公司"), ("Beta Bank", "丙丁银行股份有限公司")],
         [col((SOL_EN, SOL_CN), (CMT_EN, CMT_CN)), col((BAN_EN, BAN_CN), (IPO_EN, IPO_CN)), col((AM_EN, AM_CN)), col((CMT_EN, CMT_CN))]),
        ("A4", ["SH:600901", "SZ:000902"], [("Gamma Port", "戊己港口股份有限公司"), ("Delta Steel", "庚辛钢铁股份有限公司")],
         [col((SOL_EN, SOL_CN)), col((APV_EN, APV_CN)), col(NO), col((CMT_EN, CMT_CN))]),
        ("A6-1", ["SH:600903"], [("Eta Gas", "壬癸燃气股份有限公司")],
         [col(NO), col(("Prohibit dealing", "禁止交易名单公司的证券及其衍生品(获豁免自营买卖商资格的机构除外)")), col(("Prohibit dealing", "禁止交易名单公司的证券及其衍生品(获豁免基金经理除外)")), col(NO)]),
        ("A7-1", ["", ""], [(None, "测试一号封闭式基础设施证券投资基金"), (None, "测试二号封闭式基础设施证券投资基金")],
         [col((CMT_EN, CMT_CN)), col(("Without the pre-approval", "未经法律合规部事先批准，不得参与本次发行的询价和申购")), col(("x", "未经合规管理部事先批准，不得参与本次发行的询价和申购（公募证券投资基金不受限制）")), col((CMT_EN, CMT_CN))]),
    ]
    if not extra:
        rows = rows[:2]
    body = "".join(f'<tr><td align="center"><font>{d}</font></td><td>{sub(c)}</td><td>{names(n)}</td>{"".join(cols)}</tr>' for d, c, n, cols in rows)
    return ("<html><body><div>提示：测试出单股份有限公司(SZ:<wbr>009901)今日出单。</div><div>(2026-12-02)</div>"
            f"<table><tbody><tr><th>项目类型代码</th><th>股份代码</th></tr>{body}</tbody></table>"
            "<strong>1、限制名单中的标的均是以公司维度列入，具体限制证券范围请查阅各业务对应的限制要求。</strong></body></html>")


def test_parse_html_by_columns(env):
    from app import restricted as R
    p = R.parse(html_email())
    secs = {s["deal"]: s for s in p["sections"]}
    assert p["as_of"] == "2026-12-02" and p["full"] and not p["warnings"]
    assert p["notes"][0]["code"] == "009901"
    assert secs["A1-1"]["level"] == "ban" and secs["A1-1"]["n"] == 2 and secs["A1-1"]["listed"] == 1
    assert secs["A4"]["level"] == "approval" and not secs["A4"]["ipo"]          # 无项目类型横杠的代码也认
    assert secs["A6-1"]["level"] == "ban" and not secs["A6-1"]["ipo"]
    assert secs["A7-1"]["level"] == "ipo" and secs["A7-1"]["listed"] == 0
    it = {x["name"]: x for x in p["items"]}
    assert it["丙丁银行股份有限公司"]["code"] == "870001" and it["甲乙医疗股份有限公司"]["code"] is None
    assert it["壬癸燃气股份有限公司"]["rules"]["broker"] == ["无限制"] and it["戊己港口股份有限公司"]["rules"]["am"] == ["无限制"]
    assert it["测试一号封闭式基础设施证券投资基金"]["name_en"] is None


def test_full_email_merge_is_snapshot(env):
    from app import restricted as R
    R.apply(html_email(), "merge", by="admin")
    assert R.view()["n"] == 7 and R.view()["as_of"] == "2026-12-02"
    # 第二天完整邮件里没有 A6-1、A7-1 了：完整邮件的合并以邮件为准，它们移出
    pl = R.plan(html_email(extra=False), "merge")
    assert pl["full"] and pl["diff"]["total_after"] == 4 and len(pl["diff"]["removed"]) == 3


def test_check_codes_and_names(app_env):
    a = client(app_env, "admin", "Admin1234")
    a.post("/api/admin/restricted/import", json={"text": html_email(), "mode": "merge"})
    r = a.post("/api/admin/restricted/query", json={"q": "600901, sz000902 600903.SH 600519 丙丁银行 测试一号 不存在的名字xx"}).json()
    by = {x["input"]: x for x in r["results"]}
    assert by["600901"]["hit"] and by["600901"]["level"] == "approval" and by["600901"]["hits"][0]["deal"] == "A4"
    assert by["sz000902"]["code"] == "000902" and by["sz000902"]["hit"]
    assert by["600903.SH"]["level"] == "ban"
    assert not by["600519"]["hit"] and by["600519"]["level"] is None
    assert by["丙丁银行"]["code"] == "870001" and by["丙丁银行"]["level"] == "ban"
    assert by["测试一号"]["hit"] and by["测试一号"]["code"] is None
    assert not by["不存在的名字xx"]["hit"]
    assert r["n_hit"] == 5 and r["as_of"] == "2026-12-02"
    u = client(app_env, "lisi", "Lisi12345")
    assert u.post("/api/admin/restricted/query", json={"q": "600901"}).status_code == 403


def test_watchlist_tags_restricted(app_env):
    a = client(app_env, "admin", "Admin1234")
    a.post("/api/admin/restricted/import", json={"text": html_email(), "mode": "merge"})
    r = a.post("/api/watchlist", json={"code": "600901"})
    assert r.status_code == 200, r.text
    assert r.json()["rl"]["level"] == "approval"
    a.post("/api/watchlist", json={"code": "600519"})
    w = a.get("/api/watchlist").json()
    assert w["rl_on"] and {x["code"]: (x["rl"] or {}).get("level") for x in w["rows"]} == {"600901": "approval", "600519": None}
    u = client(app_env, "lisi", "Lisi12345")
    r = u.post("/api/watchlist", json={"code": "600901"})
    assert r.status_code == 200 and r.json()["rl"] is None
    w = u.get("/api/watchlist").json()
    assert not w["rl_on"] and "rl" not in w["rows"][0]
