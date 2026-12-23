"""量价 v2 的方法用到日内 5 分钟K（2026-12-23 用户：量价这个新策略用到日内的 5 分钟K线测测）。

数据：data/b5 里 BaoStock 一年 5 分钟K（中证 500 均匀抽的 125 只），前半年训练、后半年检验。
A. 日线量价 v2 模型原样用到 5 分钟K：把每根 5 分钟K当一根K线算分，≥ 88 先卖、≤ −60 先买（逆着做），以及反过来（顺着做）。
B. 同样的方法在 5 分钟K上重训：日线量价 v2 的 59 个特征（在 5 分钟K上算）+ 日内位置（几点、今天涨跌、离均价线、开盘跳空、带宽），
   标签 = 按日内做T规则，这根K线收盘时开正T 比开反T 多赚多少：下一根开盘成交，止盈 1 个带宽（限价，碰到就按止盈价）、
   止损同线上（max(1%, 带宽 × 1.5)，同一根里两个都碰到按止损算）、14:50 收盘还原。LightGBM，前半年最后一个月早停。
交易：9:45–14:30，分数过阈值就开（上阈值先卖、下阈值先买），按同样规则出场，平仓后才能开下一轮，一天最多两轮。
对照：同一天、同方向、随机时点开仓（看“挑时点”有没有用），重复 3 次取平均。成本按万一（每轮 0.13%）为主。

后台低优先级跑（nice 19、单线程），不影响盘中：python -m app.tresearch7
"""
import json
import logging
import os
import sys
import time

import numpy as np
import pandas as pd

from . import intraday, market

log = logging.getLogger("tsignal.tresearch7")
COSTS = {"0.10%": 0.0010, "0.13%（万一）": 0.0013, "0.17%": 0.0017}
ROUNDS = 2


SRC = "b5"


def _paths(src=None):
    from . import bsdata
    src = src or SRC
    d = bsdata.folder()
    sfx = "" if src == "b5" else "_" + src
    return d / f"tresearch7{sfx}.json", d / f"tresearch7{sfx}_state.json"


def _state(**kw):
    _, sp = _paths()
    st = {}
    if sp.exists():
        try:
            st = json.loads(sp.read_text())
        except Exception:      # noqa: BLE001
            st = {}
    st.update(kw)
    sp.write_text(json.dumps(st, ensure_ascii=False))
    return st


def _clean(x):
    """NaN / inf 换成 None（JSON 里不能有 NaN）。"""
    if isinstance(x, dict):
        return {k: _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    if isinstance(x, (float, np.floating)):
        return float(x) if np.isfinite(x) else None
    if isinstance(x, np.integer):
        return int(x)
    return x


def outcome(o, h, l, c, m, end, side, tp, sl):
    """第 m 根收盘发信号、m+1 开盘成交；返回 (收益, 出场那根的下标)。side 1 = 先买（反T），−1 = 先卖（正T）。"""
    p0 = o[m + 1]
    for j in range(m + 1, end + 1):
        if side == 1:
            if l[j] <= p0 * (1 - sl):
                return -sl, j
            if h[j] >= p0 * (1 + tp):
                return tp, j
        else:
            if h[j] >= p0 * (1 + sl):
                return -sl, j
            if l[j] <= p0 * (1 - tp):
                return tp, j
        if j == end:
            return (c[j] / p0 - 1) * side, j
    return 0.0, end


def stock(s, src="b5", with_a=True):
    """一只股票：特征表 + 每根K线的标签和日内信息（数据不够返回 None）。"""
    from indicators import core
    from . import bsdata
    R = intraday.RULES
    bars = bsdata.load(s, src)
    if len(bars) < 1500:
        return None
    df = pd.DataFrame({"date": [b["dt"] for b in bars], "open": [b["open"] for b in bars], "high": [b["high"] for b in bars],
                       "low": [b["low"] for b in bars], "close": [b["close"] for b in bars],
                       "amount": [b["close"] * (b["vol"] or 0) for b in bars]})
    g = core.base_features(df)
    Fm = core.ml_features(g).astype(np.float32)
    score_a = core.score_composite_v2(g) if with_a else None
    o, h, l, c = (g[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    v = (g["amount"] / g["close"].replace(0, np.nan)).fillna(0).to_numpy(float)
    dts = g["date"].astype(str).to_numpy()
    days = {}
    for i, d in enumerate(dts):
        days.setdefault(d[:10], []).append(i)
    ds = sorted(days)
    n = len(g)
    tod = np.full(n, np.nan, np.float32); dayret = np.full(n, np.nan, np.float32); vwd = np.full(n, np.nan, np.float32)
    gap = np.full(n, np.nan, np.float32); bandv = np.full(n, np.nan, np.float32)
    ys = np.full(n, np.nan); rs_ = np.full(n, np.nan); rb_ = np.full(n, np.nan); js_ = np.full(n, -1, int); jb_ = np.full(n, -1, int)
    day_of = np.empty(n, dtype=object); ok = np.zeros(n, bool); endix = np.full(n, -1, int)
    tp_ = np.full(n, np.nan); sl_ = np.full(n, np.nan)
    for k, d in enumerate(ds):
        ids = days[d]
        if k < 6 or len(ids) < 40:
            continue
        prev = [[{"high": h[i], "low": l[i]} for i in days[x]] for x in ds[k - 5:k]]
        band, _ = intraday.band_of(prev)
        tp, sl = band, max(R["stop_min"], band * R["stop_band"])
        pc = c[days[ds[k - 1]][-1]]
        times = [dts[i][11:16] for i in ids]
        end = next((m for m, t in enumerate(times) if t >= R["force"]), len(ids) - 1)
        cp = cv = 0.0
        for m, i in enumerate(ids):
            cp += c[i] * v[i]; cv += v[i]
            vw = cp / cv if cv else c[i]
            tod[i] = m / 48; dayret[i] = (c[i] / pc - 1) / band; vwd[i] = (c[i] / vw - 1) / band
            gap[i] = (o[ids[0]] / pc - 1) / band; bandv[i] = band; day_of[i] = d; endix[i] = ids[end]
            tp_[i], sl_[i] = tp, sl
            if m < end and "09:35" <= times[m] <= R["last_open"]:
                a, ja = outcome(o, h, l, c, i, ids[end], 1, tp, sl)
                b, jb = outcome(o, h, l, c, i, ids[end], -1, tp, sl)
                rb_[i], jb_[i], rs_[i], js_[i] = a, ja, b, jb
                ys[i] = b - a
                ok[i] = "09:45" <= times[m] <= R["last_open"]
    Fm["tod"] = tod; Fm["dayret"] = dayret; Fm["vwd"] = vwd; Fm["gap_d"] = gap; Fm["band"] = bandv
    return {"symbol": s, "F": Fm, "y": ys, "rs": rs_, "rb": rb_, "js": js_, "jb": jb_, "day": day_of, "ok": ok,
                "end": endix, "score_a": score_a, "o": o, "c": c, "times": np.array([x[11:16] for x in dts])}


def build():
    """每只股票：特征表 + 每根K线的标签和日内信息。"""
    from . import bsdata
    out = []
    for s in bsdata.symbols():
        st = stock(s)
        if st is not None:
            out.append(st)
    return out


def simulate(S, score, th_hi, th_lo, flip, days_sel, rng=None, rand_like=None):
    """按分数开仓（或随机时点对照）；返回 [(day, 收益)] 和 {(symbol, day): [方向...]}。"""
    res, sides_used = [], {}
    for k, st in enumerate(S):
        sc = score[k]
        cur_day, pos_until, rounds = None, -1, 0
        if rand_like is not None:
            # 同一天、同方向、随机时点
            for (sym, d), sides in rand_like.items():
                if sym != st["symbol"]:
                    continue
                cand = np.flatnonzero((st["day"] == d) & st["ok"])
                if len(cand) == 0:
                    continue
                t0 = -1
                for sd in sides:
                    cc = cand[cand > t0]
                    if len(cc) == 0:
                        break
                    i = int(rng.choice(cc))
                    r = st["rb"][i] if sd == 1 else st["rs"][i]
                    res.append((d, float(r)))
                    t0 = st["jb"][i] if sd == 1 else st["js"][i]
            continue
        for i in np.flatnonzero(st["ok"]):
            d = st["day"][i]
            if d not in days_sel:
                continue
            if d != cur_day:
                cur_day, rounds, pos_until = d, 0, -1
            if i <= pos_until or rounds >= ROUNDS:
                continue
            v = sc[i]
            if not (v == v):
                continue
            side = 0
            if v >= th_hi:
                side = 1 if flip else -1
            elif v <= th_lo:
                side = -1 if flip else 1
            if side:
                r = st["rb"][i] if side == 1 else st["rs"][i]
                if r != r:
                    continue
                res.append((d, float(r)))
                sides_used.setdefault((st["symbol"], d), []).append(side)
                pos_until = st["jb"][i] if side == 1 else st["js"][i]
                rounds += 1
    return res, sides_used


def stats(rs, cost):
    n = len(rs)
    if not n:
        return {"rounds": 0}
    by_m = {}
    for d, p in rs:
        by_m.setdefault(d[:7], []).append(p - cost)
    g = sum(p for _, p in rs) / n
    return {"rounds": n, "gross": g, "net": g - cost, "win": sum(1 for _, p in rs if p - cost > 0) / n,
            "months_pos": sum(1 for v in by_m.values() if sum(v) > 0), "months": len(by_m)}


def evaluate(S, score, th_hi, th_lo, flip, days_sel, ndays_stock):
    rs, used = simulate(S, score, th_hi, th_lo, flip, days_sel)
    rng = np.random.default_rng(7)
    rand = []
    for _ in range(3):
        rr, _ = simulate(S, score, th_hi, th_lo, flip, days_sel, rng=rng, rand_like=used)
        rand.append(sum(p for _, p in rr) / len(rr) if rr else 0.0)
    out = {"per_stock_day": len(rs) / max(1, ndays_stock), "rand_gross": float(np.mean(rand))}
    for name, cost in COSTS.items():
        out[name] = stats(rs, cost)
    out["vs_rand"] = (out["0.13%（万一）"].get("gross", 0) - out["rand_gross"]) if rs else None
    sides = [s for v in used.values() for s in v]
    out["share_sell_first"] = sum(1 for s in sides if s == -1) / len(sides) if sides else None
    return out


def run():
    import lightgbm as lgb
    _state(running=True, msg="准备数据", started=market.now().isoformat(timespec="seconds"), finished=None, pid=os.getpid())
    t0 = time.time()
    try:
        S = build()
        alld = sorted({d for st in S for d in st["day"][st["ok"]]})
        split = alld[len(alld) // 2]
        es_from = alld[max(0, len(alld) // 2 - 21)]
        train_days = {d for d in alld if d < es_from}; es_days = {d for d in alld if es_from <= d < split}
        test_days = {d for d in alld if d >= split}
        _state(msg=f"数据 {len(S)} 只，{time.time() - t0:.0f} 秒；训练模型")
        feats = list(S[0]["F"].columns)

        def rows(dset, step=1):
            X, Y = [], []
            for st in S:
                m = st["ok"] & np.isin(st["day"], list(dset)) & ~np.isnan(st["y"])
                idx = np.flatnonzero(m)[::step]
                X.append(st["F"].iloc[idx]); Y.append(st["y"][idx])
            return pd.concat(X, ignore_index=True), np.concatenate(Y)

        Xtr, ytr = rows(train_days, 2)
        Xes, yes = rows(es_days)
        params = dict(objective="huber", alpha=0.01, learning_rate=0.03, num_leaves=31, min_data_in_leaf=500, feature_fraction=0.7,
                      bagging_fraction=0.7, bagging_freq=1, lambda_l2=10.0, verbose=-1, num_threads=1, seed=3)
        bst = lgb.train(params, lgb.Dataset(Xtr, np.clip(ytr, -0.05, 0.05)), 2000,
                        valid_sets=[lgb.Dataset(Xes, np.clip(yes, -0.05, 0.05))], callbacks=[lgb.early_stopping(100, verbose=False)])
        ptr = bst.predict(Xtr, num_iteration=bst.best_iteration)
        from scipy.stats import spearmanr
        ic_es = float(spearmanr(bst.predict(Xes, num_iteration=bst.best_iteration), yes).correlation)
        del Xtr, Xes
        q = np.quantile(ptr, np.linspace(0, 1, 201))
        imp = sorted(zip(bst.feature_importance("gain"), feats), reverse=True)[:12]
        _state(msg=f"模型 {bst.best_iteration} 棵树；检验")
        score_b = []
        ic_te_x, ic_te_y = [], []
        for st in S:
            p = bst.predict(st["F"], num_iteration=bst.best_iteration)
            sb = np.interp(p, q, np.linspace(-100, 100, len(q)))     # 正 = 先卖更好
            score_b.append(sb)
            m = st["ok"] & np.isin(st["day"], list(test_days)) & ~np.isnan(st["y"])
            ic_te_x.append(p[m]); ic_te_y.append(st["y"][m])
        ic_te = float(spearmanr(np.concatenate(ic_te_x), np.concatenate(ic_te_y)).correlation)
        nd = {"train": sum(int(len(set(st["day"][st["ok"]]) & (train_days | es_days))) for st in S),
              "test": sum(int(len(set(st["day"][st["ok"]]) & test_days)) for st in S)}
        res = {"meta": {"symbols": len(S), "split": split, "early_stop_from": es_from, "trees": bst.best_iteration,
                        "ic_earlystop": ic_es, "ic_test": ic_te, "top_features": [n for _, n in imp], "stock_days": nd,
                        "at": market.now().isoformat(timespec="seconds"), "seconds": round(time.time() - t0)},
               "results": []}
        score_a = [st["score_a"] for st in S]
        trd = train_days | es_days
        for name, sc, hi, lo, flip in (("A 日线量价 v2 原样 · 逆着做（≥ 88 先卖、≤ −60 先买）", score_a, 88, -60, False),
                                       ("A 日线量价 v2 原样 · 顺着做", score_a, 88, -60, True)):
            res["results"].append({"name": name, "train": evaluate(S, sc, hi, lo, flip, trd, nd["train"]),
                                   "test": evaluate(S, sc, hi, lo, flip, test_days, nd["test"])})
        for pct in (1, 2, 5, 10):
            hi = float(np.interp(100 - pct, np.linspace(0, 100, 201), np.linspace(-100, 100, 201)))
            name = f"B 5 分钟重训 · 分数最高 / 最低 {pct}% 才做"
            res["results"].append({"name": name, "threshold": [hi, -hi],
                                   "train": evaluate(S, score_b, hi, -hi, False, trd, nd["train"]),
                                   "test": evaluate(S, score_b, hi, -hi, False, test_days, nd["test"])})
            _state(msg=f"检验 {name}")
        p1, _ = _paths()
        p1.write_text(json.dumps(_clean(res), ensure_ascii=False))
        _state(running=False, msg="完成", finished=market.now().isoformat(timespec="seconds"))
    except Exception as e:      # noqa: BLE001
        log.exception("tresearch7 失败")
        _state(running=False, msg=f"失败：{type(e).__name__} {e}"[:300], finished=market.now().isoformat(timespec="seconds"))


def run_multi(src="b5h"):
    """多年数据版 B（2026-12-23）：最后约一年（242 个交易日）检验，之前 42 个交易日早停，再之前训练；规则同 run() 的 B。
    数据大，分两遍：第一遍只留训练（每 4 根取 1 根）和早停样本，训练完；第二遍逐只重算特征、只对检验期打分并模拟交易。"""
    import lightgbm as lgb
    from scipy.stats import spearmanr
    from . import bsdata
    global SRC
    SRC = src
    _state(running=True, msg="准备数据", started=market.now().isoformat(timespec="seconds"), finished=None, pid=os.getpid())
    t0 = time.time()
    try:
        syms = bsdata.symbols()
        ref = max(syms, key=lambda x: (bsdata.folder(src) / f"{x}.parquet").stat().st_size if (bsdata.folder(src) / f"{x}.parquet").exists() else 0)
        alld = sorted({b["dt"][:10] for b in bsdata.load(ref, src)})
        split, es_from = alld[-242], alld[-242 - 42]
        Xs, Ys, Xe, Ye = [], [], [], []
        feats = None
        for n, s in enumerate(syms):
            st = stock(s, src, with_a=False)
            if st is None:
                continue
            feats = feats or list(st["F"].columns)
            good = st["ok"] & ~np.isnan(st["y"])
            d = st["day"]
            itr = np.flatnonzero(good & np.array([x is not None and x < es_from for x in d]))[::4]
            ies = np.flatnonzero(good & np.array([x is not None and es_from <= x < split for x in d]))[::2]
            Xs.append(st["F"].iloc[itr].to_numpy(np.float32)); Ys.append(st["y"][itr])
            Xe.append(st["F"].iloc[ies].to_numpy(np.float32)); Ye.append(st["y"][ies])
            if n % 10 == 0:
                _state(msg=f"第一遍 {n}/{len(syms)}")
        Xtr, ytr = np.concatenate(Xs), np.concatenate(Ys); Xes, yes = np.concatenate(Xe), np.concatenate(Ye)
        del Xs, Xe
        _state(msg=f"训练（{len(ytr)} 行）")
        params = dict(objective="huber", alpha=0.01, learning_rate=0.03, num_leaves=31, min_data_in_leaf=1000, feature_fraction=0.7,
                      bagging_fraction=0.7, bagging_freq=1, lambda_l2=10.0, verbose=-1, num_threads=1, seed=3)
        bst = lgb.train(params, lgb.Dataset(Xtr, np.clip(ytr, -0.05, 0.05), feature_name=feats), 3000,
                        valid_sets=[lgb.Dataset(Xes, np.clip(yes, -0.05, 0.05), feature_name=feats)],
                        callbacks=[lgb.early_stopping(150, verbose=False)])
        q = np.quantile(bst.predict(Xtr, num_iteration=bst.best_iteration), np.linspace(0, 1, 201))
        ic_es = float(spearmanr(bst.predict(Xes, num_iteration=bst.best_iteration), yes).correlation)
        del Xtr, Xes
        S, px, py = [], [], []
        for n, s in enumerate(syms):
            st = stock(s, src, with_a=False)
            if st is None:
                continue
            d = st["day"]
            idx = np.flatnonzero(np.array([x is not None and x >= split for x in d]))
            if not len(idx):
                continue
            a = int(idx[0])
            p = bst.predict(st["F"].iloc[a:].to_numpy(np.float32), num_iteration=bst.best_iteration)
            sl = slice(a, None)
            S.append({"symbol": s, "y": st["y"][sl], "rs": st["rs"][sl], "rb": st["rb"][sl], "js": st["js"][sl] - a, "jb": st["jb"][sl] - a,
                      "day": d[sl], "ok": st["ok"][sl], "score": np.interp(p, q, np.linspace(-100, 100, len(q)))})
            m = st["ok"][sl] & ~np.isnan(st["y"][sl])
            px.append(p[m]); py.append(st["y"][sl][m])
            if n % 10 == 0:
                _state(msg=f"第二遍 {n}/{len(syms)}")
        ic_te = float(spearmanr(np.concatenate(px), np.concatenate(py)).correlation)
        test_days = {x for st in S for x in st["day"][st["ok"]]}
        nd = sum(len(set(st["day"][st["ok"]])) for st in S)
        imp = sorted(zip(bst.feature_importance("gain"), feats), reverse=True)[:12]
        res = {"meta": {"src": src, "symbols": len(S), "first_day": alld[0], "split": split, "early_stop_from": es_from,
                        "train_rows": int(len(ytr)), "trees": bst.best_iteration, "ic_earlystop": ic_es, "ic_test": ic_te,
                        "top_features": [n for _, n in imp], "test_stock_days": nd, "seconds": round(time.time() - t0),
                        "at": market.now().isoformat(timespec="seconds")}, "results": []}
        sc = [st["score"] for st in S]
        for pct in (1, 2, 5, 10):
            hi = float(np.interp(100 - pct, np.linspace(0, 100, 201), np.linspace(-100, 100, 201)))
            res["results"].append({"name": f"B 多年数据重训 · 分数最高 / 最低 {pct}% 才做", "threshold": [hi, -hi],
                                   "test": evaluate(S, sc, hi, -hi, False, test_days, nd)})
        p1, _ = _paths()
        p1.write_text(json.dumps(_clean(res), ensure_ascii=False))
        _state(running=False, msg="完成", finished=market.now().isoformat(timespec="seconds"))
    except Exception as e:      # noqa: BLE001
        log.exception("tresearch7 多年失败")
        _state(running=False, msg=f"失败：{type(e).__name__} {e}"[:300], finished=market.now().isoformat(timespec="seconds"))


def start(src="b5"):
    """低优先级子进程跑（nice 19），不占用网页进程。src=b5h 用多年数据（run_multi）。"""
    import subprocess
    global SRC
    SRC = src
    st = status(src)["state"]
    if st.get("running") and st.get("pid"):
        try:
            os.kill(st["pid"], 0)
            return {"ok": False, "msg": "已经在跑了"}
        except OSError:
            pass
    _state(running=True, msg="启动", pid=None)
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    p = subprocess.Popen(["nice", "-n", "19", sys.executable, "-m", "app.tresearch7", src], cwd=root,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    _state(pid=p.pid)
    return {"ok": True, "msg": f"开始（低优先级后台进程 {p.pid}，大约 10 分钟）"}


def status(src="b5"):
    p1, sp = _paths(src)
    st = json.loads(sp.read_text()) if sp.exists() else {}
    return {"state": st, "result": json.loads(p1.read_text()) if p1.exists() else None}


if __name__ == "__main__":
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    SRC = sys.argv[1] if len(sys.argv) > 1 else "b5"
    run() if SRC == "b5" else run_multi(SRC)
