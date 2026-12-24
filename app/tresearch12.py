"""大盘转弱 + 顶部模型 → 先卖、14:50 买回（2026-12-24 用户同意：“可以，继续”）。

跑之前写定：
- 数据 b5h（125 只，2020-01 起 5 分钟K）；大盘 = 这些票相对昨收涨跌的等权平均。2020–2023 训练、2024 挑、2025-01 起检验。
  检验期之前被 4.45–4.47 看过几遍，不算全新 → 就算达标，也还要用以后的行情模拟跟踪才算数。
- 大盘转弱（只用走完的K线）：mom = 30 分钟跌 ≥ 0.3%；low = 创当天新低、低于当天均值、30 分钟在跌；dd = 离当天高点回落 ≥ 0.5%；any = 三个有一个。
- 个股：A = tresearch10 的顶部模型（tmodel10_top，离当天高点半个带宽内），取 2024 年打分的最高 1 / 2 / 5 / 10 / 20%；
  B = 只用“大盘转弱”时的K线重新训练（26 个个股特征 + 5 个大盘特征，直接学先卖拿到 14:50 赚多少），取 2024 年最高 1 / 2 / 5 / 10%；
  对照 = 只看大盘，不挑个股。
- 9:45–14:00 发信号，下一根开盘卖出，每只每天一次，止损 max(1%, 1.5 带宽)，14:50 买回。
- 用 2024 年净收益最高的那条（≥ 200 次、≥ 30 天）去检验。达标：扣 0.13% 后为正、按天 t ≥ 2、至少 60% 的月份为正。
- 收盘任务每天按 TRACK 模拟记账（t_forward，model = KEY），不推送、不当信号。
python -m app.tresearch12
"""
import json
import logging
import os
import sys
import time

import numpy as np

from . import market
from .tresearch7 import _clean
from .tresearch10 import FE, S0, SLOT, _ema, _kd, _outcomes, _scan, first_per, stat

log = logging.getLogger("tsignal.tresearch12")
S1 = SLOT["14:00"]
GATES = ("mom", "low", "dd", "any")
MF = ["m_day", "m_30", "m_15", "m_dd", "m_mean"]
KEY = "mktop_low"        # 选出的那条（最高 10% + dd）检验没过，不跟踪；改跟踪“最高 10% + low”（同一个阈值）——这是看过检验结果才挑的，只能靠以后的行情判断
TRACK = {"model": "A", "gate": "low", "name": "A 顶部模型最高 10% + low"}


def _paths():
    from . import bsdata
    d = bsdata.folder()
    return d / "tresearch12.json", d / "tresearch12_state.json"


def _state(**kw):
    p = _paths()[1]
    try:
        st = json.loads(p.read_text())
    except Exception:      # noqa: BLE001
        st = {}
    st.update(kw)
    p.write_text(json.dumps(st, ensure_ascii=False))


def market_day(m):
    """m：大盘当天 48 根相对昨收的涨跌（没走到的为 nan）。返回 (转弱标记 [48, 4]，大盘特征 [48, 5])，每根只用它及以前。"""
    g = np.zeros((48, 4), bool); f = np.full((48, 5), np.nan, np.float32)
    for s in range(48):
        w = m[:s + 1]
        if not np.isfinite(w).all():
            break
        hi, mean = w.max(), w.mean()
        m30 = m[s] - m[s - 6] if s >= 6 else np.nan
        g[s, 0] = s >= 6 and m30 <= -.003
        g[s, 1] = s >= 6 and m[s] <= w.min() and m[s] < mean and m30 < 0
        g[s, 2] = hi - m[s] >= .005
        g[s, 3] = g[s, :3].any()
        f[s] = (m[s], m30, m[s] - m[s - 3] if s >= 3 else np.nan, hi - m[s], m[s] - mean)
    return g, f


def prep(bars):
    """一只票的 5 分钟K → 数组、按天的带宽 / 昨收 / 5 日涨幅（除权跳空、缺K线的天不做）。盘中最后一天允许没走完。"""
    bars = [b for b in bars if b["dt"][11:16] in SLOT]
    o, h, l, c, v = (np.array([b[x] or 0 for b in bars], float) for x in ("open", "high", "low", "close", "vol"))
    dd = [b["dt"][:10] for b in bars]; slot = np.array([SLOT[b["dt"][11:16]] for b in bars])
    day0, names = [], []
    for i, d in enumerate(dd):
        if not names or d != names[-1]:
            names.append(d); day0.append(i)
    nd = len(names); day0 = np.array(day0 + [len(bars)])
    amp = np.array([h[day0[k]:day0[k + 1]].max() / l[day0[k]:day0[k + 1]].min() - 1 for k in range(nd)])
    dc = np.array([c[day0[k + 1] - 1] for k in range(nd)])
    bands = np.full(nd, np.nan); pc = bands.copy(); ret5 = bands.copy()
    for k in range(6, nd):
        if (k < nd - 1 and day0[k + 1] - day0[k] < 40) or abs(o[day0[k]] / dc[k - 1] - 1) > .21:
            continue
        bands[k] = max(.006, np.sort(amp[k - 5:k])[2] / 4); pc[k] = dc[k - 1]; ret5[k] = np.clip(pc[k] / dc[k - 6] - 1, -.5, .5)
    return dict(o=o, h=h, l=l, c=c, v=v, slot=slot, day0=day0, names=names, nd=nd, bands=bands, pc=pc, ret5=ret5,
                dk=np.repeat(np.arange(nd), np.diff(day0)))


def features(x, mk):
    """mk：每根K线那一刻的大盘涨跌。返回 26 个个股特征（和 tresearch10 顶部模型一样）。"""
    dif = _ema(x["c"], 12) - _ema(x["c"], 26); dea = _ema(dif, 9); K, D = _kd(x["h"], x["l"], x["c"])
    F, _ = _scan(x["o"], x["h"], x["l"], x["c"], x["v"], x["slot"], x["day0"], x["bands"], x["nd"], dif, dea, K, D, x["pc"], x["ret5"])
    F[:, 24] = mk / F[:, 21]; F[:, 25] = F[:, 11] - F[:, 24]
    return F


def ok_pass(s):
    return bool(s.get("net", -1) > 0 and s.get("t_net", 0) >= 2 and s["months_pos"] >= .6 * s["months"])


def study(symbols, load, model_a=None, progress=lambda s: None, params=None):
    """返回 (结果, B 模型)。"""
    import lightgbm as lgb
    X, alld = [], set()
    for sym in symbols:
        x = prep(load(sym))
        if x["nd"] > 20:
            X.append(x); alld |= set(x["names"])
    days = sorted(alld); ix = {d: i for i, d in enumerate(days)}; nd = len(days)
    M = np.zeros((nd, 48)); n = np.zeros((nd, 48))
    for x in X:
        x["di"] = np.array([ix[d] for d in x["names"]])[x["dk"]]
        w = np.isfinite(x["pc"][x["dk"]])
        np.add.at(M, (x["di"][w], x["slot"][w]), (x["c"] / x["pc"][x["dk"]] - 1)[w]); np.add.at(n, (x["di"][w], x["slot"][w]), 1)
    M = np.where(n >= min(30, len(X)), M / np.maximum(n, 1), np.nan)
    G, H = (np.stack(z) for z in zip(*[market_day(m) for m in M]))
    B = np.zeros((nd, 48)); Bn = np.zeros((nd, 48)); q = {k: [] for k in ("F", "g", "r", "d", "s", "sym")}
    for si, x in enumerate(X):
        R = _outcomes(x["o"], x["h"], x["l"], x["c"], x["day0"], x["slot"], -1, x["bands"], x["nd"])[:, 2]
        w = np.isfinite(R); np.add.at(B, (x["di"][w], x["slot"][w]), R[w]); np.add.at(Bn, (x["di"][w], x["slot"][w]), 1)
        keep = w & G[x["di"], x["slot"], 3] & (x["slot"] >= S0) & (x["slot"] <= S1)
        F = features(x, M[x["di"], x["slot"]])
        q["F"].append(np.hstack([F[keep], H[x["di"][keep], x["slot"][keep]]])); q["g"].append(G[x["di"][keep], x["slot"][keep]]); q["r"].append(R[keep])
        q["d"].append(x["di"][keep]); q["s"].append(x["slot"][keep]); q["sym"].append(np.full(keep.sum(), si)); X[si] = None
        if si % 20 == 0:
            progress(f"扫描 {si}/{len(X)}")
    q = {k: np.concatenate(v) for k, v in q.items()}
    d = q["d"]; y = np.array(days); tr, te = y[d] < "2024", y[d] >= "2025"; va = ~tr & ~te
    base = (B / np.maximum(Bn, 1))[d, q["s"]]; uk = q["sym"].astype(np.int64) * 10000 + d
    res = {"meta": {"symbols": len(symbols), "first": days[0], "last": days[-1], "weak_bars": len(d)}, "rules": {}}

    def ev(mask):
        i = np.flatnonzero(mask); i = i[first_per(uk[i])]
        return {p: stat(d[i][m[i]], q["r"][i][m[i]], base[i][m[i]], days) for p, m in (("train", tr), ("valid", va), ("test", te))}

    best = None

    def add(name, mask, spec):
        nonlocal best
        s = res["rules"][name] = ev(mask)
        if spec["model"] != "none" and s["valid"].get("n", 0) >= 200 and s["valid"].get("days", 0) >= 30 and (best is None or s["valid"]["net"] > best[0]):
            best = (s["valid"]["net"], name, spec)

    for gi, g in enumerate(GATES):
        add(f"只看大盘 {g}", q["g"][:, gi], {"model": "none"})
    if model_a is not None:
        cand = q["F"][:, 10] <= .5; p = np.full(len(d), -9.0); p[cand] = model_a.predict(q["F"][cand, :26])
        for t in (1, 2, 5, 10, 20):
            th = float(np.quantile(p[va & cand], 1 - t / 100))
            for gi, g in enumerate(GATES):
                add(f"A 顶部模型最高 {t}% + {g}", cand & (p >= th) & q["g"][:, gi], {"model": "A", "th": th, "gate": g})
    progress("训练 B")
    P = {**dict(objective="regression", learning_rate=.03, num_leaves=31, min_data_in_leaf=2000, feature_fraction=.7, bagging_fraction=.7, bagging_freq=1,
             lambda_l2=20, verbose=-1, num_threads=1, seed=5), **(params or {})}
    yy = np.clip(q["r"], -.05, .05)
    bst = lgb.train(P, lgb.Dataset(q["F"][tr], yy[tr]), 600, valid_sets=[lgb.Dataset(q["F"][va], yy[va])], callbacks=[lgb.early_stopping(80, verbose=False)])
    p = bst.predict(q["F"], num_iteration=bst.best_iteration)
    for t in (1, 2, 5, 10):
        th = float(np.quantile(p[va], 1 - t / 100)); add(f"B 转弱时重训 最高 {t}%", p >= th, {"model": "B", "th": th, "gate": "any"})
    res["b_trees"] = bst.best_iteration; res["b_features"] = [(FE + MF)[k] for k in np.argsort(-bst.feature_importance("gain"))[:10]]
    if best:
        res["best"] = {"name": best[1], **best[2], **res["rules"][best[1]], "pass": ok_pass(res["rules"][best[1]]["test"])}
    return res, bst


def run():
    import lightgbm as lgb
    from . import bsdata
    t0 = time.time(); out = _paths()[0]
    _state(running=True, msg="读数据", started=market.now().isoformat(timespec="seconds"), finished=None, pid=os.getpid())
    try:
        fa = out.with_name("tmodel10_top.txt")
        res, bst = study(bsdata.symbols("b5h"), lambda s: bsdata.load(s, "b5h"), lgb.Booster(model_file=str(fa)) if fa.exists() else None, lambda m: _state(msg=m))
        res["meta"]["seconds"] = round(time.time() - t0)
        bst.save_model(str(out.with_name("tmodel12_b.txt")), num_iteration=bst.best_iteration)
        if res.get("best"):
            b = res["best"]
            out.with_name("tmodel12.json").write_text(json.dumps({**{k: b[k] for k in ("name", "model", "th", "gate")}, "from": str(market.today())}, ensure_ascii=False))
        out.write_text(json.dumps(_clean(res), ensure_ascii=False))
        _state(running=False, msg="完成", finished=market.now().isoformat(timespec="seconds"))
    except Exception as e:      # noqa: BLE001
        log.exception("tresearch12 失败")
        _state(running=False, msg=f"失败：{type(e).__name__} {e}"[:300], finished=market.now().isoformat(timespec="seconds"))


# ---------------- 模拟跟踪：每天收盘按选出的规则记一遍（只算没见过的日子） ----------------
def signal(m5, day, mk, spec, bst):
    """m5：一只票最近几天的 5 分钟K；mk：{"HH:MM": 大盘涨跌}。返回 {t, price, ret} 或 None。"""
    x = prep(m5)
    if not x["names"] or x["names"][-1] != day or not np.isfinite(x["bands"][-1]):
        return None
    m = np.full(48, np.nan)
    for t, v in mk.items():
        if t in SLOT:
            m[SLOT[t]] = v
    g, f = market_day(m); a = x["day0"][-2]; s = x["slot"][a:]
    F = features(x, np.where(x["dk"] == x["nd"] - 1, m[x["slot"]], np.nan))[a:]
    R = _outcomes(x["o"], x["h"], x["l"], x["c"], x["day0"], x["slot"], -1, x["bands"], x["nd"])[a:, 2]
    ok = g[s, GATES.index(spec["gate"])] & (s >= S0) & (s <= S1) & np.isfinite(R)
    if spec["model"] == "A":
        ok &= F[:, 10] <= .5
    else:
        F = np.hstack([F, f[s]])
    i = np.flatnonzero(ok)
    if not len(i):
        return None
    i = i[bst.predict(F[i]) >= spec["th"]]
    if not len(i):
        return None
    return {"t": m5_time(s[i[0]]), "price": float(x["o"][a + i[0] + 1]), "ret": float(R[i[0]])}


def m5_time(s):
    return next(t for t, k in SLOT.items() if k == s)


def record(day, symbols):
    """收盘任务调用。返回 (只数, 轮数)；还没有选出规则返回 None。"""
    import lightgbm as lgb
    from . import db, intraday
    p = _paths()[0].with_name("tmodel12.json")
    if not p.exists():
        return None
    spec = {**json.loads(p.read_text()), **TRACK}            # 阈值用 2024 年最高 10% 那个
    bst = lgb.Booster(model_file=str(p.with_name("tmodel10_top.txt" if spec["model"] == "A" else "tmodel12_b.txt")))
    mk = intraday.market_series(day)
    if len(mk) < 40:
        raise RuntimeError("大盘分钟线不全")
    n = k = 0
    for sym in symbols:
        m5 = [b for b in intraday.stored(sym, "m5") if b["dt"][:10] <= day]
        ds = intraday.split_days(m5)
        if day not in ds or len(ds[day]) < 40 or len(ds) < 7:
            continue
        r = signal([b for d in sorted(ds)[-9:] for b in ds[d]], day, mk, spec, bst); n += 1; k += bool(r)
        db.ex("INSERT OR REPLACE INTO t_forward(date,symbol,model,rounds,pnl_t,wins,kinds,hints) VALUES(?,?,?,?,?,?,?,?)",
              (day, sym, KEY, int(bool(r)), r["ret"] - .0013 if r else 0, int(bool(r and r["ret"] > .0013)), "先卖" if r else "", json.dumps(r, ensure_ascii=False) if r else ""))
    return n, k


def forward():
    from . import db
    return db.q1("SELECT COUNT(DISTINCT date) days, SUM(rounds) rounds, SUM(pnl_t) total, SUM(wins) wins, MIN(date) start FROM t_forward WHERE model=?", (KEY,))


def status():
    a, b = _paths()
    return {"state": json.loads(b.read_text()) if b.exists() else {}, "result": json.loads(a.read_text()) if a.exists() else None, "forward": forward()}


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
    p = subprocess.Popen(["nice", "-n", "19", sys.executable, "-m", "app.tresearch12"], cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return {"ok": True, "msg": f"开始（低优先级后台进程 {p.pid}）"}


if __name__ == "__main__":
    run()
