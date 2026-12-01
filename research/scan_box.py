"""箱体震荡 → 箱顶盘整不回落 → 准备突破：形态识别、全市场扫描、历史检验（2026-12-01）。

形态（参照用户给的雷科防务 15 分钟图）：
1. 箱体：盘整段之前 B 根K线，实体（开盘 / 收盘）上沿 H、下沿 L，宽度 H/L−1 在 3%~15%；
   横向（前三分之一和后三分之一的均价相差不超过箱宽的一半）、来回震荡（收盘穿越箱体中线 ≥ 4 次）。
2. 箱顶盘整：最近 k 根全部收在箱体上部（≥ 下沿 + 55% 箱宽），平均在 70% 以上，
   这 k 根的最高最低差 ≤ 箱宽的一半（振幅收窄），成交量不超过箱体期均量的 1.3 倍（没有放量出货），20 根均线向上。
3. 现价在箱顶 −2% ~ +3% 之间（贴着箱顶、还没走远）。

用法：
  python research/scan_box.py scan  m15.parquet quotes.parquet     全市场扫描，输出候选
  python research/scan_box.py replay m15.parquet 002413.SZ          逐根回放某只股票，看哪天触发
  python research/scan_box.py bt15                                  自选 10 只 15 分钟线历史检验（2020 起）
  python research/scan_box.py btmonth [strict]                       按月线位置（3 年区间）分组检验，全市场日K 2015-2023
  python research/scan_box.py btday                                 全市场日K历史检验（2019-2023，随机 800 只）
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]

P15 = {"B": (48, 64, 80), "k": (8, 16, 24)}          # 15 分钟：箱体 3~5 天，盘整半天~一天半
PDAY = {"B": (15, 20, 30), "k": (3, 5, 8)}            # 日K：箱体 3~6 周，盘整 3~8 天
P15S = {"B": (64, 80), "k": (16, 24)}                 # 严格版：箱体 4~5 天，箱顶盘整至少 1 天
PDAYS = {"B": (20, 30), "k": (5, 8)}
STRICT = False        # 严格版另加：盘整振幅 ≤ 箱宽 35%、平均位置 ≥ 75%、低点抬高、缩量（≤ 箱体均量）、
                      # 均线多头（5 > 10 > 20 根）且收盘站上 60 根均线、箱宽 ≥ 5%


def detect(o, h, l, c, v, i, B, k):
    """以第 i 根收盘为止判断。返回评分（越大越像）或 None。"""
    if i < B + k + 20:
        return None
    s0, s1 = i - k - B + 1, i - k + 1          # 箱体 [s0, s1)，盘整 [s1, i]
    bt = np.maximum(o[s0:s1], c[s0:s1]); bb = np.minimum(o[s0:s1], c[s0:s1])
    H, L = bt.max(), bb.min()
    if L <= 0:
        return None
    w = H - L; width = H / L - 1
    if not (0.03 <= width <= 0.15):
        return None
    cb = c[s0:s1]; third = max(1, B // 3)
    if abs(cb[:third].mean() - cb[-third:].mean()) > 0.5 * w:
        return None
    mid = (H + L) / 2
    side = np.sign(cb - mid); side = side[side != 0]
    crosses = int((side[1:] != side[:-1]).sum())
    if crosses < 4:
        return None
    cc = c[s1:i + 1]
    if cc.min() < L + 0.55 * w or cc.mean() < L + 0.70 * w:
        return None
    rng = h[s1:i + 1].max() - l[s1:i + 1].min()
    if rng > 0.5 * w:
        return None
    if not (H * 0.98 <= c[i] <= H * 1.03):
        return None
    vb = v[s0:s1].mean()
    if vb <= 0 or v[s1:i + 1].mean() > 1.3 * vb:
        return None
    ma = c[i - 19:i + 1].mean(); ma_prev = c[i - 27:i - 7].mean()
    if ma <= ma_prev:
        return None
    half = max(1, k // 2)
    hl = 1.0 if l[i - half + 1:i + 1].min() >= l[s1:s1 + half].min() else 0.0
    if STRICT:
        m5, m10, m20 = c[i - 4:i + 1].mean(), c[i - 9:i + 1].mean(), c[i - 19:i + 1].mean()
        m60 = c[max(0, i - 59):i + 1].mean()
        if not (rng <= 0.35 * w and (cc.mean() - L) >= 0.75 * w and hl and v[s1:i + 1].mean() <= vb
                and m5 > m10 > m20 and c[i] > m60 and width >= 0.05):
            return None
    # 评分：盘整越紧、越贴箱顶、低点越抬高、量越缩、震荡越充分越高
    score = (40 * (1 - rng / (0.5 * w)) + 25 * (cc.mean() - L) / w + 10 * hl
             + 15 * np.clip(1 - v[s1:i + 1].mean() / (1.3 * vb), 0, 1) + 10 * min(crosses, 10) / 10)
    return {"score": round(float(score), 1), "H": H, "L": L, "width": width, "k": k, "B": B, "crosses": crosses,
            "tight": rng / w, "pos": (cc.mean() - L) / w, "vol_ratio": v[s1:i + 1].mean() / vb, "higher_lows": bool(hl)}


def best(o, h, l, c, v, i, P):
    out = None
    for B in P["B"]:
        for k in P["k"]:
            r = detect(o, h, l, c, v, i, B, k)
            if r and (out is None or r["score"] > out["score"]):
                out = r
    return out


def arrays(g):
    return tuple(g[x].to_numpy(float) for x in ("open", "high", "low", "close", "vol"))


def scan(m15_path, quotes_path):
    m = pd.read_parquet(m15_path).sort_values(["code", "dt"])
    q = pd.read_parquet(quotes_path).set_index("code")
    rows = []
    for code, g in m.groupby("code"):
        g = g[g.vol > 0]
        if len(g) < 150:
            continue
        o, h, l, c, v = arrays(g)
        r = best(o, h, l, c, v, len(c) - 1, P15)
        if r:
            qq = q.loc[code] if code in q.index else {}
            rows.append({"代码": code, "名称": qq.get("name", ""), "现价": c[-1], "今日涨跌%": qq.get("chg"),
                         "评分": r["score"], "箱顶": round(r["H"], 2), "箱底": round(r["L"], 2), "箱宽%": round(r["width"] * 100, 1),
                         "距箱顶%": round((c[-1] / r["H"] - 1) * 100, 2), "盘整根数": r["k"], "箱体根数": r["B"],
                         "盘整振幅/箱宽": round(r["tight"], 2), "盘整位置": round(r["pos"], 2), "量比箱体": round(r["vol_ratio"], 2),
                         "低点抬高": r["higher_lows"], "换手%": qq.get("turnover"), "成交额万": qq.get("amount_wan"),
                         "流通市值亿": qq.get("mcap_float"), "最新时间": g.dt.iloc[-1]})
    R = pd.DataFrame(rows).sort_values("评分", ascending=False)
    return R


def replay(m15_path, code):
    g = pd.read_parquet(m15_path)
    g = g[(g.code == code) & (g.vol > 0)].sort_values("dt").reset_index(drop=True)
    o, h, l, c, v = arrays(g)
    for i in range(len(c)):
        r = best(o, h, l, c, v, i, P15)
        if r:
            print(g.dt[i], round(c[i], 2), r["score"], f"箱 {r['L']:.2f}~{r['H']:.2f}", f"k={r['k']} B={r['B']}")


def forward(o, h, c, i, hs):
    """第 i 根收盘触发、下一根开盘买入后的收益，以及期间最高涨幅。"""
    if i + 1 >= len(c):
        return None
    e = o[i + 1]
    out = {}
    for name, n in hs.items():
        j = min(len(c) - 1, i + n)
        out[name] = c[j] / e - 1
    n = max(hs.values())
    out["期间最高"] = h[i + 1:min(len(c), i + 1 + n)].max() / e - 1
    return out


def events(o, h, l, c, v, P, hs, gap):
    ev, base, last = [], [], -10 ** 9
    step = max(1, gap // 4)
    for i in range(60, len(c) - 1):
        f = forward(o, h, c, i, hs)
        if f is None:
            continue
        if i % step == 0:
            base.append(f)
        if i - last < gap:
            continue
        r = best(o, h, l, c, v, i, P)
        if r:
            ev.append({**f, "score": r["score"], "i": i}); last = i
    return ev, base


def report(ev, base, label):
    E, Bs = pd.DataFrame(ev), pd.DataFrame(base)
    cols = [x for x in E.columns if x not in ("score", "i")]
    out = pd.DataFrame({"形态触发后（均值%）": E[cols].mean() * 100, "上涨比例%": (E[cols] > 0).mean() * 100,
                        "全部K线（均值%）": Bs[cols].mean() * 100, "全部上涨比例%": (Bs[cols] > 0).mean() * 100}).round(2)
    print(f"\n{label}：触发 {len(E)} 次，对照 {len(Bs)} 个时点")
    print(out.to_string())
    if len(E) >= 40:
        hi = E[E.score >= E.score.median()]
        print("评分高的一半：", (hi[cols].mean() * 100).round(2).to_dict())
    return out


def bt15():
    m = pd.read_parquet("/home/claude/w10/min5.parquet")
    m = m[(m.volume > 0) & (m.date < "2026-11-27")].copy()
    t = m.time.astype(int); hm = (t // 100) * 60 + t % 100
    m["b"] = np.ceil(np.where(t <= 1130, hm - 570, 120 + hm - 780) / 15).astype(int)
    g15 = m.groupby(["code", "date", "b"], sort=True).agg(open=("open", "first"), high=("high", "max"), low=("low", "min"),
                                                         close=("close", "last"), vol=("volume", "sum")).reset_index()
    EV, BS = [], []
    for code, g in g15.groupby("code"):
        o, h, l, c, v = arrays(g)
        ev, base = events(o, h, l, c, v, P15, {"1天": 16, "3天": 48, "5天": 80}, gap=16)
        EV += ev; BS += base
    R = report(EV, BS, "自选 10 只 15 分钟线 2020-2026")
    R.to_csv("/home/claude/w10/box_bt15.csv")


def btday(n=800, seed=7):
    """全市场日K（/home/claude/data/daily_2019~2023，价格 × 复权因子，成交量 = 成交额 / 均价），排除 ST。"""
    d = pd.concat([pd.read_parquet(f"/home/claude/data/daily_{y}.parquet") for y in range(2019, 2024)])
    d = d[d.is_st == 0]
    codes = d.code.unique()
    rng = np.random.default_rng(seed); pick = set(rng.choice(codes, min(n, len(codes)), replace=False))
    EV, BS = [], []
    for code, g in d[d.code.isin(pick)].groupby("code"):
        g = g.sort_values("date")
        if len(g) < 120:
            continue
        af = g.adj_factor.to_numpy(float)
        o, h, l, c = (g[x].to_numpy(float) * af for x in ("open", "high", "low", "close"))
        v = (g.amount / g.vwap.replace(0, np.nan)).fillna(0).to_numpy(float)
        ev, base = events(o, h, l, c, v, PDAY, {"5天": 5, "10天": 10, "20天": 20}, gap=10)
        EV += ev; BS += base
    R = report(EV, BS, f"全市场随机 {len(pick)} 只日K 2019-2023")
    R.to_csv("/home/claude/w10/box_btday.csv")


def _bt_month_one(args):
    code, g, P, strict = args
    global STRICT
    STRICT = strict
    g = g.sort_values("date")
    if len(g) < 600:
        return [], []
    af = g.adj_factor.to_numpy(float)
    o, h, l, c = (g[x].to_numpy(float) * af for x in ("open", "high", "low", "close"))
    v = (g.amount / g.vwap.replace(0, np.nan)).fillna(0).to_numpy(float)
    st = g.is_st.to_numpy()
    hh = pd.Series(h).rolling(750, min_periods=500).max().to_numpy()
    ll = pd.Series(l).rolling(750, min_periods=500).min().to_numpy()
    pos = (c - ll) / np.where(hh - ll > 0, hh - ll, np.nan)
    hs = {"5天": 5, "10天": 10, "20天": 20}
    ev, base, last = [], [], -10 ** 9
    for i in range(60, len(c) - 1):
        if not np.isfinite(pos[i]) or st[i]:
            continue
        f = forward(o, h, c, i, hs)
        if f is None or i + 20 >= len(c):
            continue
        if i % 5 == 0:
            base.append({**f, "pos": pos[i]})
        if i - last < 10:
            continue
        r = best(o, h, l, c, v, i, P)
        if r:
            ev.append({**f, "pos": pos[i], "score": r["score"]}); last = i
    return ev, base


def btmonth(n=6000, seed=11):
    """箱体形态按"月线位置"（现价在过去 3 年最高 / 最低之间的位置）分组，和同组随便哪天买入比。全市场日K 2015-07~2023-12。"""
    from multiprocessing import Pool
    d = pd.concat([pd.read_parquet(f"/home/claude/data/daily_{y}.parquet",
                                   columns=["date", "code", "open", "high", "low", "close", "amount", "vwap", "adj_factor", "is_st"])
                   for y in range(2015, 2024)])
    codes = d.code.unique()
    rng = np.random.default_rng(seed); pick = set(rng.choice(codes, min(n, len(codes)), replace=False))
    groups = [(c, g, PDAY, STRICT) for c, g in d[d.code.isin(pick)].groupby("code")]
    EV, BS = [], []
    with Pool(2) as pool:
        for ev, base in pool.imap_unordered(_bt_month_one, groups, chunksize=20):
            EV += ev; BS += base
    E, Bs = pd.DataFrame(EV), pd.DataFrame(BS)
    bins = [0, 0.2, 0.5, 0.8, 1.0001]; labels = ["低位 <20%", "偏低 20~50%", "偏高 50~80%", "高位 ≥80%"]
    E["月线位置"] = pd.cut(E.pos, bins, labels=labels, right=False); Bs["月线位置"] = pd.cut(Bs.pos, bins, labels=labels, right=False)
    rows = []
    for lab in labels:
        e, b = E[E["月线位置"] == lab], Bs[Bs["月线位置"] == lab]
        row = {"月线位置": lab, "触发次数": len(e)}
        for x in ("5天", "10天", "20天"):
            row[f"形态{x}%"] = round(e[x].mean() * 100, 2); row[f"同组任意日{x}%"] = round(b[x].mean() * 100, 2)
        row["形态20天上涨比例%"] = round((e["20天"] > 0).mean() * 100, 1); row["同组20天上涨比例%"] = round((b["20天"] > 0).mean() * 100, 1)
        row["形态20天涨超10%比例"] = round((e["20天"] > 0.10).mean() * 100, 1); row["同组涨超10%比例"] = round((b["20天"] > 0.10).mean() * 100, 1)
        rows.append(row)
    R = pd.DataFrame(rows)
    pd.set_option("display.width", 250)
    print(f"随机 {len(pick)} 只，{'严格' if STRICT else '宽松'}版，触发 {len(E)} 次，对照 {len(Bs)} 个时点")
    print(R.to_string(index=False))
    R.to_csv(f"/home/claude/w10/box_btmonth_{'strict' if STRICT else 'loose'}.csv", index=False)
    E.to_parquet(f"/home/claude/w10/box_btmonth_events_{'strict' if STRICT else 'loose'}.parquet")


if __name__ == "__main__":
    cmd = sys.argv[1]
    if "strict" in sys.argv:
        STRICT = True; P15, PDAY = P15S, PDAYS
        sys.argv.remove("strict")
    if cmd == "scan":
        R = scan(sys.argv[2], sys.argv[3]); pd.set_option("display.width", 250); print(R.head(40).to_string(index=False))
        R.to_csv("/home/claude/w10/box_scan.csv", index=False)
    elif cmd == "replay":
        replay(sys.argv[2], sys.argv[3])
    elif cmd == "bt15":
        bt15()
    elif cmd == "btday":
        btday()
    elif cmd == "btmonth":
        btmonth()
