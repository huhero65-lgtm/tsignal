"""缠论信号出来后，什么时候下单价格更好（2026-12-24 用户同意）。

以前的结论：docs 4.14 只用自选 10 只，次日开盘最好；“当天尾盘下单”在 4.4 里更好、在 4.5 和第 5 节里更差，互相矛盾。这次 125 只一起测。
跑之前写定：
- 价格：b5h 5 分钟K（不复权）按 BaoStock 前复权日K逐日换算。信号：线上的日K缠论分（±40，止盈 2 / 止损 1.5 ATR，最多 15 天，正T + 反T；不含 2026-12-08 起的“涨太远”）。
- 一、收盘出信号，次日什么时候成交。只改成交价、不改成交日，和次日开盘价比：卖出改善 = 成交价 ÷ 开盘 − 1，买入改善 = 1 − 成交价 ÷ 开盘。
  另减去“所有股票所有日子同方向同样做”的平均，看是不是信号本身带来的。开盘那根一字的不算。
- 二、当天 11:00 / 14:30 按估算分直接下单（下一根开盘成交），和收盘确认、次日开盘成交比整轮收益；各自完整回放，因为估算信号有些收盘会消失。
- 2020–2023 训练、2024 验证，两段都比开盘好、且较差一段最好的那条，去 2025-01 以后检验。
  达标：检验期改善 > 0、按天 t ≥ 2、六成以上月份为正。
python -m app.tresearch13
"""
import json
import logging
import os
import sys
import time

import numpy as np
import pandas as pd
from numba import njit

from . import market
from .tresearch7 import _clean
from .tresearch10 import SLOT

log = logging.getLogger("tsignal.tresearch13")
COST = 0.0013
FIXED = ["09:35", "09:45", "10:00", "10:30", "11:00", "13:05", "14:00", "14:50", "15:00"]
RULES = [f"{t} 价" for t in FIXED] + ["均价线", "冲高回落 1%", "挂单 0.5%", "挂单 1%", "挂单 2%", "低开等到 10:30", "低开等到 14:50", "高开等到 10:30", "高开等到 14:50"]


def _paths():
    from . import bsdata
    d = bsdata.folder()
    return d / "tresearch13.json", d / "tresearch13_state.json"


def _state(**kw):
    p = _paths()[1]
    try:
        st = json.loads(p.read_text())
    except Exception:      # noqa: BLE001
        st = {}
    st.update(kw)
    p.write_text(json.dumps(st, ensure_ascii=False))


def fills(P, V, side):
    """P：[天, 48, 开高低收]，V：[天, 48]。side −1 卖、1 买。返回 {规则: 改善}（相对当天开盘，正 = 价格更好）。买入用倒数镜像。"""
    if side == 1:
        P = 1 / P[:, :, [0, 2, 1, 3]]
    o = P[:, 0, 0]; h, c = P[:, :, 1], P[:, :, 3]; nd = len(P); r = {}
    at = lambda t: c[:, SLOT[t]] / o - 1      # noqa: E731
    for t in FIXED:
        r[f"{t} 价"] = at(t)
    typ = P[:, :, 1:].mean(2); vw = np.cumsum(typ * V, 1) / np.maximum(np.cumsum(V, 1), 1e-9)
    end = c[:, -1] / o - 1

    def first(hit, px):
        j = hit.argmax(1); return np.where(hit.any(1), px[np.arange(nd), j] / o - 1, end)
    a = np.arange(48)
    r["均价线"] = first((c > vw) & (a >= 1), c)
    top = np.maximum.accumulate(h, 1)
    r["冲高回落 1%"] = first((c <= top * .99) & (a >= SLOT["10:00"]), c)
    for x in (.005, .01, .02):
        r[f"挂单 {x * 100:g}%"] = np.where((h >= (o * (1 + x))[:, None]).any(1), x, end)
    return r


def gap_rules(r, gap, side):
    """gap：开盘相对昨收（真实方向）；对买入来说低开是有利的，所以按方向翻过来：“低开” = 开得对自己不利。"""
    bad = (gap if side == -1 else -gap) <= -.005; good = (gap if side == -1 else -gap) >= .005
    for t in ("10:30", "14:50"):
        r[f"低开等到 {t}"] = np.where(bad, r[f"{t} 价"], 0.0)
        r[f"高开等到 {t}"] = np.where(good, r[f"{t} 价"], 0.0)
    return r


def est_scores(h, l, c, atr, eh, el, ec):
    """每天用“到某一刻为止”的最高 / 最低 / 现价当作当天K线，算那一刻的缠论分和 ATR。其余各天用完整日K。"""
    from indicators.core import chan2_events, chan_fractals
    n = len(c); T, B = chan_fractals(h, l); _, _, kt, kb = chan2_events(h, l, c)
    k = lambda x: ((x == 2) | (x == 3)).astype(float)      # noqa: E731
    T, B, kt, kb = T.astype(float), B.astype(float), k(kt), k(kb)
    pc = np.r_[np.nan, c[:-1]]; tr = np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc)))
    out = np.full(n, np.nan); ea = np.full(n, np.nan); hh, ll, cc = h.copy(), l.copy(), c.copy()
    for t in range(62, n):
        if not np.isfinite(ec[t]):
            continue
        hh[t], ll[t], cc[t] = eh[t], el[t], ec[t]
        x = t + 1
        a, b = chan_fractals(hh[:x], ll[:x]); _, _, u, d = chan2_events(hh[:x], ll[:x], cc[:x])
        hi60, lo60 = hh[t - 59:x].max(), ll[t - 59:x].min(); pos = (ec[t] - lo60) / (hi60 - lo60) if hi60 > lo60 else .5
        dec = lambda now, past: max(now, .6 * past[t - 1], .3 * past[t - 2])      # noqa: E731
        top = dec(float(a[t]), T) * min(1, max(0, (pos - .5) * 2)) + .3 * dec(float(a[t]) * (u[t] in (2, 3)), T * kt)
        bot = dec(float(b[t]), B) * min(1, max(0, (.5 - pos) * 2)) + .3 * dec(float(b[t]) * (d[t] in (2, 3)), B * kb)
        out[t] = max(-100, min(100, 100 * (top - bot)))
        e = max(eh[t] - el[t], abs(eh[t] - c[t - 1]), abs(el[t] - c[t - 1])); ea[t] = (tr[t - 19:t].sum() + e) / 20
        hh[t], ll[t], cc[t] = h[t], l[t], c[t]
    return out, ea


@njit(cache=False)
def pairs(dec, score, atr, px, start, sell, bot, tp, sl, maxd):
    """按线上规则走一遍。dec：判断用的价格；px[t]：第 t 天的信号成交在什么价（nan = 成交不了）。返回 (开仓天, 平仓天, 方向, 收益)。"""
    n = len(dec); a = np.empty(n, np.int64); b = np.empty(n, np.int64); s_ = np.empty(n, np.int64); r_ = np.empty(n); m = 0
    st = 0; base = at0 = 0.0; t0 = 0; last = -1
    for t in range(start, len(dec)):
        if not np.isfinite(dec[t]):
            continue
        s = score[t]
        if st != 0:
            hit = False
            if st == -1:
                hit = s <= bot or dec[t] <= base - tp * at0 or dec[t] >= base + sl * at0
            else:
                hit = s >= sell or dec[t] >= base + tp * at0 or dec[t] <= base - sl * at0
            if (hit or t - t0 >= maxd) and np.isfinite(px[t]):
                a[m] = t0; b[m] = t; s_[m] = st; r_[m] = (px[t] / base - 1) * st; m += 1
                st = 0; last = t
            continue
        if t == last or not np.isfinite(s) or not atr[t] > 0 or not np.isfinite(px[t]):
            continue
        if s >= sell or s <= bot:
            st = -1 if s >= sell else 1
            base = px[t]; at0 = atr[t]; t0 = t
    return a[:m], b[:m], s_[:m], r_[:m]


def agg(day, x, ctrl=None):
    """day：日期；x：每笔。按天聚类的 t、按月为正的比例。"""
    n = len(x)
    if n < 30:
        return {"n": int(n)}
    u, inv = np.unique(day, return_inverse=True); m = x.mean(); s = np.bincount(inv, weights=x - m)
    mon = np.array([d[:7] for d in u]); um, im = np.unique(mon, return_inverse=True); ms = np.bincount(im, weights=np.bincount(inv, weights=x))
    r = {"n": int(n), "days": len(u), "mean": float(m), "t": float(m / (np.sqrt((s ** 2).sum()) / n)) if (s ** 2).sum() > 0 else 0.0, "pos": float((x > 0).mean()),
         "months_pos": int((ms > 0).sum()), "months": len(um)}
    if ctrl is not None:
        r["excess"] = float((x - ctrl).mean())
    return r


def split(d):
    return np.where(d < "2024", "train", np.where(d < "2025", "valid", "test"))


def study(items, progress=lambda s: None):
    """items：可迭代的 (代码, 日K DataFrame 前复权, 5 分钟K列表, 是不是自选)。"""
    import indicators as ind
    from . import params
    Q = params.BASE; sell, bot = Q["thresholds"]["chan"]; A = (float(sell), float(bot), float(Q["tp_atr"]), float(Q["sl_atr"]), int(Q["max_days"]))
    ev, ctrl, rounds = [], {-1: {}, 1: {}}, {k: [] for k in ("次日开盘", "当天 11:00", "当天 14:30", "当天收盘")}
    stay = {"11:00": [0, 0, 0], "14:30": [0, 0, 0]}; nsym = 0; sy = 0.0
    for si, (sym, daily, bars, mine) in enumerate(items):
        dd = {}
        for b in bars:
            t = b["dt"][11:16]
            if t in SLOT:
                dd.setdefault(b["dt"][:10], np.full((48, 5), np.nan))[SLOT[t]] = (b["open"], b["high"], b["low"], b["close"], b["vol"] or 0)
        g = ind.base_features(daily); score = ind.INDICATORS["chan"][1](g); date = g["date"].astype(str).to_numpy(); n = len(g)
        if n < 200:
            continue
        o, h, l, c, atr = (g[k].to_numpy(float) for k in ("open", "high", "low", "close", "atr"))
        P = np.full((n, 48, 5), np.nan)
        for i, d in enumerate(date):
            x = dd.get(d)
            if x is not None and np.isfinite(x).all() and x[-1, 3] > 0:
                x = x.copy(); x[:, :4] *= c[i] / x[-1, 3]; P[i] = x
        ok = np.isfinite(P[:, 0, 0]); live = P[:, :, 1] > P[:, :, 2]
        if ok.sum() < 200:
            continue
        nsym += 1; start = max(80, int(ok.argmax())); sy += (n - start) / 244
        # 一、次日成交时间
        nxt = np.where(ok & live[:, 0], P[:, 0, 0], np.nan); px = np.r_[nxt[1:], np.nan]
        a, b, s, r = pairs(c, score, atr, px, start, *A)
        rounds["次日开盘"] += [(date[i], x, mine) for i, x in zip(a, r)]
        use = np.flatnonzero(ok & live[:, 0] & (np.arange(n) > start)); gap = o[use] / c[use - 1] - 1
        pos = np.full(n, -1); pos[use] = np.arange(len(use))
        for side in (-1, 1):
            f = gap_rules(fills(P[use, :, :4], P[use, :, 4], side), gap, side)
            for k, v in f.items():
                z = ctrl[side].setdefault(k, {})
                for sp in ("train", "valid", "test"):
                    w = split(date[use]) == sp; q = z.setdefault(sp, [0.0, 0]); q[0] += float(v[w].sum()); q[1] += int(w.sum())
            for i, sd, role in [(i, sd, "开") for i, sd in zip(a, s)] + [(i, -sd, "平") for i, sd in zip(b, s)]:
                if sd == side and i + 1 < n and pos[i + 1] >= 0:
                    j = pos[i + 1]; ev.append((date[i + 1], side, role, mine, *[float(f[k][j]) for k in RULES]))
        # 二、当天按估算分下单
        for t in ("11:00", "14:30", "15:00"):
            k = SLOT[t]
            if t == "15:00":
                sc, ea, dec, ex = score, atr, c, np.where(ok & live[:, -1], c, np.nan)      # 参照：假设能按收盘价成交
            else:
                dec = P[:, k, 3]
                sc, ea = est_scores(h, l, c, atr, P[:, :k + 1, 1].max(1), P[:, :k + 1, 2].min(1), dec)
                ex = np.where(live[:, k + 1], P[:, k + 1, 0], np.nan)
                e, f_ = np.where(sc >= sell, 1, np.where(sc <= bot, -1, 0)), np.where(score >= sell, 1, np.where(score <= bot, -1, 0))
                w = np.isfinite(sc) & (np.arange(n) >= start); stay[t][0] += int((e[w] != 0).sum()); stay[t][1] += int(((e != 0) & (e == f_))[w].sum()); stay[t][2] += int((f_[w] != 0).sum())
            a, b, s, r = pairs(dec, sc, ea, ex, start, *A)
            rounds["当天收盘" if t == "15:00" else f"当天 {t}"] += [(date[i], x, mine) for i, x in zip(a, r)]
        if si % 10 == 0:
            progress(f"回测 {si}")
    res = {"meta": {"symbols": nsym, "events": len(ev)}, "next_day": {}, "rounds": {}, "stay": {k: {"est": v[0], "kept": v[1], "close": v[2]} for k, v in stay.items()}}
    d = np.array([e[0] for e in ev]); sd = np.array([e[1] for e in ev]); mine = np.array([e[3] for e in ev], bool); X = np.array([e[4:] for e in ev]); sp = split(d)
    best = None
    for k, name in enumerate(RULES):
        out = {}
        for p in ("train", "valid", "test"):
            cv = {x: ctrl[x][name][p][0] / max(1, ctrl[x][name][p][1]) for x in (-1, 1)}
            w = sp == p; cc = np.where(sd == -1, cv[-1], cv[1])
            out[p] = agg(d[w], X[w, k], cc[w])
            for lab, m in (("卖", sd == -1), ("买", sd == 1), ("自选", mine)):
                out[p][lab] = float(X[w & m, k].mean()) if (w & m).sum() >= 30 else None
        res["next_day"][name] = out
        a, b = out["train"].get("mean", -1), out["valid"].get("mean", -1)
        if min(a, b) > 0 and (best is None or min(a, b) > best[0]):
            best = (min(a, b), name)
    if best:
        t = res["next_day"][best[1]]["test"]
        res["best"] = {"name": best[1], **res["next_day"][best[1]], "pass": bool(t.get("mean", -1) > 0 and t.get("t", 0) >= 2 and t["months_pos"] >= .6 * t["months"])}
    for k, v in rounds.items():
        dd_ = np.array([x[0] for x in v]); r = np.array([x[1] for x in v]) - COST; m = np.array([x[2] for x in v], bool); sp = split(dd_)
        res["rounds"][k] = {p: {**agg(dd_[sp == p], r[sp == p]), "sum": float(r[sp == p].sum()), "自选": float(r[(sp == p) & m].mean()) if ((sp == p) & m).sum() >= 30 else None} for p in ("train", "valid", "test")}
    # 当天下单减次日开盘：按信号日对齐每天的合计收益（两边各自完整回放）
    base = {}
    for x in rounds["次日开盘"]:
        base[x[0]] = base.get(x[0], 0) + x[1] - COST
    for k in ("当天 11:00", "当天 14:30", "当天收盘"):
        y = {}
        for x in rounds[k]:
            y[x[0]] = y.get(x[0], 0) + x[1] - COST
        ds = np.array(sorted(set(base) | set(y))); df = np.array([y.get(z, 0) - base.get(z, 0) for z in ds]) / max(1, nsym); sp = split(ds)
        for p in ("train", "valid", "test"):
            z = agg(ds[sp == p], df[sp == p]); res["rounds"][k][p]["vs_open"] = {"per_symbol": float(df[sp == p].sum()), "t": z.get("t"), "months_pos": z.get("months_pos"), "months": z.get("months")}
    return res


def _daily(symbols, start="2019-06-01"):
    """BaoStock 前复权日K，存一份（data/b5h_daily），下次直接用。"""
    from . import bsdata, datasource
    d = bsdata.folder("b5h_daily"); out = {}
    for i, s in enumerate(symbols):
        p = d / f"{s}.csv"
        if not p.exists():
            for k in range(3):
                try:
                    df, _ = datasource.baostock_daily(s, start); df.drop(columns=["is_live"]).to_csv(p, index=False)
                    break
                except Exception as e:      # noqa: BLE001
                    log.warning("日K %s 第 %d 次：%s", s, k + 1, e); time.sleep(3)
        if p.exists():
            out[s] = pd.read_csv(p, dtype={"date": str})
        if i % 10 == 0:
            _state(msg=f"日K {i}/{len(symbols)}")
    return out


def run():
    from . import bsdata, store
    t0 = time.time()
    _state(running=True, msg="准备", started=market.now().isoformat(timespec="seconds"), finished=None, pid=os.getpid())
    try:
        syms = bsdata.symbols("b5h"); own = set(store.universe()); D = _daily(syms)
        res = study(((s, D[s], bsdata.load(s, "b5h"), s in own) for s in syms if s in D), lambda m: _state(msg=m))
        res["meta"].update(own=len(own & set(D)), seconds=round(time.time() - t0))
        _paths()[0].write_text(json.dumps(_clean(res), ensure_ascii=False))
        _state(running=False, msg="完成", finished=market.now().isoformat(timespec="seconds"))
    except Exception as e:      # noqa: BLE001
        log.exception("tresearch13 失败")
        _state(running=False, msg=f"失败：{type(e).__name__} {e}"[:300], finished=market.now().isoformat(timespec="seconds"))


def status():
    a, b = _paths()
    return {"state": json.loads(b.read_text()) if b.exists() else {}, "result": json.loads(a.read_text()) if a.exists() else None}


def start():
    import subprocess
    st = status()["state"]
    if st.get("running") and st.get("pid"):
        try:
            os.kill(st["pid"], 0)
            return {"ok": False, "msg": "已经在跑了"}
        except OSError:
            pass
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    p = subprocess.Popen(["nice", "-n", "19", sys.executable, "-m", "app.tresearch13"], cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return {"ok": True, "msg": f"开始（低优先级后台进程 {p.pid}）"}


if __name__ == "__main__":
    run()
