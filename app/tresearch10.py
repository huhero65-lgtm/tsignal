"""分时做T：顶、底分开分析（2026-12-24 用户：“核心要求就是做出一个最牛的分时做T策略”“顶底你可以分开来分析”）。

先更正 app/tresearch9.py 的两个毛病（那里的“比同一天随便卖好 0.25%”“明显背离 +0.12%”不能用）：
1. 对照偷看：同一天随机时点里有一部分在信号之前，而能出顶背离说明后来又冲到了前高 → 随机的必然亏。
   这里的对照 = 同一天、同一时刻，全部股票都按同方向、同出场规则做一次的平均（不偷看，也扣掉了大盘那一段的影响）。
2. 缩量偷看：V0 的量能窗口用到了信号后 2 根。这里只用信号这根和之前 2 根，对比前高那根和之前 2 根。
另外显著性按“天”聚合（同一天的股票一起涨跌，不能当独立样本）。

跑之前写定的规则：
- 数据 b5h（125 只，2020-01 起 5 分钟K）。2020–2023 训练、2024 验证（选出场方式、阈值、规则），2025-01 以后检验，只看一次。
- 顶 = 先卖后买（正T），底 = 先买后卖（反T），用价格取倒数的镜像走同一套代码，两边各自统计、各自选。
- 信号这根走完、下一根开盘成交，9:45–14:30，每只每天每边最多一次；一字K线不做；14:50 收盘还原。
- 出场三种：E1 止盈 1 带宽 / 止损 max(1%, 1.5 带宽)；E2 止盈 2 带宽 / 同样止损；E3 不止盈，只止损 + 14:50。同一根里止盈止损都碰到按止损。
- 单条规则：touch 碰前高（≥ 前高 × 0.999、隔 ≥ 15 分钟、前高已确认）；其上叠加 macd（DIF < 前高附近最高的 90%）、obv（低于前高附近最高）、
  kdj（前高附近 K ≥ 80、现在低 10 以上）、shrink（近 3 根量 < 前高时 3 根的 0.8 倍）；kdj_x（K ≥ 80 死叉且离高点 1 带宽内）、
  macd_x（MACD 死叉且离高点 1 带宽内）、dev2（高出均价线 2 个带宽）。
- 模型：离当天高点（低点）半个带宽内的每根K线为候选，26 个特征，顶、底各训练一个 LightGBM，学“这一刻开这个方向扣掉同时刻对照后赚多少”。
- 达标：检验期扣万一（0.13%）后为正、比同时刻对照的按天 t ≥ 2、至少 60% 的月份扣成本后为正。

python -m app.tresearch10
"""
import json
import logging
import os
import sys
import time

import numpy as np
from numba import njit

from . import intraday, market
from .tresearch7 import _clean

log = logging.getLogger("tsignal.tresearch10")
COST = 0.0013
NAME = "b5h"
SLOTS = [f"{m // 60:02d}:{m % 60:02d}" for m in list(range(575, 691, 5)) + list(range(785, 901, 5))]
SLOT = {t: i for i, t in enumerate(SLOTS)}
S0, S1, SF = SLOT["09:45"], SLOT["14:30"], SLOT["14:50"]
FE = ["slot", "touch", "dif_r", "obv_d", "k_drop", "k", "k_d", "vol_r", "vol_day", "vwdev", "dist", "dayret", "gap", "rng", "r1", "r3", "r6", "r12",
      "hist", "dhist", "since", "band", "shadow", "ret5d", "mkt", "rel"]
RULES = ["touch", "macd", "obv", "kdj", "macd+obv", "macd+obv+kdj", "macd+shrink", "obv+shrink", "macd+obv+shrink", "kdj_x", "macd_x", "dev2",
         "dev2+macd+shrink"]
EXITS = ("E1", "E2", "E3")


def _paths():
    from . import bsdata
    d = bsdata.folder()
    return d / "tresearch10.json", d / "tresearch10_state.json"


def _state(**kw):
    p = _paths()[1]
    try:
        st = json.loads(p.read_text())
    except Exception:      # noqa: BLE001
        st = {}
    st.update(kw)
    p.write_text(json.dumps(st, ensure_ascii=False))
    return st


@njit(cache=False)
def _ema(x, n):
    y = np.empty(len(x)); k = 2 / (n + 1); e = x[0]
    for i in range(len(x)):
        e = x[i] if i == 0 else e + k * (x[i] - e)
        y[i] = e
    return y


@njit(cache=False)
def _kd(h, l, c):
    n = len(c); K = np.empty(n); D = np.empty(n); k = d = 50.0
    for i in range(n):
        a = max(0, i - 8); hi = h[a:i + 1].max(); lo = l[a:i + 1].min()
        r = (c[i] - lo) / (hi - lo) * 100 if hi > lo else 50.0
        k = 2 / 3 * k + r / 3; d = 2 / 3 * d + k / 3
        K[i] = k; D[i] = d
    return K, D


@njit(cache=False)
def _outcomes(o, h, l, c, day0, slot, side, bands, ndays):
    """每根K线收盘发信号、下一根开盘成交，三种出场的收益（真实价格）。side −1 先卖，1 先买。不能做的为 nan。"""
    n = len(c); R = np.full((n, 3), np.nan)
    for d in range(ndays):
        a, b = day0[d], day0[d + 1]
        bd = bands[d]
        if not bd > 0:
            continue
        end = -1
        for i in range(a, b):
            if slot[i] == SF:
                end = i
        if end < 0:
            continue
        sl = max(0.01, 1.5 * bd)
        for i in range(a, end):
            if slot[i] < S0 or slot[i] > S1 or h[i] <= l[i] or h[i + 1] <= l[i + 1]:
                continue
            p = o[i + 1]
            for e in range(3):
                tp = bd if e == 0 else 2 * bd if e == 1 else 9.0
                r = np.nan
                for j in range(i + 1, end + 1):
                    if side == 1:
                        if l[j] <= p * (1 - sl):
                            r = min(o[j], p * (1 - sl)) / p - 1 if j > i + 1 else -sl
                            break
                        if h[j] >= p * (1 + tp):
                            r = tp
                            break
                    else:
                        if h[j] >= p * (1 + sl):
                            r = 1 - max(o[j], p * (1 + sl)) / p if j > i + 1 else -sl
                            break
                        if l[j] <= p * (1 - tp):
                            r = tp
                            break
                    if j == end:
                        r = (c[j] / p - 1) * side
                R[i, e] = r
    return R


@njit(cache=False)
def _scan(o, h, l, c, v, slot, day0, bands, ndays, dif, dea, K, D, pc, ret5):
    """顶这一边（底用镜像价格）。返回每根K线的特征和规则标记；都只用这根及以前。"""
    n = len(c); F = np.full((n, 26), np.nan, np.float32); G = np.zeros((n, 8), np.bool_)
    for d in range(ndays):
        a, b = day0[d], day0[d + 1]; bd = bands[d]
        if not bd > 0 or not pc[d] > 0:
            continue
        obv = np.zeros(b - a); acc = 0.0; pv = vv = 0.0; prev = pc[d]
        hi = -1.0; lo = 1e18; hi_i = a; P1 = -1
        for i in range(a, b):
            acc += v[i] if c[i] > prev else -v[i] if c[i] < prev else 0.0
            obv[i - a] = acc; prev = c[i]
            pv += c[i] * v[i]; vv += v[i]; vw = pv / vv if vv > 0 else c[i]
            q = i - 2                                   # 前后各 2 根里最高、这根走完才确认的高点
            if q - 2 >= a and h[q] >= h[q - 2:q + 3].max() and (P1 < 0 or h[q] > h[P1]):
                P1 = q
            if h[i] > hi:
                hi = h[i]; hi_i = i
            lo = min(lo, l[i])
            if i - a < 2 or slot[i] < S0 or slot[i] > S1:
                continue
            v3 = v[i - 2:i + 1].sum()
            touch = P1 >= 0 and i - P1 >= 3 and h[i] >= h[P1] * 0.999
            f = F[i]
            f[0] = slot[i]; f[1] = touch
            if P1 >= 0:
                x0, x1 = max(a, P1 - 2), min(i, P1 + 2)
                dp = dif[x0:x1 + 1].max(); op = obv[x0 - a:x1 - a + 1].max(); kp = K[x0:x1 + 1].max()
                vp = v[max(a, P1 - 2):P1 + 1].sum()
                f[2] = max(-3.0, min(3.0, dif[i] / dp)) if dp > 0 else np.nan
                f[3] = (acc - op) / vv if vv > 0 else np.nan
                f[4] = K[i] - kp
                f[7] = min(5.0, v3 / vp) if vp > 0 else np.nan
                f[20] = i - P1
                if touch:
                    G[i, 0] = True
                    G[i, 1] = dp > 0 and dif[i] < 0.9 * dp
                    G[i, 2] = acc < op
                    G[i, 3] = kp >= 80 and K[i] <= kp - 10
                    G[i, 4] = vp > 0 and v3 < 0.8 * vp
            near = hi / c[i] - 1 <= bd
            G[i, 5] = near and K[i - 1] >= 80 and K[i - 1] >= D[i - 1] and K[i] < D[i]
            G[i, 6] = near and dif[i - 1] >= dea[i - 1] and dif[i] < dea[i]
            f[5] = K[i]; f[6] = K[i] - D[i]; f[8] = v3 / 3 / (vv / (i - a + 1)) if vv > 0 else np.nan
            f[9] = (c[i] / vw - 1) / bd
            G[i, 7] = f[9] >= 2
            f[10] = (hi / c[i] - 1) / bd; f[11] = (c[i] / pc[d] - 1) / bd; f[12] = (o[a] / pc[d] - 1) / bd; f[13] = (hi / lo - 1) / bd
            f[14] = (c[i] / c[i - 1] - 1) / bd
            f[15] = (c[i] / c[max(0, i - 3)] - 1) / bd; f[16] = (c[i] / c[max(0, i - 6)] - 1) / bd; f[17] = (c[i] / c[max(0, i - 12)] - 1) / bd
            f[18] = (dif[i] - dea[i]) / c[i] / bd; f[19] = f[18] - (dif[i - 1] - dea[i - 1]) / c[i] / bd
            f[21] = bd; f[22] = (h[i] - max(o[i], c[i])) / (h[i] - l[i]) if h[i] > l[i] else 0
            f[23] = ret5[d] / bd
    return F, G


def rule_mask(G, name):
    ix = {"touch": 0, "macd": 1, "obv": 2, "kdj": 3, "shrink": 4, "kdj_x": 5, "macd_x": 6, "dev2": 7}
    m = np.ones(len(G), bool)
    for x in name.split("+"):
        m &= G[:, ix[x]]
    return m


def first_per(keys):
    """keys 已按时间排好，同一个键只留第一次；返回下标。"""
    _, i = np.unique(keys, return_index=True)
    return np.sort(i)


def stat(day, r, base, days_all):
    """day：天序号；r 毛收益；base 同时刻对照。"""
    n = len(r)
    if n < 30:
        return {"n": int(n)}
    u, inv = np.unique(day, return_inverse=True)
    cnt = np.bincount(inv)
    # 按天聚合的 t：各天合计残差（事件数加权）
    def t_of(x):
        m = x.mean()
        s = np.bincount(inv, weights=x - m)
        return float(m / (np.sqrt((s ** 2).sum()) / n)) if n else 0.0
    net = r - COST
    mon = np.array([days_all[k][:7] for k in u])
    ms = {}
    for m_, s_ in zip(mon, np.bincount(inv, weights=net)):
        ms[m_] = ms.get(m_, 0) + s_
    yr = {}
    for y in sorted({days_all[k][:4] for k in u}):
        w = np.array([days_all[k][:4] == y for k in u])[inv]
        yr[y] = [int(w.sum()), float(r[w].mean()), float((r - base)[w].mean())]
    return {"n": int(n), "days": int(len(cnt)), "gross": float(r.mean()), "net": float(net.mean()), "base": float(base.mean()),
            "edge": float((r - base).mean()), "t_edge": t_of(r - base), "t_net": t_of(net), "win": float((net > 0).mean()),
            "months_pos": int(sum(x > 0 for x in ms.values())), "months": len(ms), "years": yr}


def passed(s):
    return bool(s.get("net", -1) > 0 and s.get("t_edge", 0) >= 2 and s["months_pos"] >= 0.6 * s["months"])


def run():
    from . import bsdata
    _state(running=True, msg="准备", started=market.now().isoformat(timespec="seconds"), finished=None, pid=os.getpid())
    t0 = time.time()
    try:
        syms = bsdata.symbols(NAME)
        all_days, dix = [], {}
        rec = {s: {"F": [], "G": [], "R": [], "d": [], "s": [], "sym": []} for s in (-1, 1)}
        ND = 2500
        B = {s: np.zeros((ND, 48, 3)) for s in (-1, 1)}; Bn = {s: np.zeros((ND, 48, 3)) for s in (-1, 1)}
        M = np.zeros((ND, 48)); Mn = np.zeros((ND, 48))
        for si, sym in enumerate(syms):
            bars = [b for b in bsdata.load(sym, NAME) if b["dt"][11:16] in SLOT]
            if len(bars) < 1500:
                continue
            o, h, l, c, v = (np.array([b[x] or 0 for b in bars], float) for x in ("open", "high", "low", "close", "vol"))
            dd = [b["dt"][:10] for b in bars]; slot = np.array([SLOT[b["dt"][11:16]] for b in bars])
            day0, names = [], []
            for i, d in enumerate(dd):
                if not names or d != names[-1]:
                    names.append(d); day0.append(i)
            nd = len(names); day0 = np.array(day0 + [len(bars)])
            for d in names:
                if d not in dix:
                    dix[d] = len(all_days); all_days.append(d)
            amp = np.array([h[day0[k]:day0[k + 1]].max() / l[day0[k]:day0[k + 1]].min() - 1 for k in range(nd)])
            dc = np.array([c[day0[k + 1] - 1] for k in range(nd)])
            bands = np.full(nd, np.nan); pc = np.full(nd, np.nan); ret5 = np.full(nd, np.nan)
            for k in range(6, nd):
                if day0[k + 1] - day0[k] < 40:
                    continue
                p = dc[k - 1]
                if abs(o[day0[k]] / p - 1) > 0.21:          # 不复权数据：除权日跳空不可比，这天不做
                    continue
                bands[k] = max(0.006, np.sort(amp[k - 5:k])[2] / 4); pc[k] = p; ret5[k] = np.clip(p / dc[k - 6] - 1, -0.5, 0.5)
            di = np.array([dix[d] for d in dd]); dk = np.searchsorted(day0, np.arange(len(bars)), side="right") - 1
            ok = np.isfinite(bands[dk])
            np.add.at(M, (di[ok], slot[ok]), (c / pc[dk] - 1)[ok]); np.add.at(Mn, (di[ok], slot[ok]), 1)
            for side in (-1, 1):
                R = _outcomes(o, h, l, c, day0, slot, side, bands, nd)
                w = np.isfinite(R[:, 0])
                np.add.at(B[side], (di[w], slot[w]), R[w]); np.add.at(Bn[side], (di[w], slot[w]), 1)
                if side == -1:
                    O_, H_, L_, C_, P_, r5 = o, h, l, c, pc, ret5
                else:                                        # 镜像：价格取倒数，底变成顶
                    O_, H_, L_, C_, P_, r5 = 100 / o, 100 / l, 100 / h, 100 / c, 100 / pc, 1 / (1 + ret5) - 1
                dif = _ema(C_, 12) - _ema(C_, 26); dea = _ema(dif, 9); K, D = _kd(H_, L_, C_)
                F, G = _scan(O_, H_, L_, C_, v, slot, day0, bands, nd, dif, dea, K, D, P_, r5)
                keep = w & (G.any(1) | (F[:, 10] <= 0.5))
                q = rec[side]
                q["F"].append(F[keep]); q["G"].append(G[keep]); q["R"].append(R[keep].astype(np.float32)); q["d"].append(di[keep].astype(np.int32))
                q["s"].append(slot[keep].astype(np.int16)); q["sym"].append(np.full(keep.sum(), si, np.int16))
            if si % 10 == 0:
                _state(msg=f"扫描 {si}/{len(syms)}")
        order = np.argsort(all_days); rank = np.empty(len(order), int); rank[order] = np.arange(len(order))
        days = [all_days[k] for k in order]
        yday = np.array(days)
        dtr, dva = int(np.searchsorted(yday, "2024-01-01")), int(np.searchsorted(yday, "2025-01-01"))
        mk = M / np.maximum(Mn, 1)
        res = {"meta": {"symbols": len(syms), "days": len(days), "first": days[0], "last": days[-1], "train": "2020–2023", "valid": "2024", "test": "2025-01 起"},
               "top": {}, "bottom": {}}
        for side, key in ((-1, "top"), (1, "bottom")):
            q = {k: np.concatenate(x) for k, x in rec[side].items()}
            rec[side] = None
            raw_d = q["d"]; d = rank[raw_d]
            base = (B[side] / np.maximum(Bn[side], 1))[raw_d, q["s"]]
            sg = 1 if side == -1 else -1
            q["F"][:, 24] = sg * mk[raw_d, q["s"]] / q["F"][:, 21]
            q["F"][:, 25] = q["F"][:, 11] - q["F"][:, 24]
            uk = q["sym"].astype(np.int64) * 10000 + d            # 同一只同一天；各只内部本来就按时间排
            tr, va, te = d < dtr, (d >= dtr) & (d < dva), d >= dva
            out = {"rules": {}, "model": {}}

            def ev(ix, e):
                return {p: stat(d[ix][m[ix]], q["R"][ix, e][m[ix]].astype(float), base[ix, e][m[ix]], days) for p, m in (("train", tr), ("valid", va), ("test", te))}

            best = None
            for rn in RULES:
                ix = np.flatnonzero(rule_mask(q["G"], rn)); ix = ix[first_per(uk[ix])]
                for e, en in enumerate(EXITS):
                    s = ev(ix, e); out["rules"][f"{rn} {en}"] = s
                    a, b_ = s["train"], s["valid"]
                    if a.get("n", 0) >= 500 and b_.get("n", 0) >= 100:
                        sc = min(a["net"], b_["net"])                # 训练、验证里较差的那个
                        if best is None or sc > best[0]:
                            best = (sc, f"{rn} {en}")
            if best:
                out["best_rule"] = {"name": best[1], **out["rules"][best[1]], "pass": passed(out["rules"][best[1]]["test"])}
            _state(msg=f"{key}：训练模型")
            import lightgbm as lgb
            cand = q["F"][:, 10] <= 0.5
            rng = np.random.default_rng(5); mbest = None
            for e, en in enumerate(EXITS):
                y = q["R"][:, e] - base[:, e]
                it = np.flatnonzero(tr & cand); iv = np.flatnonzero(va & cand)
                if len(it) > 1200000:
                    it = np.sort(rng.choice(it, 1200000, replace=False))
                bst = lgb.train(dict(objective="regression", learning_rate=0.03, num_leaves=31, min_data_in_leaf=2000, feature_fraction=0.7, bagging_fraction=0.7,
                                     bagging_freq=1, lambda_l2=20, verbose=-1, num_threads=1, seed=5),
                                lgb.Dataset(q["F"][it], np.clip(y[it], -0.05, 0.05)), 800, valid_sets=[lgb.Dataset(q["F"][iv], np.clip(y[iv], -0.05, 0.05))],
                                callbacks=[lgb.early_stopping(80, verbose=False)])
                p = np.full(len(d), -9.0); p[cand] = bst.predict(q["F"][cand], num_iteration=bst.best_iteration)
                imp = [FE[k] for k in np.argsort(-bst.feature_importance("gain"))[:10]]
                for x in (0.5, 1, 2, 5):
                    th = np.quantile(p[iv], 1 - x / 100)
                    ix = np.flatnonzero(cand & (p >= th)); ix = ix[first_per(uk[ix])]
                    s = ev(ix, e); s.update(threshold=float(th), trees=bst.best_iteration)
                    s.pop("train")                                   # 训练期是样本内，不看
                    nm = f"模型 {en} 最高 {x}%"; out["model"][nm] = s
                    if s["valid"].get("n", 0) >= 200 and (mbest is None or s["valid"]["net"] > mbest[0]):
                        mbest = (s["valid"]["net"], nm, bst, imp)
                _state(msg=f"{key}：模型 {en} 完成")
            if mbest:
                out["best_model"] = {"name": mbest[1], "top_features": mbest[3], **out["model"][mbest[1]], "pass": passed(out["model"][mbest[1]]["test"])}
                mbest[2].save_model(str(_paths()[0].with_name(f"tmodel10_{key}.txt")), num_iteration=mbest[2].best_iteration)
            res[key] = out
        res["meta"]["seconds"] = round(time.time() - t0)
        _paths()[0].write_text(json.dumps(_clean(res), ensure_ascii=False))
        _state(running=False, msg="完成", finished=market.now().isoformat(timespec="seconds"))
    except Exception as e:      # noqa: BLE001
        log.exception("tresearch10 失败")
        _state(running=False, msg=f"失败：{type(e).__name__} {e}"[:300], finished=market.now().isoformat(timespec="seconds"))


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
    p = subprocess.Popen(["nice", "-n", "19", sys.executable, "-m", "app.tresearch10"], cwd=root,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return {"ok": True, "msg": f"开始（低优先级后台进程 {p.pid}）"}


def status():
    a, b = _paths()
    return {"state": json.loads(b.read_text()) if b.exists() else {}, "result": json.loads(a.read_text()) if a.exists() else None}


if __name__ == "__main__":
    run()
