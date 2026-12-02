import httpx, json, sys
c = httpx.Client(timeout=20, headers={"User-Agent": "Mozilla/5.0"})
out = {}
for code in ("995", "917"):
    r = c.get("https://datacenter-web.eastmoney.com/api/data/v1/get", params={"reportName": "RPT_F10_CORETHEME_BOARDTYPE",
          "columns": "SECUCODE,SECURITY_NAME_ABBR,BOARD_CODE,BOARD_NAME", "filter": f'(BOARD_CODE="{code}")', "pageSize": 500, "pageNumber": 1})
    j = r.json(); res = j.get("result") or {}
    out[code] = {"status": r.status_code, "pages": res.get("pages"), "count": res.get("count"), "n": len(res.get("data") or []),
                 "head": (res.get("data") or [])[:3], "msg": j.get("message")}
json.dump(out, open(sys.argv[1], "w"), ensure_ascii=False, indent=1)
print(json.dumps(out, ensure_ascii=False)[:1500])
