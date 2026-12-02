"""主力资金流和股价走势的关联分析（2026-12-02）。在 GitHub Actions 上跑（沙盒连不上行情网站）。

  python research/exp_moneyflow.py 输出目录 300666.SZ 603613.SH ...

数据：新浪“历史成交分布”（MoneyFlow.ssl_qsfx_lscjfb），每天的超大单 r0、大单 r1、中单 r2、小单 r3 净流入，
主力净流入 = 超大单 + 大单（和东方财富口径一致：不含暗盘）。涨跌用新浪的当日涨跌幅（已按除权处理）。
分析：
1. 同日：主力净占比（主力净流入 / 成交额）和当天涨跌的相关系数（主力流入是按主动买卖统计的，同日相关性天然很高）
2. 预测：按当天主力净占比分五档，看之后 1 / 3 / 5 / 10 天的平均涨跌，和全部日子比
3. 连续：连续 3 天主力净流入 / 净流出之后 5 天的表现
4. 背离：价涨主力流出、价跌主力流入之后 5 天的表现
"""
import sys
import time
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

URL = "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/MoneyFlow.ssl_qsfx_lscjfb"
HTTP = httpx.Client(timeout=20, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://vip.stock.finance.sina.com.cn/"})


def fetch(sym, max_pages=40):
    code, ex = sym.split(".")
    rows = []
    for page in range(1, max_pages + 1):
        for _ in range(3):
            try:
                js = HTTP.get(URL, params={"page": page, "num": 100, "sort": "opendate", "asc": 0, "daima": ex.lower() + code}).json()
                break
            except Exception:      # noqa: BLE001
                time.sleep(1); js = None
        if not js:
            break
        rows += js
        if len(js) < 100:
            break
        time.sleep(0.3)
    if not rows:
        return pd.DataFrame()
    d = pd.DataFrame(rows)
    for k in ("trade", "changeratio", "turnover", "netamount", "ratioamount", "r0", "r1", "r2", "r3", "r0_net", "r1_net", "r2_net", "r3_net"):
        d[k] = pd.to_numeric(d[k], errors="coerce")
    d = d.drop_duplicates("opendate").sort_values("opendate").reset_index(drop=True)
    d["amount"] = d[["r0", "r1", "r2", "r3"]].sum(axis=1)
    d["main"] = d.r0_net + d.r1_net
    d["main_pct"] = d.main / d.amount * 100
    d["ret"] = d.changeratio * 100
    return d


def fetch_em(sym):
    """东方财富公开日资金流（约 120 个交易日），只用来和新浪口径对照。"""
    code, ex = sym.split(".")
    secid = ("1." if ex == "SH" else "0.") + code
    try:
        js = HTTP.get("https://push2his.eastmoney.com/api/qt/stock/fflow/daykline/get",
                      params={"lmt": 0, "klt": 101, "secid": secid, "fields1": "f1,f2,f3,f7",
                              "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f62,f63,f64,f65"}).json()
        kl = (js.get("data") or {}).get("klines") or []
    except Exception:      # noqa: BLE001
        return pd.DataFrame()
    rows = [k.split(",") for k in kl]
    return pd.DataFrame({"opendate": [r[0] for r in rows], "em_main": [float(r[1]) for r in rows],
                         "em_pct": [float(r[6]) for r in rows]})


def fwd(ret, n):
    r = ret.to_numpy() / 100
    out = np.full(len(r), np.nan)
    for i in range(len(r) - n):
        out[i] = (np.prod(1 + r[i + 1:i + 1 + n]) - 1) * 100
    return out


def analyze(d):
    d = d[(d.amount > 0) & d.ret.notna()].reset_index(drop=True)
    for n in (1, 3, 5, 10):
        d[f"f{n}"] = fwd(d.ret, n)
    d["q"] = pd.qcut(d.main_pct.rank(method="first"), 5, labels=["最流出", "流出", "中性", "流入", "最流入"])
    s = np.sign(d.main)
    d["in3"] = (s > 0) & (s.shift(1) > 0) & (s.shift(2) > 0)
    d["out3"] = (s < 0) & (s.shift(1) < 0) & (s.shift(2) < 0)
    d["up_out"] = (d.ret > 2) & (d.main < 0)
    d["dn_in"] = (d.ret < -2) & (d.main > 0)
    return d


def main(out, syms):
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    allp = []
    meta = []
    for sym in syms:
        d = fetch(sym)
        if len(d) < 60:
            meta.append({"symbol": sym, "days": len(d)}); continue
        d = analyze(d)
        d["symbol"] = sym
        d.to_csv(out / f"flow_{sym[:6]}.csv", index=False)
        em = fetch_em(sym)
        cmp = d.merge(em, on="opendate") if len(em) else pd.DataFrame()
        meta.append({"symbol": sym, "days": len(d), "from": d.opendate.iat[0], "to": d.opendate.iat[-1],
                     "同日相关": round(d.main_pct.corr(d.ret), 2), "次日相关": round(d.main_pct.corr(d.f1), 3),
                     "5日相关": round(d.main_pct.corr(d.f5), 3),
                     "东财对照天数": len(cmp),
                     "东财新浪主力相关": round(cmp.main.corr(cmp.em_main), 2) if len(cmp) > 10 else None,
                     "方向一致%": round((np.sign(cmp.main) == np.sign(cmp.em_main)).mean() * 100) if len(cmp) else None})
        time.sleep(0.3)
        allp.append(d)
        print(sym, len(d), flush=True)
    P = pd.concat(allp, ignore_index=True)
    rows = []

    def line(label, x):
        r = {"分组": label, "天数": len(x)}
        for n in (1, 3, 5, 10):
            v = x[f"f{n}"].dropna()
            r[f"{n}天均%"] = round(v.mean(), 2); r[f"{n}天涨%"] = round((v > 0).mean() * 100)
        return r
    rows.append(line("全部日子", P))
    for q in ["最流出", "流出", "中性", "流入", "最流入"]:
        rows.append(line(f"主力净占比 {q}（五分之一）", P[P.q == q]))
    rows += [line("连续 3 天主力净流入", P[P.in3]), line("连续 3 天主力净流出", P[P.out3]),
             line("价涨 >2% 但主力净流出", P[P.up_out]), line("价跌 >2% 但主力净流入", P[P.dn_in])]
    P["year"] = P.opendate.str[:4]
    for y, g in P.groupby("year"):
        r = line(f"{y}年 全部", g); rows.append(r)
        for q in ["最流出", "最流入"]:
            rows.append(line(f"{y}年 {q}", g[g.q == q]))
    pd.DataFrame(rows).to_csv(out / "summary.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(meta).to_csv(out / "meta.csv", index=False, encoding="utf-8-sig")
    print(pd.DataFrame(meta).to_string()); print(pd.DataFrame(rows).to_string())


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
