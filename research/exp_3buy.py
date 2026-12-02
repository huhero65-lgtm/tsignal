"""三买分等级回测（2026-12-02，用户要求先回测再决定要不要做“三买识别”指标）。

  python research/exp_3buy.py            # 自选 10 只：日K、60/30/15 分钟（5 分钟线合成，2020 年起）
  python research/exp_3buy.py --market   # 另加全市场日K（随机 600 只，2018–2026）

三买：严格缠论（research/chan_strict.py）逐根回放识别，“笔中枢”和“线段中枢”两种级别都测。
在确认三买的那根K线收盘后，下一根开盘买入，看之后 1 / 3 / 5 / 10 个交易日的涨跌，以及：
- 守住率：10 个交易日内收盘始终不跌回中枢上沿（ZG）
- 带止损交易：收盘跌破 ZG 次日开盘卖，否则 10 个交易日后卖，扣 0.2% 成本
分等级：
- A：之前（最近一次一卖之后）出现过一买 / 类一买 / 二买，且大级别向上
- B：大级别向上，但之前没有一买 / 二买（上升途中的中继三买）
- C：大级别向下（多半是下跌途中的反弹）
大级别向上：日K看 60 日线向上且收盘在其上方；分钟线看前一天日线收在 20 日线上方且 20 日线向上。
回踩深浅：回踩低点离 ZG 不超过 1 倍 ATR 为“浅（贴近上沿）”，否则“远（没真正回踩）”。
对照：同样股票、同样时段里任意一根K线下一根开盘买入的同样持有期涨跌（随机基准），以及“大级别向上”时的基准。
"""
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
import chan_strict as CS  # noqa: E402

HORIZ = (1, 3, 5, 10)
COST = 0.002


def atr_of(h, l, c, n=14):
    pc = np.r_[c[0], c[:-1]]
    tr = np.maximum(h - l, np.maximum(np.abs(h - pc), np.abs(l - pc)))
    return pd.Series(tr).ewm(alpha=1 / n, adjust=False).mean().to_numpy()


def daily_trend(dd):
    """{date: 大级别是否向上}（分钟线用：前一天日线收在 20 日线上方且 20 日线比 5 天前高）。"""
    c = dd.close.to_numpy(float)
    ma = pd.Series(c).rolling(20).mean().to_numpy()
    up = (c > ma) & (ma > np.r_[np.full(5, np.nan), ma[:-5]])
    prev = np.r_[False, up[:-1]]
    return dict(zip(dd.date.astype(str), prev))


def run_one(args):
    """一只股票、一个周期、一个级别：返回 (事件列表, 基准收益数组 dict)。"""
    code, g, level, per_day, trend_map = args
    g = g.reset_index(drop=True)
    o, h, l, c = (g[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    n = len(c)
    if n < 200:
        return [], {}
    atr = atr_of(h, l, c)
    events, _ = CS.replay(h, l, c, level=level, window=400, gap=4)
    if per_day == 1:
        ma60 = pd.Series(c).rolling(60).mean().to_numpy()
        up = (c > ma60) & (ma60 > np.r_[np.full(10, np.nan), ma60[:-10]])
    else:
        up = np.array([bool(trend_map.get(str(d), False)) for d in g.date])
    out = []
    for idx, e in enumerate(events):
        i, code3, stop, name, flags, endk = e
        if code3 != 3 or i + 1 >= n:
            continue
        before = events[:idx]
        lb = max([x[0] for x in before if x[1] in (1, 4, 2)], default=-1)
        ls = max([x[0] for x in before if x[1] in (-1, -4)], default=-1)
        pre = lb > ls
        grade = ("A" if pre else "B") if up[i] else "C"
        entry = o[i + 1]
        row = {"_i": i, "code": code, "date": str(g.date.iat[i]), "grade": grade, "pre12": pre, "up": bool(up[i]),
               "near": bool((l[endk] - stop) <= atr[endk]), "depth_pct": (l[endk] / stop - 1) * 100}
        for d in HORIZ:
            j = i + d * per_day
            row[f"r{d}"] = (c[j] / entry - 1) * 100 if j < n else np.nan
        j10 = min(n - 1, i + 10 * per_day)
        held = c[i + 1:j10 + 1]
        row["hold"] = bool((held >= stop).all()) if i + 10 * per_day < n else np.nan
        # 带止损：收盘跌破 ZG → 下一根开盘卖；否则 10 天后收盘卖
        ex = None
        for k in range(i + 1, min(n, i + 10 * per_day + 1)):
            if c[k] < stop:
                ex = o[k + 1] if k + 1 < n else c[k]
                break
        if ex is None and i + 10 * per_day < n:
            ex = c[i + 10 * per_day]
        row["trade"] = ((ex / entry - 1) - COST) * 100 if ex is not None else np.nan
        out.append(row)
    base = {}
    s0 = 60 * per_day                                  # 上市头 60 个交易日不算
    for d in HORIZ:
        k = d * per_day
        if n > s0 + k + 2:
            r = (c[k:n] / o[1:n - k + 1] - 1) * 100    # 第 i 根收盘后、i+1 根开盘买入，第 i+k 根收盘卖
            base[f"r{d}"] = r[s0:]
            base[f"u{d}"] = up[s0:n - k]
    return [x for x in out if x["_i"] >= s0], base


def summarize(name, events, bases, years, n_stock):
    E = pd.DataFrame(events)
    rows = []
    allb = {k: np.concatenate([b[k] for b in bases if k in b]) for k in ("r1", "r3", "r5", "r10", "u1", "u3", "u5", "u10") if any(k in b for b in bases)}

    def line(label, x):
        r = {"样本": name, "分组": label, "次数": len(x), "每只每年": round(len(x) / max(years, 1e-9) / max(n_stock, 1), 2)}
        for d in HORIZ:
            v = x[f"r{d}"].dropna()
            r[f"{d}天均%"] = round(v.mean(), 2) if len(v) else None
            r[f"{d}天涨%"] = round((v > 0).mean() * 100) if len(v) else None
        hv = x["hold"].dropna()
        r["守住率%"] = round(hv.astype(float).mean() * 100) if len(hv) else None
        tv = x["trade"].dropna()
        r["止损交易均%"] = round(tv.mean(), 2) if len(tv) else None
        return r
    if len(E):
        rows.append(line("全部三买", E))
        for gname, m in (("A 有一二买+大级别向上", E.grade == "A"), ("B 大级别向上、无一二买", E.grade == "B"),
                         ("C 大级别向下", E.grade == "C"), ("A 且回踩贴近上沿", (E.grade == "A") & E.near),
                         ("回踩贴近上沿（全部）", E.near), ("回踩没贴近上沿（全部）", ~E.near)):
            rows.append(line(gname, E[m]))
    b = {"样本": name, "分组": "基准：任意时点买入", "次数": len(allb.get("r1", []))}
    bu = {"样本": name, "分组": "基准：大级别向上时买入"}
    for d in HORIZ:
        if f"r{d}" in allb:
            v = allb[f"r{d}"]; u = allb[f"u{d}"].astype(bool)
            b[f"{d}天均%"] = round(np.nanmean(v), 2); b[f"{d}天涨%"] = round(np.nanmean(v > 0) * 100)
            bu[f"{d}天均%"] = round(np.nanmean(v[u]), 2) if u.any() else None
            bu[f"{d}天涨%"] = round(np.nanmean(v[u] > 0) * 100) if u.any() else None
    rows += [b, bu]
    return rows


def watch_sets():
    d = pd.read_parquet("/home/claude/w10/bao_daily.parquet")
    d = d[(d.tradestatus.astype(str) == "1")].copy()
    for k in ("open", "high", "low", "close", "volume"):
        d[k] = pd.to_numeric(d[k], errors="coerce")
    d = d[d.volume > 0].sort_values(["code", "date"])
    daily = {c: g.reset_index(drop=True) for c, g in d.groupby("code")}
    trend = {c: daily_trend(g) for c, g in daily.items()}
    sets = [("自选10·日K", {c: g[["date", "open", "high", "low", "close"]] for c, g in daily.items()}, 1)]
    m = pd.read_parquet("/home/claude/w10/min5.parquet")
    m = m[m.volume > 0].copy()
    t = m.time.astype(int); hm = (t // 100) * 60 + t % 100
    m["sm"] = np.where(t <= 1130, hm - 570, 120 + hm - 780)
    for tfm in (60, 30, 15):
        mm = m.assign(b=np.ceil(m.sm / tfm).astype(int))
        bars = mm.groupby(["code", "date", "b"], sort=True).agg(open=("open", "first"), high=("high", "max"), low=("low", "min"),
                                                                close=("close", "last")).reset_index()
        sets.append((f"自选10·{tfm}分钟", {c: g[["date", "open", "high", "low", "close"]] for c, g in bars.groupby("code")}, 240 // tfm))
    return sets, trend


def market_set(n=600):
    ps = [pd.read_parquet(f"/home/claude/data/daily_{y}.parquet", columns=["date", "code", "open", "high", "low", "close", "adj_factor", "amount", "is_st"])
          for y in range(2018, 2027)]
    p = pd.concat(ps)
    p = p[(p.amount > 0) & (p.is_st == 0)]
    codes = p.code.drop_duplicates().sample(n, random_state=11)
    p = p[p.code.isin(codes)].copy()
    for k in ("open", "high", "low", "close"):
        p[k] = p[k] * p.adj_factor
    p["date"] = p.date.astype(str)
    return {c: g.sort_values("date")[["date", "open", "high", "low", "close"]] for c, g in p.groupby("code")}


def main():
    rows = []
    sets, trend = watch_sets()
    if "--market" in sys.argv:
        sets.append(("全市场600·日K", market_set(), 1))
    for name, S, per_day in sets:
        for level in ("bi", "seg"):
            args = [(c, g, level, per_day, trend.get(c, {})) for c, g in S.items()]
            with ProcessPoolExecutor(2) as ex:
                res = list(ex.map(run_one, args, chunksize=4))
            events = [e for r in res for e in r[0]]
            bases = [r[1] for r in res if r[1]]
            bars = sum(len(g) for g in S.values())
            years = bars / per_day / 242 / max(len(S), 1)
            rows += summarize(f"{name}·{'笔中枢' if level == 'bi' else '线段中枢'}", events, bases, years, len(S))
            print(name, level, "三买", len(events), flush=True)
            pd.DataFrame(rows).to_csv(ROOT / "research/results/three_buy.csv", index=False)
    print(ROOT / "research/results/three_buy.csv")


if __name__ == "__main__":
    main()
