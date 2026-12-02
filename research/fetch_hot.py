"""热点打法回测的数据（2026-12-02）：在 GitHub Actions 上跑，东方财富公开接口（不带任何账号凭证）。

  python research/fetch_hot.py 输出目录 [all|boards|stocks] [上一次输出目录（boards 只补缺的）]

输出：
- concepts.parquet：概念板块列表（code, name）
- board_bars.parquet：概念板块日K（code, date, open, close, high, low, amount），不复权指数
- members.parquet：概念成分（code, symbol），当前成分（用今天的成分回看过去，结果偏乐观）
- stocks_2024.parquet：全部沪深 A 股 2023-12-01 起的前复权日K（--stocks 时）
  列：symbol, date, open, close, high, low, vol（股）, amount（成交量×均价，近似）；来自腾讯
"""
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pandas as pd

EM = ["push2delay.eastmoney.com", "push2.eastmoney.com"]          # GitHub 机房访问 push2 会 502，push2delay 可以
EMH = ["push2his.eastmoney.com", "push2delay.eastmoney.com", "33.push2his.eastmoney.com"]
TX = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
HDR = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36",
       "Referer": "https://quote.eastmoney.com/", "Connection": "close"}
HTTP = httpx.Client(timeout=15, headers=HDR, limits=httpx.Limits(max_keepalive_connections=0), follow_redirects=False)
STAT = {"ok": 0, "fail": 0}


def get(hosts, path, params, tries=3):
    last = None
    for k in range(tries):
        for h in hosts:
            try:
                r = HTTP.get(f"https://{h}{path}", params=params)
                if r.status_code != 200:
                    last = f"HTTP {r.status_code}"
                    continue
                STAT["ok"] += 1
                return (r.json() or {}).get("data") or {}
            except Exception as e:      # noqa: BLE001
                last = type(e).__name__
        time.sleep(0.5 * (k + 1))
    STAT["fail"] += 1
    raise RuntimeError(f"{path} {params.get('secid') or params.get('fs')}: {last}")


def clist(fs, fields="f12,f13,f14"):
    rows, pn = [], 1
    while True:
        d = get(EM, "/api/qt/clist/get", {"pn": pn, "pz": 100, "po": 1, "np": 1, "fltt": 2, "invt": 2, "fid": "f12",
                                          "fs": fs, "fields": fields})
        diff, total = d.get("diff") or [], d.get("total") or 0
        rows += diff
        if not diff or pn * 100 >= total:
            break
        pn += 1
        time.sleep(0.1)
    return rows


def kline(secid, fqt, beg="0", fields2="f51,f52,f53,f54,f55,f56,f57"):
    d = get(EMH, "/api/qt/stock/kline/get", {"secid": secid, "klt": 101, "fqt": fqt, "beg": beg, "end": "20500101",
                                             "lmt": 5000, "fields1": "f1,f2,f3", "fields2": fields2})
    return d.get("klines") or []


def board_bars(code):
    rows = []
    for k in kline(f"90.{code}", 0):
        x = k.split(",")
        rows.append((code, x[0], float(x[1]), float(x[2]), float(x[3]), float(x[4]), float(x[6])))
    return rows


def members(code):
    out = []
    for x in clist(f"b:{code}"):
        c = str(x.get("f12", ""))
        if len(c) == 6 and c[0] in "036":
            out.append((code, f"{c}.{'SH' if int(x.get('f13') or 0) == 1 else 'SZ'}"))
    return out


def stock_bars(sym):
    """腾讯前复权日K（2023-12-01 起），每页最多 640 根，往前翻页。成交量：科创板单位是股，其余是手。"""
    code, ex = sym.split(".")
    key = ex.lower() + code
    rows, end = [], ""
    for _ in range(4):
        js = None
        for k in range(3):
            try:
                r = HTTP.get(TX, params={"param": f"{key},day,2023-12-01,{end},640,qfq"}, headers={"Referer": "https://gu.qq.com/"})
                js = r.json(); break
            except Exception:      # noqa: BLE001
                time.sleep(0.5 * (k + 1))
        if js is None:
            raise RuntimeError("腾讯日K失败")
        d = ((js.get("data") or {}).get(key)) or {}
        page = d.get("qfqday") or d.get("day") or []
        rows = page + rows
        if len(page) < 640 or not page or page[0][0] <= "2023-12-01":
            break
        import datetime as dt
        end = str(dt.date.fromisoformat(page[0][0]) - dt.timedelta(days=1))
    lot = 1 if code[:3] in ("688", "689") else 100
    out, seen = [], set()
    for x in rows:
        try:
            if x[0] in seen:
                continue
            seen.add(x[0])
            o, c, h, l, v = (float(x[i]) for i in range(1, 6))
        except (TypeError, ValueError, IndexError):
            continue
        out.append((sym, x[0], o, c, h, l, v * lot, v * lot * (o + h + l + c) / 4))
    STAT["ok"] += 1
    return out


def pmap(fn, items, workers=6, label=""):
    out, bad = [], []
    def one(it):
        try:
            return fn(it)
        except Exception as e:      # noqa: BLE001
            bad.append((it, str(e)[:80]))
            return []
    with ThreadPoolExecutor(workers) as ex:
        for i, r in enumerate(ex.map(one, items)):
            out += r
            if (i + 1) % 200 == 0:
                print(label, i + 1, "/", len(items), "失败", len(bad), flush=True)
    print(label, "完成", len(items), "失败", len(bad), bad[:5], flush=True)
    return out, bad


def sina_symbols():
    """沪深 A 股列表（新浪，GitHub 机房能访问）。"""
    url = "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData"
    syms, page = set(), 1
    while page < 120:
        js = None
        for k in range(3):
            try:
                js = HTTP.get(url, params={"page": page, "num": 100, "sort": "symbol", "asc": 1, "node": "hs_a"},
                              headers={"Referer": "https://finance.sina.com.cn/"}).json(); break
            except Exception:      # noqa: BLE001
                time.sleep(1 + k)
        if not js:
            break
        for x in js:
            c = str(x.get("code", ""))
            if len(c) == 6 and c[0] in "036":
                syms.add(f"{c}.{'SH' if c[0] == '6' else 'SZ'}")
        if len(js) < 100:
            break
        page += 1
        time.sleep(0.2)
    return sorted(syms)


def slow(fn, items, label, pause=0.6):
    """单线程慢速重试（东财限流时用）。"""
    out, bad = [], []
    for i, it in enumerate(items):
        try:
            out += fn(it)
        except Exception as e:      # noqa: BLE001
            bad.append((it, str(e)[:60]))
            time.sleep(3)
        time.sleep(pause)
        if (i + 1) % 50 == 0:
            print(label, i + 1, "/", len(items), "失败", len(bad), flush=True)
    print(label, "完成", len(items), "失败", len(bad), flush=True)
    return out, bad


def boards(out, prev=None):
    """概念列表、板块日K、成分股。prev：上一次的输出目录，只补缺的。"""
    if prev:
        con = pd.read_parquet(Path(prev) / "concepts.parquet")
        bb0 = pd.read_parquet(Path(prev) / "board_bars.parquet")
        mm0 = pd.read_parquet(Path(prev) / "members.parquet")
    else:
        cs = clist("m:90+t:3")
        con = pd.DataFrame([(x["f12"], x["f14"]) for x in cs], columns=["code", "name"]).drop_duplicates("code")
        bb0 = pd.DataFrame(columns=["code", "date", "open", "close", "high", "low", "amount"])
        mm0 = pd.DataFrame(columns=["code", "symbol"])
    con.to_parquet(out / "concepts.parquet")
    need_b = [c for c in con.code if c not in set(bb0.code)]
    need_m = [c for c in con.code if c not in set(mm0.code)]
    print("概念", len(con), "缺日K", len(need_b), "缺成分", len(need_m), flush=True)
    bb, _ = slow(board_bars, need_b, "板块日K")
    pd.concat([bb0, pd.DataFrame(bb, columns=bb0.columns)]).to_parquet(out / "board_bars.parquet")
    mm, bad = slow(members, need_m, "成分股")
    pd.concat([mm0, pd.DataFrame(mm, columns=mm0.columns)]).to_parquet(out / "members.parquet")
    pd.DataFrame(bad, columns=["code", "err"]).to_csv(out / "members_failed.csv", index=False)


def stocks(out, shard=0, nshard=1, listfile=None):
    """分片拉取（几个 GitHub 任务并行），每 300 只存一次，超时也能留下已拉到的。listfile：只拉文件里的代码（补失败的）。"""
    syms = sorted(set(Path(listfile).read_text().split())) if listfile else sina_symbols()
    syms = syms[shard::nshard]
    print("A股", len(syms), f"分片 {shard}/{nshard}", flush=True)
    sb, bad3 = [], []
    for k in range(0, len(syms), 300):
        r, b = pmap(stock_bars, syms[k:k + 300], 4 if listfile else 10, f"个股日K {k}")
        sb += r; bad3 += b
        pd.DataFrame(sb, columns=["symbol", "date", "open", "close", "high", "low", "vol", "amount"]).to_parquet(out / f"stocks_2024_{shard}.parquet")
        pd.DataFrame(bad3, columns=["symbol", "err"]).to_csv(out / f"stocks_failed_{shard}.csv", index=False)


def stock_concepts(sym):
    """东财数据中心：一只股票所属的板块（F10 核心题材），用来反推成分（push2 限流时的备用）。"""
    d = None
    for k in range(3):
        try:
            r = HTTP.get("https://datacenter-web.eastmoney.com/api/data/v1/get",
                         params={"reportName": "RPT_F10_CORETHEME_BOARDTYPE", "columns": "SECUCODE,BOARD_CODE,BOARD_NAME",
                                 "filter": f'(SECUCODE="{sym}")', "pageSize": 500})
            d = r.json(); break
        except Exception:      # noqa: BLE001
            time.sleep(1 + k)
    if d is None:
        raise RuntimeError("数据中心失败")
    rows = ((d.get("result") or {}).get("data")) or []
    STAT["ok"] += 1
    return [(f"BK{int(x['BOARD_CODE']):04d}", sym, x.get("BOARD_NAME") or "") for x in rows if str(x.get("BOARD_CODE", "")).isdigit()]


def dc(out, shard, nshard):
    syms = sina_symbols()[shard::nshard]
    print("A股", len(syms), flush=True)
    rows, bad = pmap(stock_concepts, syms, 6, "所属板块")
    pd.DataFrame(rows, columns=["code", "symbol", "name"]).to_parquet(out / f"stock_boards_{shard}.parquet")
    pd.DataFrame(bad, columns=["symbol", "err"]).to_csv(out / f"stock_boards_failed_{shard}.csv", index=False)


def floats(out):
    """腾讯实时行情里的当前流通股本（第 73 个字段），用来估算 2024 年以后的换手率。"""
    syms = sina_symbols()
    rows = []
    for k in range(0, len(syms), 60):
        part = syms[k:k + 60]
        q = ",".join(s.split(".")[1].lower() + s.split(".")[0] for s in part)
        for a in range(3):
            try:
                txt = HTTP.get("https://qt.gtimg.cn/q=" + q, headers={"Referer": "https://gu.qq.com/"}).content.decode("gbk", "ignore")
                break
            except Exception:      # noqa: BLE001
                txt = ""; time.sleep(1 + a)
        for line in txt.split(";"):
            if "~" not in line:
                continue
            f = line.split('"')[1].split("~") if '"' in line else []
            if len(f) > 72 and f[2]:
                try:
                    fs = float(f[72])
                except ValueError:
                    continue
                c = f[2]
                rows.append((f"{c}.{'SH' if c[0] == '6' else 'SZ'}", fs))
        time.sleep(0.2)
    pd.DataFrame(rows, columns=["symbol", "float_shares"]).drop_duplicates("symbol").to_parquet(out / "floats.parquet")
    print("流通股本", len(rows), flush=True)


def main(out, mode, prev=None):
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    if mode in ("boards", "all"):
        boards(out, prev)
    if mode in ("stocks", "all"):
        stocks(out)
    if mode == "float":
        floats(out)
    if mode.startswith("dc"):                    # dc0of2
        i, n = mode[2:].split("of")
        dc(out, int(i), int(n))
    if mode.startswith("shard"):                 # shard0of4
        i, n = mode[5:].split("of")
        stocks(out, int(i), int(n), prev)        # 第三个参数可以是代码列表文件
    print("请求", STAT, flush=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    main(a[0], a[1] if len(a) > 1 else "all", a[2] if len(a) > 2 else None)
