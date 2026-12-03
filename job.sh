mkdir -p out
python3 - <<'PY' > out/probe.txt 2>&1
import httpx, json
H={"User-Agent":"Mozilla/5.0","Referer":"https://data.eastmoney.com/"}
c=httpx.Client(timeout=20, headers=H)
def show(name, url, params=None):
    try:
        r=c.get(url, params=params); print("==", name, r.status_code); print(r.text[:2500])
    except Exception as e: print("==", name, "ERR", type(e).__name__, e)
show("concepts_all_cols", "https://datacenter-web.eastmoney.com/api/data/v1/get",
     {"reportName":"RPT_F10_CORETHEME_BOARDTYPE","columns":"ALL","filter":'(SECUCODE="300666.SZ")',"pageSize":50,"pageNumber":1})
show("ann_em", "https://np-anotice-stock.eastmoney.com/api/security/ann",
     {"sr":-1,"page_size":5,"page_index":1,"ann_type":"A","client_source":"web","stock_list":"300666","f_node":0,"s_node":0})
show("cninfo_ann", "http://www.cninfo.com.cn/new/hisAnnouncement/query", None)
show("tx_idx", "https://web.ifzq.gtimg.cn/appstock/app/kline/kline", {"param":"sz399006,day,,,5"})
show("tx_idx2", "https://web.ifzq.gtimg.cn/appstock/app/kline/kline", {"param":"sh000688,day,,,5"})
PY
