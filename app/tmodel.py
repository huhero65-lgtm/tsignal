"""盘中高抛低吸评分模型（2026-12-22，用户：开发一个盘中高抛低吸的评分模型，系统每 5 分钟判断一次）。

每根走完的 5 分钟K算一组特征（只用这一刻以前的数据），模型（LightGBM）学“接下来 60 分钟涨跌多少”：
预测会跌得多 → 高抛分高；预测会涨得多 → 低吸分高。
数据：BaoStock 一年 5 分钟线（data/b5）。前半年训练（最后 20 个交易日做验证、早停），后半年检验：
  - 分数和之后 60 分钟涨跌的相关性（IC）、按分数分十档看后面涨跌；
  - 交易检验：分数到阈值（按前半年预测值的分位定）就高抛 / 低吸，60 分钟后（最晚 14:50）还原，每只每天最多两次，扣你的成本（佣金万一 + 滑点）。
结果存 data/b5/tmodel.json，模型存 data/b5/tmodel.txt。
"""
import json
import logging
import math
import threading

from . import intraday, market

log = logging.getLogger("tsignal.tmodel")
state = {"running": False, "msg": "", "started": None, "finished": None}
H = 12            # 60 分钟 = 12 根 5 分钟K

FEATURES = [
    "dev_b", "r1_b", "r3_b", "r6_b", "r12_b", "day_b", "gap_b", "pos_rng", "hi_b", "lo_b",
    "vol_med", "push_med", "vol_trend", "macd_b", "dif_slope_b", "k", "d", "j", "kd",
    "top_fx", "bot_fx", "up_shadow", "lo_shadow", "top_score", "bot_score",
    "tmin", "mkt", "mkt6", "rel", "pace", "prev_ret_b", "ma20_dist", "band", "amp",
]


def day_features(hist_bars, day, ctx, mkt=None):
    """某一天每根 5 分钟K的特征。hist_bars = 含前几天的 5 分钟K（指标先跑稳）；ctx = 日线背景（prev_close、ma20、avg_amt）；
    mkt = {"HH:MM": 大盘相对昨收涨跌}。返回 [(j, t, close, [特征…])]。"""
    sc = intraday.score_bars(hist_bars, day)
    tb, bars, band, amp = sc["day_bars"], sc["bars"], sc["band"], sc["amp"] or 0
    if not bars or not band:
        return []
    idx = [i for i, b in enumerate(hist_bars) if b["dt"][:10] == day]
    closes = [b["close"] for b in hist_bars]
    dif, dea, mh = intraday.macd(closes)
    K, D, J = intraday.kdj(hist_bars)
    pc = ctx.get("prev_close") or tb[0]["open"]
    ma20, avg_amt = ctx.get("ma20"), ctx.get("avg_amt")
    prev2 = ctx.get("prev2_close")
    out, cum, hi, lo = [], 0.0, -1e18, 1e18
    mkt = mkt or {}
    for x in bars:
        j, t, c = x["j"], x["t"], x["close"]
        b, i = tb[j], idx[j]
        cum += c * (b["vol"] or 0)
        hi, lo = max(hi, b["high"]), min(lo, b["low"])
        vols = sorted((y["vol"] or 0) for y in tb[1:j + 1]) or [b["vol"] or 0]
        med = vols[len(vols) // 2] or 1
        p3 = sum((y["vol"] or 0) for y in tb[max(0, j - 2):j + 1]) / min(3, j + 1)
        prev6 = [y["vol"] or 0 for y in tb[max(0, j - 8):max(0, j - 2)]]
        vt = p3 / (sum(prev6) / len(prev6)) if prev6 and sum(prev6) else 1.0
        r = lambda n: (c / tb[max(0, j - n)]["close"] - 1) / band      # noqa: E731
        rng = (b["high"] - b["low"]) or 1e-9
        a0, a1 = (tb[j - 2], tb[j - 1]) if j >= 2 else (None, None)
        top_fx = bool(a0 and a1["high"] > a0["high"] and a1["high"] > b["high"] and a1["low"] > a0["low"] and a1["low"] > b["low"])
        bot_fx = bool(a0 and a1["low"] < a0["low"] and a1["low"] < b["low"] and a1["high"] < a0["high"] and a1["high"] < b["high"])
        hh, mm = int(t[:2]), int(t[3:5])
        tmin = (hh * 60 + mm) - (9 * 60 + 30) - (90 if hh >= 13 else 0)
        m_now = mkt.get(t)
        times = [y["t"] for y in bars]
        m_prev = mkt.get(times[max(0, j - 6)])
        day_r = c / pc - 1 if pc else 0
        f = [
            x["dev"] / band, r(1), r(3), r(6), r(12), day_r / band, (tb[0]["open"] / pc - 1) / band if pc else 0,
            (c - lo) / (hi - lo) if hi > lo else 0.5, (hi / c - 1) / band, (c / lo - 1) / band,
            (b["vol"] or 0) / med, p3 / med, vt, mh[i] / c / band, (dif[i] - dif[i - 3]) / c / band if i >= 3 else 0,
            K[i], D[i], J[i], K[i] - D[i], float(top_fx), float(bot_fx),
            (b["high"] - max(c, b["open"])) / rng, (min(c, b["open"]) - b["low"]) / rng, x["top"], x["bot"],
            tmin, m_now if m_now is not None else math.nan, (m_now - m_prev) if (m_now is not None and m_prev is not None) else math.nan,
            (day_r - m_now) if m_now is not None else math.nan,
            cum / (avg_amt * intraday._frac(t)) if avg_amt else math.nan,
            ((pc / prev2 - 1) / band) if prev2 else math.nan, (pc / ma20 - 1) if ma20 else math.nan, band, amp,
        ]
        out.append((j, t, c, f))
    return out


def ctx_of(days, ds, k):
    ctx = intraday.ctx_from_days(days, ds[k])
    if k >= 2:
        ctx["prev2_close"] = days[ds[k - 2]][-1]["close"]
    return ctx


def _proxy_by_day(proxy):
    out = {}
    for (d, t), v in proxy.items():
        out.setdefault(d, {})[t] = v
    return out


VERSIONS = {
    "v1": {"target": "abs", "drop": [], "params": {}},
    # v2：学“比大盘多涨 / 多跌多少”（去掉大盘本身的涨跌这一大块噪音），不让模型用大盘点位、缺口、昨天涨跌这些整天一样的东西记日子；更强的正则
    "v2": {"target": "excess", "drop": ["mkt", "gap_b", "prev_ret_b", "ma20_dist", "band", "amp"],
           "params": {"num_leaves": 15, "min_data_in_leaf": 2000, "feature_fraction": 0.6, "lambda_l2": 10.0}},
}


def run(version="v1"):
    import numpy as np
    import lightgbm as lgb
    from . import bsdata, tresearch
    V = VERSIONS[version]
    state.update(running=True, msg="算大盘", started=market.now().isoformat(timespec="seconds"), finished=None, version=version)
    try:
        syms = bsdata.symbols()
        proxy = tresearch.market_proxy(syms)
        pbd = _proxy_by_day(proxy)
        state["msg"] = "算特征"
        X, Y, M, YX = build_fast(syms, pbd)
        keep = [n for n, f in enumerate(FEATURES) if f not in V["drop"]]
        names = [FEATURES[n] for n in keep]
        X = X[:, keep]
        T = YX if V["target"] == "excess" else Y
        days = sorted({m[1] for m in M})
        split = days[len(days) // 2]
        half = len(days) // 2
        val_from = days[half - min(20, max(3, half // 5))]      # 训练段最后 20 个交易日（数据少时按比例）做验证、早停
        dd = np.array([m[1] for m in M])
        tr, va, te = (dd < val_from), (dd >= val_from) & (dd < split), dd >= split
        state["msg"] = f"训练（{int(tr.sum())} 行）"
        params = {"objective": "huber", "alpha": 0.02, "learning_rate": 0.05, "num_leaves": 31, "min_data_in_leaf": 300,
                  "feature_fraction": 0.8, "bagging_fraction": 0.8, "bagging_freq": 1, "lambda_l2": 1.0, "verbose": -1, "num_threads": 2}
        params.update(V["params"])
        dtr = lgb.Dataset(X[tr], T[tr], feature_name=names, free_raw_data=True)
        dva = lgb.Dataset(X[va], T[va], reference=dtr)
        bst = lgb.train(params, dtr, 1500, valid_sets=[dva], callbacks=[lgb.early_stopping(50, verbose=False)])
        p = bst.predict(X, num_iteration=bst.best_iteration)
        suffix = "" if version == "v1" else f"_{version}"
        bst.save_model(str(bsdata.folder() / f"tmodel{suffix}.txt"), num_iteration=bst.best_iteration)
        res = evaluate(p, Y, M, tr | va, te, split)
        if V["target"] == "excess":
            res["ic_test_excess"] = evaluate(p, YX, M, tr | va, te, split)["ic_test"]
        imp = sorted(zip(names, bst.feature_importance("gain").tolist()), key=lambda z: -z[1])
        res["meta"] = {"symbols": len(syms), "rows": len(M), "train_rows": int((tr | va).sum()), "test_rows": int(te.sum()),
                       "split": split, "rounds": bst.best_iteration, "at": market.now().isoformat(timespec="seconds"),
                       "version": version, "features": names, "target": V["target"]}
        res["importance"] = [{"f": f, "gain": g} for f, g in imp[:20]]
        (bsdata.folder() / f"tmodel{suffix}.json").write_text(json.dumps(res, ensure_ascii=False))
        state["msg"] = "完成"
    except Exception as e:      # noqa: BLE001
        log.exception("评分模型失败")
        state["msg"] = f"失败：{type(e).__name__} {e}"[:200]
    finally:
        state.update(running=False, finished=market.now().isoformat(timespec="seconds"))


def build_fast(symbols, proxy_by_day, every_train=1):
    """特征表（proxy_by_day = {day: {t: v}}）。返回 X, Y（之后 60 分钟涨跌）, M, YX（减掉同期大盘涨跌的超额）。"""
    import numpy as np
    from . import bsdata
    X, Y, M, YX = [], [], [], []
    for s in symbols:
        days = intraday.split_days(bsdata.load(s))
        ds = sorted(days)
        for k, d in enumerate(ds):
            if k < 2 or len(days[d]) < 40:
                continue
            hist = [b for x in ds[max(0, k - 6):k + 1] for b in days[x]]
            try:
                rows = day_features(hist, d, ctx_of(days, ds, k), proxy_by_day.get(d, {}))
            except Exception as e:      # noqa: BLE001
                log.info("特征 %s %s：%s", s, d, e)
                continue
            if not rows:
                continue
            cl = [r[2] for r in rows]
            ts = [r[1] for r in rows]
            end = next((n for n, t in enumerate(ts) if t >= intraday.RULES["force"]), len(ts) - 1)
            mk = proxy_by_day.get(d, {})
            for j, t, c, f in rows:
                if j < 3 or t >= intraday.RULES["last_open"] or j >= end:
                    continue
                e = min(j + H, end)
                X.append(f)
                y = cl[e] / c - 1
                Y.append(y)
                m0, m1 = mk.get(t), mk.get(ts[e])
                YX.append(y - (m1 - m0) if (m0 is not None and m1 is not None) else y)
                M.append((s, d, j, t, c, cl[end], cl[e]))
    return np.asarray(X, dtype=np.float32), np.asarray(Y, dtype=np.float32), M, np.asarray(YX, dtype=np.float32)


def evaluate(p, Y, M, train_mask, test_mask, split):
    """IC、十档、交易检验（阈值按训练段预测值分位）。"""
    import numpy as np
    out = {}

    def ic(mask):
        a, b = p[mask], Y[mask]
        if len(a) < 100:
            return None
        ra, rb = a.argsort().argsort(), b.argsort().argsort()
        return {"ic": float(np.corrcoef(a, b)[0, 1]), "rank_ic": float(np.corrcoef(ra, rb)[0, 1])}
    out["ic_train"], out["ic_test"] = ic(train_mask), ic(test_mask)
    pt = p[test_mask]
    yt = Y[test_mask]
    qs = np.quantile(pt, np.linspace(0, 1, 11))
    dec = []
    for q in range(10):
        m = (pt >= qs[q]) & (pt <= qs[q + 1])
        dec.append({"decile": q + 1, "pred": float(pt[m].mean()), "y60": float(yt[m].mean()), "n": int(m.sum())})
    out["deciles_test"] = dec
    ptr = p[train_mask]
    trades = {}
    for qn in (0.01, 0.02, 0.05):
        lo_t, hi_t = float(np.quantile(ptr, qn)), float(np.quantile(ptr, 1 - qn))
        for part, mask in (("train", train_mask), ("test", test_mask)):
            rs = _trade(p, M, mask, lo_t, hi_t)
            trades.setdefault(f"前后各 {int(qn * 100)}%", {})[part] = {c: _st(rs, c) for c in (0.001, 0.0013, 0.0017)}
            trades[f"前后各 {int(qn * 100)}%"]["thresholds"] = [lo_t, hi_t]
    out["trades"] = trades
    out["pred_quantiles"] = [float(x) for x in np.quantile(ptr, np.linspace(0, 1, 101))]     # 实时打分换算成百分位用
    return out


def _trade(p, M, mask, lo_t, hi_t, max_per_day=2):
    """分数 ≤ lo_t 高抛、≥ hi_t 低吸；60 分钟后（最晚 14:50）还原；每只每天最多两次、不重叠。返回 [(day, 收益)]。"""
    rs, busy, count = [], {}, {}
    for n, m in enumerate(M):
        if not mask[n]:
            continue
        s, d, j, t, c, cf, ce = m
        key = (s, d)
        if t < "09:45" or count.get(key, 0) >= max_per_day or j < busy.get(key, -1):
            continue
        if p[n] <= lo_t:
            g = c / ce - 1
        elif p[n] >= hi_t:
            g = ce / c - 1
        else:
            continue
        rs.append((d, g))
        count[key] = count.get(key, 0) + 1
        busy[key] = j + H
    return rs


def _st(rs, cost):
    n = len(rs)
    if not n:
        return {"rounds": 0}
    by_m = {}
    for d, g in rs:
        by_m.setdefault(d[:7], []).append(g - cost)
    return {"rounds": n, "win_rate": sum(1 for _, g in rs if g > cost) / n, "avg_round": sum(g for _, g in rs) / n - cost,
            "months_pos": sum(1 for v in by_m.values() if sum(v) > 0), "months": len(by_m)}


def start(version="v1"):
    if state["running"]:
        return {"ok": False, "msg": "已经在跑了"}
    if version not in VERSIONS:
        return {"ok": False, "msg": "没有这个版本"}
    threading.Thread(target=run, args=(version,), daemon=True).start()
    return {"ok": True, "msg": "开始（算特征 + 训练，大约 10 分钟）"}


def result(version="v1"):
    from . import bsdata
    p = bsdata.folder() / ("tmodel.json" if version == "v1" else f"tmodel_{version}.json")
    return {"state": state, "result": json.loads(p.read_text()) if p.exists() else None}
