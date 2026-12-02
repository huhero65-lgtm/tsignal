import httpx, json, sys
H = {"User-Agent": "Mozilla/5.0 Chrome/124", "Referer": "https://quote.eastmoney.com/"}
c = httpx.Client(timeout=15, headers=H)
out = {}
def t(name, url, params=None, n=600):
    try:
        r = c.get(url, params=params)
        out[name] = {"status": r.status_code, "len": len(r.text), "head": r.text[:n]}
    except Exception as e:
        out[name] = {"err": repr(e)[:200]}
t("his_stock", "https://push2his.eastmoney.com/api/qt/stock/kline/get", {"secid": "0.300666", "klt": 101, "fqt": 1, "beg": "20261120", "end": "20500101", "fields1": "f1,f2,f3", "fields2": "f51,f52,f53,f54,f55,f56,f57,f59"})
t("his_board", "https://push2his.eastmoney.com/api/qt/stock/kline/get", {"secid": "90.BK1036", "klt": 101, "fqt": 0, "lmt": 3, "end": "20500101", "fields1": "f1,f2,f3", "fields2": "f51,f52,f53"})
t("dc_theme", "https://datacenter-web.eastmoney.com/api/data/v1/get", {"reportName": "RPT_F10_CORETHEME_BOARDTYPE", "columns": "SECUCODE,BOARD_CODE,BOARD_NAME,BOARD_TYPE", "filter": '(SECUCODE="300666.SZ")', "pageSize": 200})
t("dc_theme2", "https://datacenter.eastmoney.com/securities/api/data/v1/get", {"reportName": "RPT_F10_CORETHEME_BOARDTYPE", "columns": "SECUCODE,BOARD_CODE,BOARD_NAME,BOARD_TYPE", "filter": '(SECUCODE="300666.SZ")', "pageNumber": 1, "pageSize": 200, "source": "HSF10", "client": "PC"})
t("emweb_core", "https://emweb.securities.eastmoney.com/PC_HSF10/CoreConception/PageAjax", {"code": "SZ300666"})
t("push2_clist", "https://push2.eastmoney.com/api/qt/clist/get", {"pn": 1, "pz": 5, "fs": "m:90+t:3", "fields": "f12,f14"})
t("push2delay_clist", "https://push2delay.eastmoney.com/api/qt/clist/get", {"pn": 1, "pz": 5, "fs": "m:90+t:3", "fields": "f12,f14"})
t("tencent_k", "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get", {"param": "sz300666,day,2026-11-20,,10,qfq"})
t("sina_list", "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData", {"page": 1, "num": 5, "sort": "symbol", "asc": 1, "node": "hs_a"})
json.dump(out, open(sys.argv[1], "w"), ensure_ascii=False, indent=1)
print(json.dumps({k: v.get("status", v.get("err")) for k, v in out.items()}, ensure_ascii=False))
