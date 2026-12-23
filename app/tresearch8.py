"""每天先判断“今天先买还是先卖”，固定时间开仓（2026-12-23 用户同意测；tresearch7 里看完结果才发现的线索，这里事先定好规则再测一次）。

事先定好、跑之前写下的规则（跑完不改）：
- 数据：data/b5 一年 5 分钟K（125 只），按交易日对半：前半年训练（最后约一个月早停），后半年检验。
- 判断时点：主 = 10:00 那根 5 分钟K走完；备 = 10:30（两个都报，结论看 10:00）。
- 标签：那根K线收盘时开正T 的收益 − 开反T 的收益；下一根开盘成交，止盈 1 个带宽、止损 max(1%, 1.5 个带宽)，14:50 收盘还原（同 tresearch7）。
- 特征（都是判断时点已知的）：5 分钟K上的 59 个量价特征（同量价 v2）；今天：开盘跳空、开盘到现在涨跌、头 30 / 60 分钟振幅、
  现价在今天高低点的位置、离今天均价线、量能节奏、最近 3 根涨跌；昨天：涨跌、收盘在昨天高低点的位置、振幅；
  日线：5 日 / 20 日涨跌、20 日区间位置、离 20 日均线；全市场（125 只等权）：今天跳空、开盘到现在涨跌、个股减大盘；带宽。
- 模型：LightGBM（小树、强正则）和岭回归，各自独立。
- 交易：每只每天最多一轮。分数在训练集预测分布最高 X% → 先卖（正T），最低 X% → 先买（反T），X = 10% / 20% / 33% / 50%（50% = 每天都做）。
- 对照：同样那些天随机方向（重复 50 次，给平均和标准差）；所有天无条件先买 / 先卖。
- 成功标准（事先定）：10:00、LightGBM 或岭回归、某个 X 下，后半年**扣万一（0.13%）为正**，且**毛收益比随机方向高出 2 倍标准差以上**，
  且后半年 6 个月里**至少 4 个月**比随机方向好，前半年也为正。达标才在页面上给“今天先买 / 先卖”的明显提示。

后台低优先级跑（nice 19、单线程）：python -m app.tresearch8 [b5 | b5h]
多年数据（b5h，2026-12-23 起）：最后约一年（242 个交易日）检验，之前 42 个交易日早停，再之前全部训练；其余规则和成功标准不变。
"""
import json
import logging
import os
import sys
import time

import numpy as np
import pandas as pd

from . import intraday, market
from .tresearch7 import _clean, outcome

log = logging.getLogger("tsignal.tresearch8")
COST = 0.0013
DECS = ("10:00", "10:30")
XS = (10, 20, 33, 50)


SRC = "b5"


def _paths(src=None):
    from . import bsdata
    src = src or SRC
    d = bsdata.folder()
    sfx = "" if src == "b5" else "_" + src
    return d / f"tresearch8{sfx}.json", d / f"tresearch8{sfx}_state.json"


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


def build():
    from indicators import core
    from . import bsdata
    R = intraday.RULES
    rows = []
    for s in bsdata.symbols():
        bars = bsdata.load(s, SRC)
        if len(bars) < 1500:
            continue
        df = pd.DataFrame({"date": [b["dt"] for b in bars], "open": [b["open"] for b in bars], "high": [b["high"] for b in bars],
                           "low": [b["low"] for b in bars], "close": [b["close"] for b in bars],
                           "amount": [b["close"] * (b["vol"] or 0) for b in bars]})
        g = core.base_features(df)
        Fm = core.ml_features(g).astype(np.float32)
        fcols = list(Fm.columns)
        FM = Fm.to_numpy()
        o, h, l, c = (g[k].to_numpy(float) for k in ("open", "high", "low", "close"))
        v = np.array([b["vol"] or 0 for b in bars], float)
        dts = [b["dt"] for b in bars]
        days = {}
        for i, d in enumerate(dts):
            days.setdefault(d[:10], []).append(i)
        ds = sorted(days)
        D = {d: {"o": o[ids[0]], "h": h[ids].max(), "l": l[ids].min(), "c": c[ids[-1]], "amt": float((c[ids] * v[ids]).sum())}
             for d, ids in ((d, np.array(days[d])) for d in ds)}
        for k, d in enumerate(ds):
            ids = days[d]
            if k < 21 or len(ids) < 40:
                continue
            band, _ = intraday.band_of([[{"high": h[i], "low": l[i]} for i in days[x]] for x in ds[k - 5:k]])
            tp, sl = band, max(R["stop_min"], band * R["stop_band"])
            times = [dts[i][11:16] for i in ids]
            end = ids[next((m for m, t in enumerate(times) if t >= R["force"]), len(ids) - 1)]
            p1, p2 = D[ds[k - 1]], D[ds[k - 2]]
            pc = p1["c"]
            closes20 = np.array([D[x]["c"] for x in ds[k - 20:k]])
            hi20 = max(D[x]["h"] for x in ds[k - 20:k]); lo20 = min(D[x]["l"] for x in ds[k - 20:k])
            avg_amt = np.mean([D[x]["amt"] for x in ds[k - 5:k]])
            for dec in DECS:
                if dec not in times:
                    continue
                m = times.index(dec)
                i = ids[m]
                if i + 1 >= len(o) or i >= end:
                    continue
                rs, _ = outcome(o, h, l, c, i, end, -1, tp, sl)
                rb, _ = outcome(o, h, l, c, i, end, 1, tp, sl)
                sub = ids[:m + 1]
                hi_, lo_ = h[sub].max(), l[sub].min()
                amt = float((c[sub] * v[sub]).sum()); vol = float(v[sub].sum())
                vw = amt / vol if vol else c[i]
                row = dict(zip(fcols, FM[i]))
                row.update(
                    sym=s, day=d, dec=dec, rs=rs, rb=rb, y=rs - rb, band=band,
                    gap=(D[d]["o"] / pc - 1) / band, ropen=(c[i] / D[d]["o"] - 1) / band, rng=(hi_ / lo_ - 1) / band,
                    posr=(c[i] - lo_) / (hi_ - lo_) if hi_ > lo_ else 0.5, vwd_=(c[i] / vw - 1) / band,
                    pace=amt / (avg_amt * intraday._frac(dec)) if avg_amt else 1.0, r3=(c[i] / c[ids[max(0, m - 3)]] - 1) / band,
                    prev_ret=(pc / p2["c"] - 1) / band, prev_clv=(pc - p1["l"]) / (p1["h"] - p1["l"]) if p1["h"] > p1["l"] else 0.5,
                    prev_rng=(p1["h"] / p1["l"] - 1) / band, ret5d=pc / D[ds[k - 6]]["c"] - 1, ret20d=pc / D[ds[k - 21]]["c"] - 1,
                    pos20=(pc - lo20) / (hi20 - lo20) if hi20 > lo20 else 0.5, dev20=pc / closes20.mean() - 1,
                    day_ret_now=(c[i] / pc - 1) / band)
                rows.append(row)
    P = pd.DataFrame(rows)
    grp = P.groupby(["day", "dec"])
    for k in ("gap", "ropen", "day_ret_now"):
        P["mkt_" + k] = grp[k].transform("mean")
    P["rel_ropen"] = P.ropen - P.mkt_ropen
    P["rel_now"] = P.day_ret_now - P.mkt_day_ret_now
    return P


def trade_stats(T, cost=COST):
    """T: DataFrame with day, ret（已按方向）."""
    if not len(T):
        return {"rounds": 0}
    by = T.groupby(T.day.str[:7]).ret
    return {"rounds": int(len(T)), "gross": float(T.ret.mean()), "net": float(T.ret.mean() - cost), "win": float((T.ret > cost).mean()),
            "months_pos": int((by.sum() - by.count() * cost > 0).sum()), "months": int(by.ngroups)}


def evaluate(P, score, lo, hi, rng):
    """score 高 = 先卖。返回 stats、随机方向对照、逐月比随机。"""
    sell = score >= hi; buy = score <= lo
    sel = P[sell | buy].copy()
    sel["side"] = np.where(sell[sell | buy], -1, 1)
    sel["ret"] = np.where(sel.side == -1, sel.rs, sel.rb)
    out = trade_stats(sel)
    if not len(sel):
        return out
    rr = []
    by_m_rand = []
    for _ in range(50):
        side = rng.choice([-1, 1], size=len(sel))
        r = np.where(side == -1, sel.rs, sel.rb)
        rr.append(r.mean())
        by_m_rand.append(pd.Series(r, index=sel.index).groupby(sel.day.str[:7]).mean())
    out["rand_gross"] = float(np.mean(rr)); out["rand_sd"] = float(np.std(rr))
    out["vs_rand"] = out["gross"] - out["rand_gross"]; out["z"] = out["vs_rand"] / out["rand_sd"] if out["rand_sd"] else None
    mm = sel.groupby(sel.day.str[:7]).ret.mean()
    mr = pd.concat(by_m_rand, axis=1).mean(axis=1)
    out["months_beat_rand"] = int((mm > mr).sum())
    out["share_sell_first"] = float((sel.side == -1).mean())
    out["by_month"] = {k: {"gross": float(mm[k]), "rand": float(mr[k]), "n": int((sel.day.str[:7] == k).sum())} for k in mm.index}
    return out


def run():
    import lightgbm as lgb
    from scipy.stats import spearmanr
    _state(running=True, msg="准备数据", started=market.now().isoformat(timespec="seconds"), finished=None, pid=os.getpid())
    t0 = time.time()
    try:
        P = build()
        alld = sorted(P.day.unique())
        if SRC == "b5":
            split = alld[len(alld) // 2]; es_from = alld[max(0, len(alld) // 2 - 21)]
        else:
            split = alld[-242]; es_from = alld[-242 - 42]
        feats = [c for c in P.columns if c not in ("sym", "day", "dec", "rs", "rb", "y")]
        res = {"meta": {"src": SRC, "first_day": alld[0], "rows": int(len(P)), "symbols": int(P.sym.nunique()), "split": split, "early_stop_from": es_from,
                        "days": len(alld), "features": len(feats)}, "baselines": {}, "results": []}
        rng = np.random.default_rng(11)
        for dec in DECS:
            Q = P[P.dec == dec].reset_index(drop=True)
            tr = Q[Q.day < es_from]; es = Q[(Q.day >= es_from) & (Q.day < split)]; te = Q[Q.day >= split]
            for part, X in (("train", Q[Q.day < split]), ("test", te)):
                res["baselines"][f"{dec} {part}"] = {
                    "always_buy_first": trade_stats(X.assign(ret=X.rb)), "always_sell_first": trade_stats(X.assign(ret=X.rs))}
            _state(msg=f"{dec}：训练（{len(tr)} 行）")
            ytr = np.clip(tr.y.to_numpy(), -0.05, 0.05)
            bst = lgb.train(dict(objective="huber", alpha=0.01, learning_rate=0.02, num_leaves=7, min_data_in_leaf=200, feature_fraction=0.6,
                                 bagging_fraction=0.7, bagging_freq=1, lambda_l2=20.0, verbose=-1, num_threads=1, seed=5),
                            lgb.Dataset(tr[feats], ytr), 3000, valid_sets=[lgb.Dataset(es[feats], np.clip(es.y, -0.05, 0.05))],
                            callbacks=[lgb.early_stopping(150, verbose=False)])
            Xt = tr[feats].to_numpy(np.float64)
            mu = np.nanmean(Xt, 0); sd = np.nanstd(Xt, 0); sd[sd == 0] = 1
            Z = np.nan_to_num((Xt - mu) / sd)
            w = np.linalg.solve(Z.T @ Z + 0.2 * len(Z) * np.eye(Z.shape[1]), Z.T @ ytr)
            models = {"LightGBM": lambda X: bst.predict(X[feats], num_iteration=bst.best_iteration),
                      "岭回归": lambda X: np.nan_to_num((X[feats].to_numpy(np.float64) - mu) / sd) @ w}
            for mname, f in models.items():
                ptr = f(tr)
                ic = {"early_stop": float(spearmanr(f(es), es.y).correlation), "test": float(spearmanr(f(te), te.y).correlation)}
                for x in XS:
                    lo, hi = np.percentile(ptr, x), np.percentile(ptr, 100 - x)
                    item = {"dec": dec, "model": mname, "x": x, "ic": ic,
                            "train": evaluate(Q[Q.day < split].reset_index(drop=True), f(Q[Q.day < split].reset_index(drop=True)), lo, hi, rng),
                            "test": evaluate(te.reset_index(drop=True), f(te.reset_index(drop=True)), lo, hi, rng)}
                    t = item["test"]
                    item["pass"] = bool(dec == "10:00" and t.get("rounds", 0) > 0 and t["net"] > 0 and (t.get("z") or 0) >= 2
                                        and t.get("months_beat_rand", 0) >= 4 and item["train"].get("net", -1) > 0)
                    res["results"].append(item)
            if dec == "10:00":
                imp = sorted(zip(bst.feature_importance("gain"), feats), reverse=True)[:15]
                res["meta"]["top_features_10"] = [n for _, n in imp]
                res["meta"]["trees_10"] = bst.best_iteration
        res["meta"]["passed"] = [f'{r["dec"]} {r["model"]} {r["x"]}%' for r in res["results"] if r["pass"]]
        res["meta"]["seconds"] = round(time.time() - t0)
        p1, _ = _paths()
        p1.write_text(json.dumps(_clean(res), ensure_ascii=False))
        _state(running=False, msg="完成", finished=market.now().isoformat(timespec="seconds"))
    except Exception as e:      # noqa: BLE001
        log.exception("tresearch8 失败")
        _state(running=False, msg=f"失败：{type(e).__name__} {e}"[:300], finished=market.now().isoformat(timespec="seconds"))


def start(src="b5"):
    import subprocess
    st = status(src)["state"]
    if st.get("running") and st.get("pid"):
        try:
            os.kill(st["pid"], 0)
            return {"ok": False, "msg": "已经在跑了"}
        except OSError:
            pass
    global SRC
    SRC = src
    _state(running=True, msg="启动", pid=None)
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    p = subprocess.Popen(["nice", "-n", "19", sys.executable, "-m", "app.tresearch8", src], cwd=root,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    _state(pid=p.pid)
    return {"ok": True, "msg": f"开始（低优先级后台进程 {p.pid}，大约 5 分钟）"}


def status(src="b5"):
    p1, sp = _paths(src)
    st = json.loads(sp.read_text()) if sp.exists() else {}
    return {"state": st, "result": json.loads(p1.read_text()) if p1.exists() else None}


if __name__ == "__main__":
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    SRC = sys.argv[1] if len(sys.argv) > 1 else "b5"
    run()
