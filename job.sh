set -e
mkdir -p out
python - <<'PY'
import httpx, json
H = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36", "Referer": "https://quote.eastmoney.com/"}
c = httpx.Client(timeout=20, headers=H)
out = {}
def t(name, url, params=None, headers=None):
    try:
        r = c.get(url, params=params, headers=headers)
        out[name] = {"status": r.status_code, "len": len(r.text), "head": r.text[:600]}
    except Exception as e:
        out[name] = {"error": f"{type(e).__name__}: {e}"[:200]}
f2 = "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f62,f63,f64,f65"
for host in ("push2his.eastmoney.com", "7.push2his.eastmoney.com"):
    t(f"em_fflow_day_{host}", f"https://{host}/api/qt/stock/fflow/daykline/get",
      {"lmt": 0, "klt": 101, "secid": "0.300666", "fields1": "f1,f2,f3,f7", "fields2": f2})
t("em_fflow_min", "https://push2.eastmoney.com/api/qt/stock/fflow/kline/get",
  {"lmt": 0, "klt": 1, "secid": "0.300666", "fields1": "f1,f2,f3,f7", "fields2": "f51,f52,f53,f54,f55,f56,f57"})
t("em_ulist_flow", "https://push2.eastmoney.com/api/qt/ulist.np/get",
  {"fltt": 2, "invt": 2, "secids": "0.300666,1.603613", "fields": "f12,f14,f62,f184,f66,f69,f72,f75,f78,f81,f84,f87,f164,f174"})
t("sina_lscjfb", "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/MoneyFlow.ssl_qsfx_lscjfb",
  {"page": 1, "num": 5, "sort": "opendate", "asc": 0, "daima": "sz300666"}, {"Referer": "https://vip.stock.finance.sina.com.cn/"})
t("sina_zjlrqs", "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/MoneyFlow.ssl_qsfx_zjlrqs",
  {"page": 1, "num": 5, "sort": "opendate", "asc": 0, "daima": "sz300666"}, {"Referer": "https://vip.stock.finance.sina.com.cn/"})
t("tencent_ff", "https://qt.gtimg.cn/q=ff_sz300666", None, {"Referer": "https://gu.qq.com/"})
json.dump(out, open("out/probe.json", "w"), ensure_ascii=False, indent=1)
for k, v in out.items(): print(k, v.get("status"), v.get("len"), (v.get("head") or v.get("error", ""))[:150])
PY
