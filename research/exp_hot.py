"""热点打法：买点 × 卖点回测（2026-12-02，讨论 ML1 迁到做T系统之前先定买卖规则）。

  python research/exp_hot.py 本地数据目录 拉取数据目录 输出目录

数据：
- 2015-07 ~ 2023-12：本地全A股日K（不复权价 + 复权因子 + 涨跌停价 + ST，含已退市）
- 2024-01 ~ 2026-12：腾讯前复权日K（research/fetch_hot.py 拉取），在 2023-12-29 和本地后复权价接上
- 概念板块：东方财富概念指数日K和当前成分（用今天的成分回看过去，结果偏乐观）

事件（模拟"负责人认定主线"，和 ML1 回测同一口径）：某天概念近 20 日相对全市场等权涨了 15% 以上、
20 日涨幅排进前 10；同一概念 40 个交易日内只算一次。按之后 40 日概念相对大盘的表现分：
跑赢 10% 以上 = 判断对，跑输 = 判断错，其余 = 一般。

选股（剔除 ST、上市不满 60 个交易日、当天停牌），四组：
  最强3只：近 20 日涨幅最大的 3 只
  剔蹭概念最强3只：先剔除近 60 日和概念指数日收益相关系数 < 0.5 的，再取涨幅最大的 3 只（ML1 补股规则）
  自选优先+补齐：概念里的用户自选股优先（按 20 日涨幅），不够 3 只按上一组补齐（做T版选股规则）
  仅自选股：只买概念里的自选股（十几只、且是今天的自选股回看过去，样本小、有事后偏差，只作参考）

买点（第 t 天收盘后决定，t+1 执行；窗口 10 个交易日）：
  B  次日开盘买（开盘涨停买不进，顺延，最多 3 天）
  A10/A5  每天按 10 日线 / 5 日线 × 1.01 挂次日限价，最低价碰到即成交，价格 = min(开盘, 限价)，一字板不算碰到
  C  回调后转强：事件后出现过收跌日，之后某天收盘高于前一天最高价，次日开盘买
  D  分两笔：一半按 B，一半按 A10
卖点（收盘判断，次日按均价（(开+高+低+收)/4）卖，开盘跌停卖不出就顺延）；全部带止损：收盘低于成本 10%：
  H10 / H20  持有满 10 / 20 个交易日
  S10 / S20  个股收盘跌破 10 日 / 20 日线（最多持有 40 天）
  TR15  收盘从买入后最高收盘回撤 15%（最多 40 天）
  B10 / B20  概念指数收盘跌破 10 日 / 20 日线（最多 40 天）
  BD8  概念指数从事件后最高点回撤 8%（最多 40 天）
  TP  涨 20% 先卖一半，剩下按 B10（最多 40 天）
收益扣 0.3% 来回成本；超额 = 交易收益 − 同期全市场等权收益。每次事件 3 个名额，没成交的名额按 0 计。
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

WATCH = ["301201.SZ", "603613.SH", "601020.SH", "688228.SH", "688230.SH", "688622.SH", "301577.SZ", "301611.SZ",
         "300666.SZ", "300679.SZ", "688629.SH", "301209.SZ", "301095.SZ"]
SKIP = ("融资融券", "深股通", "沪股通", "MSCI", "标准普尔", "富时罗素", "预盈", "预增", "预亏", "预减", "扭亏", "昨日",
        "机构重仓", "基金重仓", "QFII", "社保重仓", "证金", "央视50", "上证50", "上证180", "上证380", "中证500", "深成500",
        "创业成份", "HS300", "转债标的", "破净", "低价股", "高送转", "送转", "次新", "AH股", "AB股", "GDR", "B股", "茅指数",
        "宁组合", "百元股", "微盘股", "ST股", "举牌", "参股", "养老金", "国家安防", "长江三角", "专精特新", "科创板做市", "创业板综",
        "北交所", "注册制", "同花顺", "大盘", "中盘", "小盘", "龙头股", "绩优", "超跌", "高股息", "破发", "IPO")
COST = 0.003
END = "2026-12-01"
WIN, HOLD_CAP, STOP = 10, 40, -0.10
ENTRIES = ["B", "A10", "A5", "C", "D"]
EXITS = ["H10", "H20", "S10", "S20", "TR15", "B10", "B20", "BD8", "TP"]


# ---------------- 数据 ----------------
def load_panel(local, fetched):
    """返回宽表 dict：o h l c tp（复权价）、up_open dn_open（开盘涨停 / 跌停）、one（一字）、st、amt；以及日期、代码。"""
    cols = ["date", "code", "open", "high", "low", "close", "amount", "adj_factor", "up_limit", "down_limit", "is_st", "turnover", "vwap"]
    ps = [pd.read_parquet(f, columns=cols) for f in sorted(Path(local).glob("daily_20*.parquet"))]
    a = pd.concat([p for p in ps if len(p)], ignore_index=True)
    a["date"] = pd.to_datetime(a.date).dt.strftime("%Y-%m-%d")
    f = a.adj_factor.astype("float64")
    eps = 0.006
    a["up_open"] = a.open >= a.up_limit - eps
    a["dn_open"] = a.open <= a.down_limit + eps
    a["up_close"] = a.close >= a.up_limit - eps          # 收盘封涨停
    a["up_hit"] = a.high >= a.up_limit - eps             # 盘中碰到过涨停
    # 流通股本 = 成交量 / 换手率（2023 年底的值用来估算 2024 年以后的换手率）
    a["fs"] = (a.amount.astype("float64") / a.vwap.astype("float64")) / (a.turnover.astype("float64") / 100)
    fs0 = a[a.date >= "2023-12-20"].groupby("code").fs.median()
    for k in ("open", "high", "low", "close"):
        a[k] = a[k].astype("float64") * f
    a = a.rename(columns={"code": "symbol", "is_st": "st", "amount": "amt", "turnover": "to"})[
        ["date", "symbol", "open", "high", "low", "close", "amt", "up_open", "dn_open", "up_close", "up_hit", "st", "to"]]
    fps = sorted(Path(fetched).glob("stocks_2024*.parquet"))
    if not fps:
        print("没有 2024 年以后的个股日K，只用本地数据", flush=True)
        return _wide(a)
    b = pd.concat([pd.read_parquet(f) for f in fps], ignore_index=True)
    b = b[b.date <= END]                                   # 拉取当天的盘中K线不算
    b = b.drop_duplicates(["symbol", "date"]).sort_values(["symbol", "date"])
    # 腾讯前复权接到本地后复权：用 2023-12-29 的收盘价比例缩放
    last = a[a.date == "2023-12-29"].set_index("symbol").close
    anchor = b[b.date == "2023-12-29"].set_index("symbol").close
    k = (last / anchor).reindex(b.symbol.unique())
    b["k"] = b.symbol.map(k).fillna(1.0)
    pc = b.groupby("symbol").close.shift(1)
    lim = np.where(b.symbol.str[:3].isin(["300", "301", "688", "689"]), 0.20, 0.10)
    b["up_open"] = (b.open / pc - 1) >= lim - 0.003
    b["dn_open"] = (b.open / pc - 1) <= -lim + 0.003
    b["up_close"] = (b.close / pc - 1) >= lim - 0.003
    b["up_hit"] = (b.high / pc - 1) >= lim - 0.003
    for c in ("open", "high", "low", "close"):
        b[c] = b[c] * b.k
    b["st"] = 0
    # 换手率（%）：成交量 / 流通股本。流通股本只有 2023 年底（本地数据反推）和今天（腾讯）两个值，中间按时间线性插值
    fp1 = Path(fetched) / "floats.parquet"
    fs1 = pd.read_parquet(fp1).set_index("symbol").float_shares if fp1.exists() else pd.Series(dtype=float)
    f0 = b.symbol.map(fs0).astype("float64")
    f1 = b.symbol.map(fs1).astype("float64")
    w = (pd.to_datetime(b.date) - pd.Timestamp("2023-12-29")).dt.days / (pd.Timestamp(END) - pd.Timestamp("2023-12-29")).days
    fe = np.where(f0.notna() & f1.notna(), f0 + (f1 - f0) * w.clip(0, 1), np.where(f0.notna(), f0, f1))
    b["to"] = b.vol / fe * 100
    b = b.rename(columns={"amount": "amt"})
    b = b[b.date > "2023-12-29"][["date", "symbol", "open", "high", "low", "close", "amt", "up_open", "dn_open", "up_close", "up_hit", "st", "to"]]
    return _wide(pd.concat([a, b], ignore_index=True))


def _wide(d):
    W = {}
    for k in ("open", "high", "low", "close", "amt", "to"):
        W[k] = d.pivot(index="date", columns="symbol", values=k).astype("float64")
    dates, syms = W["close"].index, W["close"].columns
    for k in ("up_open", "dn_open", "up_close", "up_hit", "st"):
        W[k] = d.pivot(index="date", columns="symbol", values=k).reindex(index=dates, columns=syms).fillna(0).astype(bool)
    W["tp"] = (W["open"] + W["high"] + W["low"] + W["close"]) / 4
    return W


def market_ew(W):
    """全市场等权日收益：每只股票上市前 10 个交易日不算，单日涨跌截在 ±25%。"""
    c = W["close"]
    r = c.pct_change(fill_method=None)
    age = c.notna().cumsum()
    r = r.where(age > 10).clip(-0.25, 0.25)
    return r.mean(axis=1).fillna(0)


def load_boards(fetched, W, ew_only=False):
    """概念指数用东财的；拿不到的概念用当前成分等权（偏乐观更多，会在结果里注明）。"""
    dates = W["close"].index
    con = pd.read_parquet(Path(fetched) / "concepts.parquet")
    con = con[~con.name.apply(lambda n: any(k in n for k in SKIP))]
    mem = pd.read_parquet(Path(fetched) / "members.parquet")
    mem = mem[mem.code.isin(con.code)]
    members = mem.groupby("code").symbol.apply(list).to_dict()
    p = Path(fetched) / "board_bars.parquet"
    bb = pd.read_parquet(p) if p.exists() else pd.DataFrame(columns=["code", "date", "close"])
    bb = bb[bb.code.isin(con.code) & (not ew_only)]
    B = bb.pivot(index="date", columns="code", values="close").reindex(dates) if len(bb) else pd.DataFrame(index=dates)
    miss = [c for c in con.code if c not in B.columns and c in members]
    if miss:
        r = W["close"].pct_change(fill_method=None).clip(-0.25, 0.25)
        ew = {}
        for c in miss:
            cols = [s for s in members[c] if s in r.columns]
            if len(cols) >= 10:
                x = r[cols].mean(axis=1)
                ew[c] = (1 + x.fillna(0)).cumprod().where(r[cols].notna().sum(axis=1) >= 5)
        if ew:
            B = pd.concat([B, pd.DataFrame(ew)], axis=1)
        print(f"概念指数：东财 {len(B.columns) - len(ew)} 个，成分等权补 {len(ew)} 个", flush=True)
    return con.set_index("code").name.to_dict(), members, B


# ---------------- 事件 ----------------
def find_events(B, mret, names, members, syms, min_hist=60, n=20, thr=0.15):
    """n、thr：近 n 日相对大盘涨 thr 以上且 n 日涨幅排前 10。默认 20 日 15%（ML1）；"早"用 10 日 8%。"""
    mk = (1 + mret).cumprod()
    r20 = B / B.shift(n) - 1
    m20 = mk / mk.shift(n) - 1
    rs = r20.sub(m20, axis=0)
    hist = B.notna().cumsum()
    ok = (hist >= min_hist) & B.notna()
    rank = r20.where(ok).rank(axis=1, ascending=False)
    trig = (rs >= thr) & (rank <= 10) & ok
    fwd = (B.shift(-40) / B - 1).sub(mk.shift(-40) / mk - 1, axis=0)
    out, last = [], {}
    dates = list(B.index)
    for i, d in enumerate(dates):
        for code in trig.columns[trig.iloc[i].to_numpy()]:
            if i - last.get(code, -999) < 40:
                continue
            mem = [s for s in members.get(code, []) if s in syms]
            if len(mem) < 10:
                continue
            last[code] = i
            f = fwd.iat[i, B.columns.get_loc(code)]
            cls = "对" if f > 0.10 else ("错" if f < 0 else "一般") if pd.notna(f) else "未定"
            out.append({"i": i, "date": d, "code": code, "name": names.get(code, code), "rs20": float(rs.iat[i, B.columns.get_loc(code)]),
                        "fwd40": float(f) if pd.notna(f) else np.nan, "cls": cls})
    return pd.DataFrame(out)


# ---------------- 交易模拟 ----------------
class Sim:
    def __init__(self, W, B, mret):
        self.dates = W["close"].index
        self.col = {s: j for j, s in enumerate(W["close"].columns)}
        self.O, self.H, self.L, self.C, self.TP, self.A = (W[k].to_numpy() for k in ("open", "high", "low", "close", "tp", "amt"))
        self.TO = W["to"].to_numpy() if "to" in W else None
        self.UO, self.DO, self.ST = (W[k].to_numpy() for k in ("up_open", "dn_open", "st"))
        self.B = B
        self.mk = (1 + mret).cumprod().to_numpy()
        self.n = len(self.dates)
        self._ec = {}

    def eligible(self, j, i):
        c = self.C[:i + 1, j]
        return (np.isfinite(self.C[i, j]) and not self.ST[i, j] and len(c) >= 61 and np.isfinite(c[-61:]).sum() >= 55
                and np.isfinite(self.A[i, j]) and self.A[i, j] > 0)

    def ma(self, j, i, n):
        x = self.C[i - n + 1:i + 1, j]
        return np.nan if len(x) < n or not np.isfinite(x).all() else x.mean()

    def corr(self, j, i, bcode):
        """近 60 个交易日个股日收益和概念指数日收益的相关系数（ML1 用来剔除蹭概念股）。"""
        if bcode not in self.B:
            return np.nan
        c = self.C[i - 60:i + 1, j]
        b = self.B[bcode].to_numpy()[i - 60:i + 1]
        rs, rb = c[1:] / c[:-1] - 1, b[1:] / b[:-1] - 1
        m = np.isfinite(rs) & np.isfinite(rb)
        return np.corrcoef(rs[m], rb[m])[0, 1] if m.sum() >= 40 else np.nan

    def turn5(self, j, i):
        """近 5 个交易日平均换手率（%）。"""
        if self.TO is None:
            return np.nan
        x = self.TO[i - 4:i + 1, j]
        x = x[np.isfinite(x)]
        return x.mean() if len(x) >= 3 else np.nan

    def r20(self, j, i):
        a, b = self.C[i - 20, j], self.C[i, j]
        return b / a - 1 if np.isfinite(a) and np.isfinite(b) else np.nan

    # 买点：返回 [(买入日下标, 价格, 权重)]
    def entry(self, kind, j, t):
        n = self.n
        if kind == "D":
            return [(i, p, w * 0.5) for k in ("B", "A10") for i, p, w in self.entry(k, j, t)]
        if kind == "B":
            for i in range(t + 1, min(t + 4, n)):
                if np.isfinite(self.O[i, j]) and not self.UO[i, j]:
                    return [(i, self.O[i, j], 1.0)]
            return []
        if kind in ("A10", "A5"):
            m = 10 if kind == "A10" else 5
            for d in range(t, min(t + WIN, n - 1)):
                ma = self.ma(j, d, m)
                if not np.isfinite(ma):
                    continue
                lim, i = ma * 1.01, d + 1
                if np.isfinite(self.L[i, j]) and self.L[i, j] <= lim and self.H[i, j] > self.L[i, j]:
                    return [(i, min(self.O[i, j], lim), 1.0)]
            return []
        if kind == "C":
            dipped = False
            for d in range(t + 1, min(t + WIN, n - 1)):
                c, pc, ph = self.C[d, j], self.C[d - 1, j], self.H[d - 1, j]
                if not (np.isfinite(c) and np.isfinite(pc)):
                    continue
                if dipped and c > ph:
                    i = d + 1
                    if np.isfinite(self.O[i, j]) and not self.UO[i, j]:
                        return [(i, self.O[i, j], 1.0)]
                if c < pc:
                    dipped = True
            return []
        raise ValueError(kind)

    # 卖点：从买入日 b 起，返回 [(卖出日, 价格, 份额)]
    def exit(self, kind, j, b, px, t, bcode):
        n, out, left = self.n, [], 1.0
        cap = 10 if kind == "H10" else 20 if kind == "H20" else HOLD_CAP
        bc = self.B[bcode].to_numpy() if bcode in self.B else None
        peak = self.C[b, j]
        bpeak = np.nanmax(bc[t:b + 1]) if bc is not None else np.nan
        e = b
        while e < n - 1:
            c = self.C[e, j]
            if np.isfinite(c):
                peak = max(peak, c)
                age = e - b
                sell, half = False, False
                if c <= px * (1 + STOP) or age + 1 >= cap:          # 和 ML1 一样：买入当天算第 0 天，第 cap 天卖出
                    sell = True
                elif kind in ("S10", "S20"):
                    ma = self.ma(j, e, 10 if kind == "S10" else 20)
                    sell = np.isfinite(ma) and c < ma and age >= 1
                elif kind == "TR15":
                    sell = c <= peak * 0.85
                elif kind in ("B10", "B20", "BD8", "TP") and bc is not None and np.isfinite(bc[e]):
                    bpeak = max(bpeak, bc[e]) if np.isfinite(bpeak) else bc[e]
                    if kind == "BD8":
                        sell = bc[e] <= bpeak * 0.92
                    else:
                        m = 20 if kind == "B20" else 10
                        x = bc[e - m + 1:e + 1]
                        sell = np.isfinite(x).all() and bc[e] < x.mean() and age >= 1
                    if kind == "TP" and not sell and left == 1.0 and c >= px * 1.2:
                        half = True
                if sell or half:
                    k = e + 1
                    while k < n and (not np.isfinite(self.TP[k, j]) or self.DO[k, j]):
                        k += 1
                    if k >= n:
                        break
                    q = left if sell else 0.5
                    out.append((k, self.TP[k, j], q))
                    left -= q
                    if left <= 1e-9:
                        return out
                    e = k
                    continue
            e += 1
        return out          # 数据结束时还没卖完的，不计入

    def trade(self, entry, exit_, j, t, bcode):
        res = []
        key = (entry, j, t)
        if key not in self._ec:
            self._ec[key] = self.entry(entry, j, t)
        for b, px, w in self._ec[key]:
            sells = self.exit(exit_, j, b, px, t, bcode)
            if not sells or abs(sum(q for _, _, q in sells) - 1) > 1e-6:
                continue
            ret = sum(q * (p / px - 1) for _, p, q in sells) - COST
            mret = sum(q * (self.mk[k] / self.mk[b - 1] - 1) for k, _, q in sells)
            days = sum(q * (k - b) for k, _, q in sells)
            res.append({"w": w, "ret": ret, "ex": ret - mret, "days": days, "buy": str(self.dates[b])})
        return res


def run(W, B, mret, ev, members, out):
    S = Sim(W, B, mret)
    rows = []
    for _, e in ev.iterrows():
        t = int(e.i)
        if t + 2 >= S.n:
            continue
        cand = [(s, S.col[s]) for s in members.get(e.code, []) if s in S.col and S.eligible(S.col[s], t)]
        key = lambda x: -np.nan_to_num(S.r20(x[1], t), nan=-9)      # noqa: E731
        strong = sorted(cand, key=key)[:3]
        fill = sorted([x for x in cand if np.nan_to_num(S.corr(x[1], t, e.code), nan=0) >= 0.5], key=key)
        watch = sorted([x for x in cand if x[0] in WATCH], key=key)[:3]
        mixed = (watch + [x for x in fill if x not in watch])[:3]
        for layer, picks in (("最强3只", strong), ("剔蹭概念最强3只", fill[:3]), ("自选优先+补齐", mixed), ("仅自选股", watch)):
            for en in ENTRIES:
                for xt in EXITS:
                    trades = []
                    for s, j in picks:
                        for tr in S.trade(en, xt, j, t, e.code):
                            trades.append({**tr, "symbol": s})
                    slots = len(picks) if layer == "仅自选股" else 3
                    if not slots:
                        continue
                    ev_ex = sum(tr["w"] * tr["ex"] for tr in trades) / slots
                    rows.append({"layer": layer, "entry": en, "exit": xt, "date": e.date, "code": e.code, "name": e["name"],
                                 "cls": e.cls, "slots": slots, "filled": sum(tr["w"] for tr in trades),
                                 "ev_ex": ev_ex, "trades": trades})
    R = pd.DataFrame(rows)
    R.drop(columns=["trades"]).to_csv(Path(out) / "events_detail.csv", index=False, encoding="utf-8-sig")
    T = pd.DataFrame([{**tr, "layer": r.layer, "entry": r.entry, "exit": r.exit, "date": r.date, "cls": r.cls}
                      for r in R.itertuples() for tr in r.trades])
    T.to_csv(Path(out) / "trades.csv", index=False, encoding="utf-8-sig")
    return R, T


def summarize(R, T, out):
    res = []
    for (layer, en, xt), g in R.groupby(["layer", "entry", "exit"]):
        tg = T[(T.layer == layer) & (T.entry == en) & (T.exit == xt)]
        m = {c: g[g.cls == c].ev_ex.mean() for c in ("对", "一般", "错")}
        R_, W_ = m["对"], m["错"]
        be = -W_ / (R_ - W_) if pd.notna(R_) and pd.notna(W_) and R_ > W_ and W_ < 0 else np.nan
        yr = g.assign(y=g.date.str[:4]).groupby("y").ev_ex.mean()
        wex = np.average(tg.ex, weights=tg.w) if len(tg) else np.nan
        res.append({"样本": layer, "买点": en, "卖点": xt, "事件数": len(g), "成交率": g.filled.sum() / g.slots.sum(),
                    "每笔超额": wex, "每笔胜率": np.average(tg.ex > 0, weights=tg.w) if len(tg) else np.nan,
                    "每笔最差5%": tg.ex.quantile(0.05) if len(tg) else np.nan,
                    "持有天数": np.average(tg.days, weights=tg.w) if len(tg) else np.nan,
                    "事件超额": g.ev_ex.mean(), "判断对": R_, "一般": m["一般"], "判断错": W_, "盈亏平衡准确率": be,
                    "年份为正": f"{(yr > 0).sum()}/{len(yr)}", "分年": " ".join(f"{y[2:]}:{v * 100:+.1f}" for y, v in yr.items())})
    S = pd.DataFrame(res)
    S.to_csv(Path(out) / "summary.csv", index=False, encoding="utf-8-sig")
    return S


def main(local, fetched, out, early=False, ew_only=False):
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    W = load_panel(local, fetched)
    mret = market_ew(W)
    names, members, B = load_boards(fetched, W, ew_only)
    syms = set(W["close"].columns)
    ev = find_events(B, mret, names, members, syms, **({"n": 10, "thr": 0.08} if early else {}))
    ev = ev[ev.i <= len(W["close"].index) - 61]            # 最后 60 个交易日的事件还看不到结果，不算
    ev.to_csv(out / "events.csv", index=False, encoding="utf-8-sig")
    print("事件", len(ev), ev.cls.value_counts().to_dict(), flush=True)
    R, T = run(W, B, mret, ev, members, out)
    S = summarize(R, T, out)
    pd.set_option("display.width", 250); pd.set_option("display.max_columns", 30)
    print(S.drop(columns=["分年"]).round(3).to_string())


if __name__ == "__main__":
    main(*sys.argv[1:4], early="--early" in sys.argv, ew_only="--ew" in sys.argv)
