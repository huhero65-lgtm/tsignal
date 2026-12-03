mkdir -p out
python3 - <<'PY' > out/probe.txt 2>&1
import httpx
H={"User-Agent":"Mozilla/5.0","Referer":"https://data.eastmoney.com/"}
c=httpx.Client(timeout=20, headers=H)
U="https://datacenter-web.eastmoney.com/api/data/v1/get"
def show(name, params):
    try:
        r=c.get(U, params=params); print("==", name, r.status_code); print(r.text[:1800])
    except Exception as e: print("==", name, "ERR", e)
show("cpd", {"reportName":"RPT_LICO_FN_CPD","columns":"ALL","filter":'(SECUCODE="300666.SZ")',"sortColumns":"REPORTDATE","sortTypes":"-1","pageSize":2,"pageNumber":1})
show("holder_chg", {"reportName":"RPT_SHARE_HOLDER_INCREASE","columns":"ALL","filter":'(SECURITY_CODE="300666")',"sortColumns":"END_DATE","sortTypes":"-1","pageSize":3,"pageNumber":1})
show("lift", {"reportName":"RPT_LIFT_STAGE","columns":"ALL","filter":'(SECURITY_CODE="300666")',"sortColumns":"FREE_DATE","sortTypes":"-1","pageSize":3,"pageNumber":1})
PY
