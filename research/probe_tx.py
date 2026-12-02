import httpx, json, sys
c = httpx.Client(timeout=20, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"})
out = {}
for name, url, p in [("kline_raw", "https://web.ifzq.gtimg.cn/appstock/app/kline/kline", "sz300666,day,,,5"),
                     ("fq_hfq", "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get", "sz300666,day,,,5,hfq"),
                     ("fq_empty", "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get", "sz300666,day,,,5,"),
                     ("fq_raw_noarg", "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get", "sz300666,day,,,5"),
                     ("ifzq_kline", "https://ifzq.gtimg.cn/appstock/app/kline/kline", "sz300666,day,,,5")]:
    try:
        r = c.get(url, params={"param": p}); out[name] = {"status": r.status_code, "head": r.text[:400]}
    except Exception as e:
        out[name] = {"err": repr(e)}
json.dump(out, open(sys.argv[1], "w"), ensure_ascii=False, indent=1)
