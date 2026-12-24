"""看大盘做T（2026-12-24 用户：“大盘不行了个股也立即抛掉，大盘企稳了买入”）。

跑之前写定：
- 数据 b5h（125 只，2020-01 起 5 分钟K）；大盘 = 这 125 只相对昨收涨跌的等权平均（中小盘为主，走完的 5 分钟K才算）。
- 先卖（大盘转弱）：mom X = 大盘 30 分钟跌 ≥ X；low = 大盘创当天新低且低于当天均值且 30 分钟在跌；dd X = 从当天高点回落 ≥ X。
  先买（大盘企稳）：从当天高点跌过 X，之后低点已过 15 分钟以上、反弹 ≥ 0.2%。每天每条规则只取第一次，9:45–14:00，下一根开盘成交。
- 出场：close = 14:50 还原；mkt = 大盘企稳（先卖的：从进场后低点反弹 ≥ 0.25% 且 15 分钟在涨）/ 再转弱（先买的：镜像）就还原，最迟 14:50。都带个股止损 max(1%, 1.5 带宽)。
- 个股分组：all；strong = 这时比大盘强；weak = 比大盘弱；vol = 近 5 天振幅在当天前三分之一。
- 2020–2024 挑（两段里较差的一段净收益最高），2025-01 以后检验。同一天的票一起涨跌，t 按天算。
- 达标：扣 0.13% 后为正、按天 t ≥ 2、至少 60% 的月份为正。
python -m app.tresearch11
"""
import json
import logging
import os
import sys
import time

import numpy as np

from . import market
from .tresearch7 import _clean
from .tresearch10 import S0, SF, SLOT, passed, stat

log = logging.getLogger("tsignal.tresearch11")
S1 = SLOT["14:00"]
SELL = [("mom", .003), ("mom", .005), ("mom", .008), ("low", 0), ("dd", .005), ("dd", .01), ("dd", .015)]
BUY = [("stab", .005), ("stab", .01), ("stab", .015), ("stab", .02)]
GROUPS = ("all", "strong", "weak", "vol")


def _paths():
    from . import bsdata
    d = bsdata.folder()
    return d / "tresearch11.json", d / "tresearch11_state.json"


def _state(**kw):
    p = _paths()[1]
    try:
        st = json.loads(p.read_text())
    except Exception:      # noqa: BLE001
        st = {}
    st.update(kw)
    p.write_text(json.dumps(st, ensure_ascii=False))


def entry(m, rule, x):
    """m：大盘当天 48 根涨跌。返回第一次触发的那根（只用它及以前），没有为 −1。"""
    for s in range(S0, S1 + 1):
        w = m[:s + 1]
        if rule == "mom":
            hit = s >= 6 and m[s] - m[s - 6] <= -x
        elif rule == "low":
            hit = s >= 6 and m[s] <= w.min() and m[s] < w.mean() and m[s] < m[s - 6]
        elif rule == "dd":
            hit = w.max() - m[s] >= x
        else:
            k = int(w.argmin())
            hit = s - k >= 3 and w[:k + 1].max() - w[k] >= x and m[s] - w[k] >= .002
        if hit:
            return s
    return -1


def leave(m, s, side):
    """大盘反过来了就还原：返回信号那根，最迟 14:45（14:50 收盘还原由调用方处理）。"""
    g = m if side == -1 else -m
    for k in range(s + 3, SF):
        if g[k] - g[s:k + 1].min() >= .0025 and g[k] > g[k - 3]:
            return k
    return SF


def trade(P, s, e, side, sl):
    """P：[只, 48, 开高低收]；s 那根收盘发信号、下一根开盘成交；e 那根发还原信号（SF = 14:50 收盘）。返回每只毛收益，做不了为 nan。"""
    p = P[:, s + 1, 0]
    ok = (P[:, s, 1] > P[:, s, 2]) & (P[:, s + 1, 1] > P[:, s + 1, 2])
    last = SF if e >= SF else e
    out = P[:, SF, 3] if e >= SF else P[:, e + 1, 0]
    r = (out / p - 1) * side
    rng = P[:, s + 1:last + 1]
    bad = rng[:, :, 1] >= (p * (1 + sl))[:, None] if side == -1 else rng[:, :, 2] <= (p * (1 - sl))[:, None]
    hit = bad.any(1); j = bad.argmax(1)
    op = rng[np.arange(len(p)), j, 0]
    lvl = p * (1 - side * sl)
    fill = np.maximum(op, lvl) if side == -1 else np.minimum(op, lvl)
    r = np.where(hit, (fill / p - 1) * side, r)
    r[~ok | ~np.isfinite(r)] = np.nan
    return r


def panel(symbols, load):
    """[天, 只, 48, 4]（float32）、昨收、带宽；除权跳空和缺K线的天为 nan。"""
    raw, alld = [], set()
    for sym in symbols:
        dd = {}
        for b in load(sym):
            t = b["dt"][11:16]
            if t in SLOT:
                dd.setdefault(b["dt"][:10], np.full((48, 4), np.nan, np.float32))[SLOT[t]] = (b["open"], b["high"], b["low"], b["close"])
        raw.append(dd); alld |= set(dd)
    days = sorted(alld); ix = {d: i for i, d in enumerate(days)}
    P = np.full((len(days), len(symbols), 48, 4), np.nan, np.float32); pc = np.full((len(days), len(symbols)), np.nan); bd = pc.copy()
    for j, dd in enumerate(raw):
        ds = sorted(dd); amp = [np.nanmax(dd[d][:, 1]) / np.nanmin(dd[d][:, 2]) - 1 for d in ds]
        for k in range(5, len(ds)):
            x = dd[ds[k]]; p = dd[ds[k - 1]]; p = p[np.isfinite(p[:, 3]), 3][-1]
            if not np.isfinite(x).all() or abs(x[0, 0] / p - 1) > .21:
                continue
            i = ix[ds[k]]; P[i, j] = x; pc[i, j] = p; bd[i, j] = max(.006, sorted(amp[k - 5:k])[2] / 4)
        raw[j] = None
    return days, P, pc, bd


def study(days, P, pc, bd):
    nd = len(days); split = np.array(["train" if d < "2024" else "valid" if d < "2025" else "test" for d in days])
    ret = P[:, :, :, 3] / pc[:, :, None] - 1
    M = np.nanmean(ret, 1) if nd else None
    n = np.isfinite(pc).sum(1); use = np.flatnonzero(n >= min(30, P.shape[1]))
    res = {"meta": {"days": len(use), "first": days[use[0]], "last": days[use[-1]]}, "market": {}, "rules": {}}
    # 大盘自己的惯性：跌了 / 涨了之后，接下来是接着走还是反过来
    for lab, back in (("前30分钟", 6), ("开盘到现在", None)):
        for s in (SLOT["10:00"], SLOT["10:30"], SLOT["11:30"], SLOT["13:30"]):
            for sp in ("train", "valid", "test"):
                u = [i for i in use if split[i] == sp]
                a = np.array([M[i, s] - (M[i, s - back] if back and s >= back else M[i, 0]) for i in u]); b = np.array([M[i, SF] - M[i, s] for i in u])
                q = np.quantile(a, .2) if len(a) > 20 else 0
                res["market"].setdefault(f"{lab} {s}", {})[sp] = {"corr": float(np.corrcoef(a, b)[0, 1]) if len(a) > 20 else None,
                                                                  "after_weak": float(b[a <= q].mean()) if (a <= q).any() else None, "all": float(b.mean()) if len(b) else None}
    best = {}
    for side, rules, key in ((-1, SELL, "先卖"), (1, BUY, "先买")):
        for rn, x in rules:
            for ex in ("close", "mkt"):
                acc = {g: ([], [], []) for g in GROUPS}
                for i in use:
                    s = entry(M[i], rn, x)
                    if s < 0:
                        continue
                    e = SF if ex == "close" else leave(M[i], s, side)
                    sl = np.maximum(.01, 1.5 * bd[i])
                    r = trade(P[i], s, e, side, sl)
                    rel = ret[i, :, s] - M[i, s]; hv = bd[i] >= np.nanquantile(bd[i], 2 / 3)
                    for g, m in (("all", np.ones(len(r), bool)), ("strong", rel > 0), ("weak", rel < 0), ("vol", hv)):
                        w = m & np.isfinite(r)
                        acc[g][0].append(np.full(w.sum(), i)); acc[g][1].append(r[w].astype(float)); acc[g][2].append(np.full(w.sum(), s))
                for g in GROUPS:
                    if not acc[g][0]:
                        continue
                    d, r, _ = (np.concatenate(z) for z in acc[g])
                    out = {}
                    for sp in ("train", "valid", "test"):
                        w = split[d] == sp
                        t = stat(d[w], r[w], np.full(w.sum(), .0013), days)      # 对照取成本：t_edge 就是扣成本后的按天 t
                        out[sp] = t
                    nm = f"{key} {rn}{f' {x * 100:g}%' if x else ''} · {ex} · {g}"
                    res["rules"][nm] = out
                    a, b = out["train"], out["valid"]
                    if a.get("days", 0) >= 60 and b.get("days", 0) >= 15:
                        sc = min(a["net"], b["net"])
                        if key not in best or sc > best[key][0]:
                            best[key] = (sc, nm)
    res["best"] = {k: {"name": n_, **res["rules"][n_], "pass": "net" in res["rules"][n_]["test"] and passed(res["rules"][n_]["test"])} for k, (_, n_) in best.items()}
    return res


def run():
    from . import bsdata
    t0 = time.time()
    _state(running=True, msg="读数据", started=market.now().isoformat(timespec="seconds"), finished=None, pid=os.getpid())
    try:
        days, P, pc, bd = panel(bsdata.symbols("b5h"), lambda s: bsdata.load(s, "b5h"))
        _state(msg="回测")
        res = study(days, P, pc, bd); res["meta"]["seconds"] = round(time.time() - t0)
        _paths()[0].write_text(json.dumps(_clean(res), ensure_ascii=False))
        _state(running=False, msg="完成", finished=market.now().isoformat(timespec="seconds"))
    except Exception as e:      # noqa: BLE001
        log.exception("tresearch11 失败")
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
    p = subprocess.Popen(["nice", "-n", "19", sys.executable, "-m", "app.tresearch11"], cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return {"ok": True, "msg": f"开始（低优先级后台进程 {p.pid}）"}


if __name__ == "__main__":
    run()
