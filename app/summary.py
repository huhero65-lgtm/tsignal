"""个股日总结（2026-12-03 起，自选日报个股卡片最上面）：像人写的复盘那样，分几条说清楚“今天为什么这样走”，
每条一句结论 + 几个数据支撑，再给“技术上怎么看”（关键位和两种走法）和一句结论。

只用能查到的数据：日K、分时（5 分钟线）、换手率、大盘和板块指数、所属概念（东方财富，含入选理由）、业绩报表、
股东增减持、限售解禁、公告标题。查不到的不写，不编新闻。"""
import numpy as np

from . import moves

CN = "零一二三四五六七八九"


def _d(x):
    return x[5:].replace("-", "/")


def _p(x):
    return f"{x:.2f}"


def _gain_word(g):
    if g >= 1:
        return f"涨了 {g * 100:.0f}%"
    t = int(g * 10)
    return f"涨了{CN[t]}成" + ("多" if g * 10 - t >= 0.3 else "")


def _drop_word(g):
    t = int(abs(g) * 10)
    return f"跌了{CN[t]}成" + ("多" if abs(g) * 10 - t >= 0.3 else "")


def _days_word(n):
    return "一周" if n <= 6 else "两周" if n <= 11 else "三周" if n <= 16 else "一个月" if n <= 23 else f"{n} 个交易日"


def _money(x):
    """元 → 万元 / 亿元。"""
    if x is None:
        return "—"
    return f"{x / 1e8:.2f} 亿元" if abs(x) >= 1e8 else f"{x / 1e4:.2f} 万元"


def _ma(c, n, end=None):
    end = len(c) if end is None else end
    return float(np.mean(c[end - n:end])) if end >= n else None


def build(d, why_head=None):
    ctx = d.get("context") or {}
    bars = d.get("bars") or []
    if len(bars) < 25 or not ctx:
        return None
    D = [b[0] for b in bars]
    O, H, L, C, A = (np.array([b[i] for b in bars], float) for i in (1, 2, 3, 4, 5))       # A：成交额（亿）
    n = len(C)
    t = n - 1
    lim = ctx.get("lim") or moves.limit_pct(d["symbol"], d.get("name"))
    chg = (C[t] / C[t - 1] - 1) * 100
    turn = ctx.get("turn") or {}
    chip = d.get("chip") or {}
    w = chip.get("winner")
    pos = (d.get("position") or {}).get("pos60")
    ih, iname = ctx.get("idx_hist") or {}, ctx.get("idx_name") or "大盘"
    big = abs(chg) >= 5 or bool(ctx.get("kind"))
    secs = []

    def is_lu(i):
        return moves.kind_of(C[i - 1], H[i], C[i], lim) == "涨停"

    # 1) 近期涨跌幅度
    W = 20
    run_up = run_dn = None
    pk = int(np.argmax(H[n - W:])) + n - W
    lo_from = max(1, n - W - 5)
    if pk > lo_from:
        mn = float(np.min(C[lo_from:pk]))
        bs = max(i for i in range(lo_from, pk) if C[i] <= mn * 1.01)       # 起涨点：最低附近最晚的那天
        g = H[pk] / C[bs] - 1
        if g >= 0.30 and pk >= n - 6 and pk - bs >= 3:
            run_up = (bs, pk, g)
    tr = int(np.argmin(L[n - W:])) + n - W
    if not run_up and tr > lo_from:
        mx = float(np.max(C[lo_from:tr]))
        tp = max(i for i in range(lo_from, tr) if C[i] >= mx * 0.99)
        g = L[tr] / C[tp] - 1
        if g <= -0.25 and tr >= n - 6 and tr - tp >= 3:
            run_dn = (tp, tr, g)
    if run_up:
        bs, pk, g = run_up
        lus = [i for i in range(bs + 1, pk + 1) if is_lu(i)]
        pts = [f"{_d(D[bs])} 收盘 {_p(C[bs])}，到 {_d(D[pk])} 盘中最高 {_p(H[pk])}，{pk - bs} 个交易日涨了约 {g * 100:.0f}%"
               + (f"，中间有 {len(lus)} 个{'20cm ' if lim >= 0.195 else ''}涨停（{'、'.join(_d(D[i]) for i in lus)}）" if lus else "") + "。"]
        helped = [i for i in lus if (ih.get(D[i]) or 0) >= 2.5]
        for i in helped[:2]:
            pts.append(f"{_d(D[i])} 那个涨停当天{iname}涨了 {ih[D[i]]:.1f}%，借了大盘行情的势。")
        if w is not None:
            pts.append(f"按估算的筹码分布，现在获利盘约 {w:.0f}%，平均成本 {chip.get('avg_cost')}。")
        if chg <= -5:
            pts[-1] = pts[-1].rstrip("。") + "。行情这么陡，回吐也会很猛。"
        heavy = "太重" if (w or 0) >= 85 else "很重" if (w or 0) >= 70 else ""
        secs.append({"title": f"{_days_word(pk - bs)}{_gain_word(g)}" + (f"，获利盘{heavy}" if heavy else ""), "points": pts})
    elif run_dn:
        tp, tr, g = run_dn
        pts = [f"{_d(D[tp])} 收盘 {_p(C[tp])}，到 {_d(D[tr])} 盘中最低 {_p(L[tr])}，{tr - tp} 个交易日跌了约 {abs(g) * 100:.0f}%。"]
        if w is not None:
            pts.append(f"按估算的筹码分布，现在获利盘只有约 {w:.0f}%，平均成本 {chip.get('avg_cost')}，上方套牢盘多。")
        secs.append({"title": f"{_days_word(tr - tp)}{_drop_word(g)}" + ("，套牢盘很重" if (w or 100) <= 20 else ""), "points": pts})

    # 2) 板块和大盘（主要原因是板块或大盘时单独说）
    mk = ctx.get("market") or {}
    cps = [x for x in ctx.get("concepts") or [] if x.get("chg") is not None]
    lead = sorted([x for x in cps if (x["chg"] > 0) == (chg >= 0) and abs(x["chg"]) >= 1], key=lambda x: -abs(x["chg"]))[:3]
    bench = next((mk[k] for k in ("创业板指", "科创50", "沪深300") if k in mk), None)
    if abs(chg) >= 2 and lead and abs(lead[0]["chg"]) >= max(1.5, 0.4 * abs(chg)):
        rel = chg - lead[0]["chg"]
        pts = [f"所属概念里{'涨' if chg > 0 else '跌'}得最多的是 " + "、".join(f"{x['name']}（{x['chg']:+.1f}%）" for x in lead)
               + ("，概念涨跌按成分股等权估算" if ctx.get("concept_est") else "") + "。",
               f"它比板块{'强' if rel > 0 else '弱'} {abs(rel):.1f} 个百分点。" if abs(rel) >= 1 else "它和板块基本同步。"]
        if mk:
            pts.append("大盘：" + "、".join(f"{k} {v:+.2f}%" for k, v in mk.items()) + "。")
        secs.append({"title": f"板块{'带着涨' if chg > 0 else '一起跌'}：{lead[0]['name']} {lead[0]['chg']:+.1f}%", "points": pts})
    elif abs(chg) >= 2 and bench is not None and (bench > 0) == (chg > 0) and abs(bench) >= max(1.5, 0.4 * abs(chg)):
        secs.append({"title": f"跟着大盘{'涨' if chg > 0 else '跌'}", "points": ["大盘：" + "、".join(f"{k} {v:+.2f}%" for k, v in mk.items()) + "。"]})

    # 3) 量价和分时
    pts, flat_days = [], []
    tv20 = [turn.get(x) for x in D[n - 21:n - 1] if turn.get(x) is not None]
    tv_med = float(np.median(tv20)) if tv20 else None
    a20 = float(np.mean(A[n - 21:n - 1]))
    hh20 = float(np.max(H[n - 21:n - 1]))
    for i in range(t - 1, t - 4, -1):
        tv = turn.get(D[i])
        heavy_vol = (tv is not None and tv_med and tv >= max(1.5 * tv_med, 8)) or A[i] >= 1.8 * a20
        c_i = (C[i] / C[i - 1] - 1) * 100
        if heavy_vol and -1 < c_i < 6 and H[i] >= hh20 * 0.95:
            flat_days.insert(0, i)
        else:
            break
    if len(flat_days) >= 2:
        cs = [(C[i] / C[i - 1] - 1) * 100 for i in flat_days]
        tvs = [turn.get(D[i]) for i in flat_days if turn.get(D[i]) is not None]
        pts.append(f"{'、'.join(_d(D[i]) for i in flat_days)} 每天成交 {min(A[flat_days]):.1f}~{max(A[flat_days]):.1f} 亿"
                   + (f"，换手 {min(tvs):.0f}%~{max(tvs):.0f}%" if tvs else "") + f"，但价格只涨了 {'、'.join(f'{x:.1f}%' for x in cs)}。"
                   + ("量这么大、涨幅却越来越小，说明上面卖的人越来越多。" if cs[-1] <= cs[0] else "量很大但涨幅不大，上方抛压不轻。"))
    y = t - 1
    if H[y] >= hh20 and C[y] <= H[y] * 0.97:
        pts.append(f"{_d(D[y])} 冲到 {_p(H[y])} 没守住，收在 {_p(C[y])}。")
    it = ctx.get("intraday")
    if it:
        pc = C[t - 1]
        s = f"今天{'低开' if it['open'] < pc * 0.998 else '高开' if it['open'] > pc * 1.002 else '平开'}在 {_p(it['open'])}"
        if chg < 0 and not it["above_prev"]:
            s += f"，全天一次都没回到昨天收盘 {_p(pc)} 上方"
        elif chg > 0 and not it["below_prev"]:
            s += f"，全天都在昨天收盘 {_p(pc)} 上方"
        else:
            s += f"，最高在 {it['t_high']}（{_p(it['high'])}），最低在 {it['t_low']}（{_p(it['low'])}）"
        rng = it["high"] - it["low"]
        near_low = rng > 0 and (it["close"] - it["low"]) / rng <= 0.15
        near_high = rng > 0 and (it["high"] - it["close"]) / rng <= 0.15
        if (it["last30_rank"] <= 2 and abs(it["last30_chg"]) >= 1) or abs(it["last30_chg"]) >= 2:
            tail = ("直接砸到全天最低附近收盘" if near_low and it["last30_chg"] < 0 else
                    "直接拉到全天最高附近收盘" if near_high and it["last30_chg"] > 0 else
                    f"尾盘{'涨' if it['last30_chg'] > 0 else '跌'}了 {abs(it['last30_chg']):.1f}%")
            vol_rank = f"放出全天第{'一' if it['last30_rank'] == 1 else '二'}大的量，" if it["last30_rank"] <= 2 else ""
            s += f"。最后半小时{vol_rank}{'又跌了' if it['last30_chg'] < 0 else '又涨了'} {abs(it['last30_chg']):.1f}%，{tail}" \
                if not vol_rank else f"。最后半小时{vol_rank}{tail}"
        elif near_low:
            s += "，收在全天最低附近"
        elif near_high:
            s += "，收在全天最高附近"
        pts.append(s + "。")
    vr = ctx.get("vr")
    kind = ctx.get("kind")
    verdict = None
    high = (pos is not None and pos >= 70) or bool(run_up)
    rg = H[t] - L[t]
    at_low = rg > 0 and (C[t] - L[t]) / rg <= 0.15
    at_high = rg > 0 and (H[t] - C[t]) / rg <= 0.15
    tv_t = turn.get(D[t])
    heavy = (vr or 0) >= 1.2 or (tv_t is not None and (tv_t >= 15 or tv_t >= max(10, 1.5 * (tv_med or 0))))   # 放量：比前几天多，或换手本身很高
    if chg <= -5 and high and heavy and at_low:
        verdict = "高位放量长阴、收在最低附近，是典型的资金出货形态。"
    elif kind == "冲板回落":
        verdict = f"盘中摸到涨停没封住，收盘回落到 {chg:+.1f}%，上方抛压重；历史上放量冲板失败之后多数偏弱。"
    elif chg >= 5 and at_high and heavy and H[t] >= hh20:
        verdict = "放量突破、收在全天高位，资金抢筹明显。"
    elif chg >= 5 and not at_high and C[t] <= H[t] * 0.97:
        verdict = f"冲高回落了 {(1 - C[t] / H[t]) * 100:.1f}%，上方有抛压。"
    if verdict:
        pts.append(verdict)
    if pts and (big or flat_days):
        if len(flat_days) >= 2 and chg < -2:
            title = f"前{'两' if len(flat_days) == 2 else '三'}天已经出现放量滞涨，今天是兑现"
        elif chg <= -5:
            title = ("今天放量下跌" if heavy else "今天大跌") + ("，收在最低附近" if at_low else "")
        elif chg >= 5:
            title = ("今天放量上涨" if heavy else "今天大涨") + ("，收在最高附近" if at_high else "")
        elif len(flat_days) >= 2:
            title = "已经出现放量滞涨"
        else:
            title = "量价和分时"
        secs.append({"title": title, "points": pts})

    # 4) 业绩和估值
    f = ctx.get("fund") or {}
    pe, mcap = f.get("pe"), f.get("mcap")
    if f and (big or run_up or run_dn or (pe is not None and (pe > 100 or pe < 0))):
        pts = []
        if f.get("eps") is not None and f.get("np") is not None:
            yoy = f.get("np_yoy")
            pts.append(f"{f.get('period') or '最近一期'}每股收益 {f['eps']} 元，净利润 {_money(f['np'])}"
                       + (f"，同比{'增长' if yoy >= 0 else '下降'} {abs(yoy):.2f}%" if yoy is not None else "") + "。")
        if mcap:
            pts.append(f"按今天收盘价算，总市值大约 {mcap:.0f} 亿元，" + (f"市盈率（TTM）约 {pe:.0f} 倍。" if pe and pe > 0 else "公司目前亏损（市盈率为负）。" if pe and pe < 0 else "。"))
        th = [x for x in ctx.get("concepts") or [] if x.get("reason")]
        th = sorted(th, key=lambda x: (not x.get("tracked"), -abs(x.get("chg") or 0)))[:2]
        if th and (run_up or chg > 0):
            pts.append("这波" + ("涨" if run_up or chg > 0 else "炒") + "的主要是题材：" + "；".join(
                f"{x['name']}（{x['reason'][:60]}{'…' if len(x['reason']) > 60 else ''}）" for x in th) + "。")
        yoy = f.get("np_yoy")
        if (pe is not None and (pe > 100 or pe < 0)) or (yoy is not None and yoy < -30):
            title = "业绩撑不住这个价格" if (run_up or (pos or 0) >= 70) else "业绩偏弱、估值偏高"
        elif pe is not None and 0 < pe < 30 and yoy is not None and yoy > 20:
            title = "业绩在增长，估值不算贵"
        else:
            title = "业绩和估值"
        if pts:
            secs.append({"title": title, "points": pts})

    # 5) 潜在抛压 / 重要公告
    pts, bad, good = [], False, False
    for x in ctx.get("lifts") or []:
        if x["date"] >= D[t]:
            pts.append(f"{_d(x['date'])} 有 {x['shares']:.0f} 万股{x['type']}解禁" + (f"，约占总股本 {x['ratio'] * 100:.1f}%" if x.get("ratio") else "")
                       + (f"，按现价约 {x['shares'] * C[t] / 1e4:.1f} 亿元" if x.get("shares") else "") + "。")
            bad = True
    sells = [x for x in ctx.get("holders") or [] if x["dir"] == "减持"]
    for x in sells[:2]:
        pts.append(f"{x['holder']} {_d(x['start'] or x['date'])}~{_d(x['date'])} 减持 {x['num']:.0f} 万股" + (f"，均价 {x['price']:.2f} 元" if x.get("price") else "")
                   + (f"，减持后持股约 {x['after_ratio']:.2f}%" if x.get("after_ratio") else "") + "。")
        bad = True
    if sells and sells[0].get("price") and C[t] > sells[0]["price"]:
        pts.append(f"现在股价比他们减持的价格还高，市场会担心有新的减持计划。")
    buys = [x for x in ctx.get("holders") or [] if x["dir"] == "增持"]
    if buys:
        x = buys[0]
        pts.append(f"{x['holder']} {_d(x['date'])} 增持 {x['num']:.0f} 万股" + (f"（均价 {x['price']:.2f} 元）" if x.get("price") else "") + "。")
        good = True
    shown = " ".join(pts)
    for x in ctx.get("anns_recent") or []:
        if len(pts) >= 5:
            break
        if any(k in x["title"] for k in ("减持", "解禁", "发行", "定增")):
            bad = True
        elif any(k in x["title"] for k in ("回购", "增持")):
            good = True
        if x["title"][:10] not in shown:
            pts.append(f"{_d(x['date'])} 公告：{x['title']}。")
    if pts and (big or run_up or run_dn or bad):
        secs.append({"title": "头上还压着潜在的抛压" if bad else "有回购 / 增持托底" if good else "近期公告", "points": pts})

    if not secs and why_head:
        secs.append({"title": why_head.split("：", 1)[-1].rstrip("。"), "points": [why_head]})

    # 技术上怎么看
    ma5, ma10, ma20, ma60 = (_ma(C, k) for k in (5, 10, 20, 60))
    p5, p10, p20 = (_ma(C, k, t) for k in (5, 10, 20))
    tech = []
    cross = []
    for nm, m, pm in (("5 日线", ma5, p5), ("10 日线", ma10, p10), ("20 日线", ma20, p20)):
        if m and pm and C[t - 1] >= pm and C[t] < m:
            cross.append(f"跌破了 {nm}（{_p(m)}）")
        elif m and pm and C[t - 1] < pm and C[t] >= m:
            cross.append(f"站上了 {nm}（{_p(m)}）")
    candle = "阴线" if C[t] < O[t] else "阳线"
    if cross:
        tech.append(f"今天这根{candle}{'，'.join(cross[:2])}。")
    lus = [i for i in range(n - W, t) if is_lu(i)]
    sup = []                                            # (价位, 名称)
    for i in reversed(lus):
        sup.append((C[i], f"{_d(D[i])} 涨停价"))
    for nm, m in (("5 日线", ma5), ("10 日线", ma10), ("20 日线", ma20), ("60 日线", ma60)):
        if m:
            sup.append((m, nm))
    for x in (d.get("levels") or {}).get("support") or []:
        if "日线" not in x["name"]:                     # 均线上面已经按当天算过了
            sup.append((x["price"], x["name"]))
    below = sorted({round(v, 2): nm for v, nm in sup if v < C[t] * 1.003 and v > C[t] * 0.75}.items(), key=lambda x: -x[0])
    res = [(x["price"], x["name"]) for x in (d.get("levels") or {}).get("resist") or []]
    scen = []
    if chg < 0:
        if below:
            v1, n1 = below[0]
            near = abs(L[t] / v1 - 1) <= 0.015
            tech.append(f"最低 {_p(L[t])}，收盘 {_p(C[t])}" + (f"，刚好守在 {n1} {_p(v1)} 附近，这是第一道支撑。" if near else f"，下方第一道支撑是 {n1} {_p(v1)}。"))
            nxt = [x for x in below[1:] if x[0] < v1 * 0.99][:2]
            zone = f"{_p(min(L[t], v1))}–{_p(max(L[t], v1))}" if near else _p(v1)
            scen.append(f"{zone} 守得住：大概率在{'高位' if high else '这一带'}来回震荡、消化筹码。")
            if nxt:
                scen.append("放量跌破：下一档看 " + "，再往下是 ".join(f"{nm} {_p(v)}" for v, nm in nxt) + "。")
        else:
            tech.append(f"最低 {_p(L[t])}，收盘 {_p(C[t])}，下方近处没有明显支撑。")
    else:
        half = (C[t] + C[t - 1]) / 2
        if chg >= 3:
            scen.append(f"守住 {_p(half)}（今天一半的涨幅）：强势还在" + (f"，上方看 {res[0][1]} {_p(res[0][0])}" if res else "") + "。")
            if below:
                scen.append(f"跌回 {below[0][1]} {_p(below[0][0])} 下方：冲高失败，短线转弱。")
        else:
            if res:
                scen.append(f"站上 {res[0][1]} {_p(res[0][0])}：打开上方空间" + (f"，再看 {res[1][1]} {_p(res[1][0])}" if len(res) > 1 else "") + "。")
            if below:
                scen.append(f"跌破 {below[0][1]} {_p(below[0][0])}：转弱" + (f"，下一档 {below[1][1]} {_p(below[1][0])}" if len(below) > 1 else "") + "。")
    mv = ctx.get("move") or {}
    m, b = mv.get("market"), mv.get("base")
    if m and b:
        tech.append(f"历史上全市场同类情形（{mv['kind']}、{mv['vol']}、60 日{mv['pos']}）之后 5 天平均 {m['r5']:+.1f}%（上涨 {m['up5']:.0f}%），平常 {b['r5']:+.1f}%。")

    # 一句话结论
    amt = A[t]
    if chg <= -5 and high:
        concl = f"一天跌 {abs(chg):.0f}%、成交 {amt:.1f} 亿，短线资金已经开始撤了。这个时候不太适合急着抄底，至少等缩量企稳再说。"
    elif chg <= -5:
        concl = f"一天跌 {abs(chg):.0f}%，还没有止跌信号，别急着接，等缩量企稳再看。"
    elif chg >= 5 and high:
        concl = f"一天涨 {chg:.0f}%" + (f"、放量 {vr} 倍" if vr and vr >= 1.5 else "") + "，情绪很热，不适合追高；有底仓的可以等冲高乏力时做正T。"
    elif chg >= 5:
        concl = f"低位放量上攻，短线转强；回踩不破 {below[0][1]} {_p(below[0][0])} 可以继续看。" if below and (vr or 0) >= 1.5 else f"一天涨 {chg:.0f}%，先看明天能不能守住一半涨幅。"
    else:
        concl = None
    return {"sections": secs[:5], "tech": tech, "scenarios": scen, "conclusion": concl}
