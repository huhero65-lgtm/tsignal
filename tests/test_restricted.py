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
