"""分时顶背离：价格创新高、MACD 没跟着创新高（动能背离），之后 MACD 死叉 / 金叉失败 → 分时顶，先卖
（2026-12-23 用户看菲沃泰、茂莱光学当天分时：“这种一般就是分时顶了”）。

事先定好、跑之前写下的规则（跑完不改）：
- 数据：b5h（2020 年起多年 5 分钟K）为主；b5（一年 5 分钟K）、m1（库里攒的 1 分钟K = 分时，只有几十天，样本少只作参考）。
- MACD(12,26,9)：1 分钟按“分时”每天从开盘重新算；5 分钟K连续算（同看盘软件）。
- 高点：第 i 根的最高价是前后各 k 根里最高（5 分钟 k = 2，1 分钟 k = 5），i + k 根走完才算确认（不偷看）。
- 顶背离：当天新确认的高点 P2 不低于之前当天最高的那个高点 P1（≥ P1 × 0.999），相隔 ≥ 15 分钟，P1 附近（±k 根）DIF 最高值 > 0，
  P2 附近 DIF 最高值 < P1 附近 DIF 最高值的 90%。
- 三种进场（每只每天各取第一次）：
  V1 背离一确认就卖（P2 确认那根走完）；
  V2 背离后 60 分钟内 DIF 下穿 DEA（死叉）那根走完；
  V3 = V2 里死叉前不久刚金叉过的（“金叉失败”：5 分钟 6 根 / 1 分钟 15 根内）。
  V2、V3 触发时价格离今天最高不超过 1 个带宽；都在 9:45–14:30。
- 交易：下一根开盘先卖（正T），止盈 1 个带宽买回、止损 max(1%, 1.5 个带宽)、14:50 收盘买回（同 tresearch7）；另记 30 / 60 分钟后涨跌。
- 对照：同一天随机时点先卖（20 次取平均）；B1 = 价格在今天高点 1 个带宽内的第一个死叉（不要求背离）。
- 补充 V0（2026-12-23 用户：“不一定等死叉，明显背离了就可以卖”，看结果前加的）：不等高点确认，
  当天价格一碰到 ≥ 前高（P1 × 0.999、相隔 ≥ 15 分钟、P1 处 DIF > 0）而这根K线的 DIF < P1 处 DIF 的 90%，这根走完就卖（卖在新高附近）。
- 补充 OBV / KDJ（2026-12-24 用户问分时 OBV、KDJ；跑之前写下）：
  OBV 每天从开盘累计（这根收盘高于上一根加量、低于减量，第一根和昨天收盘比）；KDJ(9,3,3) 连续算（同图上）。
  O1 OBV 背离：同 V0 的价格条件（碰到当天前高、相隔 ≥ 15 分钟、前高已确认），这根 OBV 低于前高附近 OBV 最高值；
  O2 双背离：V0 条件 + O1 条件同时成立；
  K1 KDJ 高位死叉：K 在 80 以上下穿 D、价格在今天高点 1 个带宽内；
  K2 KDJ 顶背离：同 V0 的价格条件，前高附近 K 最高 ≥ 80，这根 K 比它低 10 以上。
  加到图上的标准：比 V0 “比随机好得多”且“1 小时后下跌占比更高”，7 年里至少 5 年都这样（years_better_than_V0）。
- 补充（2026-12-23 用户：“明显的顶背离肯定会跌”，看结果前定好分组）：V1 / V2 / V3 再按背离有多明显分组——
  DIF 比值 = P2 附近 DIF 最高 / P1 附近 DIF 最高：< 0.5 / 0.5–0.7 / 0.7–0.9；量能：P2 前后 ±k 根成交量 / P1 前后（< 0.8 = 缩量背离）；
  “明显” = DIF 比值 < 0.6 且缩量背离。分组只描述，不改上面的成功标准。
- 成功标准：b5h 上 V2 或 V3：毛收益 ≥ 0.13%（够万一成本）、比同一天随机时点高 2 倍标准差以上、至少 2/3 的年份好过随机。
  达标才在持仓分时图上标“分时顶背离”。

后台低优先级跑：python -m app.tresearch9 [b5h | b5 | m1]
"""
import json
import logging
import os
import sys
import time

import numpy as np

from . import intraday, market
from .tresearch7 import _clean, outcome

log = logging.getLogger("tsignal.tresearch9")
COST = 0.0013
SRC = "b5h"
VARS = ("V0", "V1", "V2", "V3", "B1", "O1", "O2", "K1", "K2")


def _paths(src=None):
    from . import bsdata
    src = src or SRC
    d = bsdata.folder()
    return d / f"tresearch9_{src}.json", d / f"tresearch9_{src}_state.json"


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


def symbols(src):
    from . import bsdata, db
    if src == "m1":
        return [r["symbol"] for r in db.q("SELECT DISTINCT symbol FROM minute_bar WHERE freq='m1' ORDER BY symbol")]
    return bsdata.symbols()


def load(s, src):
    from . import bsdata
    if src == "m1":
        return intraday.stored(s, "m1")
    return bsdata.load(s, src)


def scan_day(o, h, l, c, dif, dea, ids, times, band, k, gap, golden_win, hold, info=None, obv=None, kk=None, kd=None):
    """一只股票一天：返回 {变体: 触发那根的下标}（没有就不在里面）。
    info（可选，页面画线用）：info["armed"] = 最近一次背离 {p1, p2, until}，info[变体] = 触发时对应的那次背离；
    p1 / p2 = (第几根, 价格, 附近 DIF 最高, DIF 最高在第几根)。"""
    R = intraday.RULES
    out = {}
    n = len(ids)
    pivots = []                      # (高点下标, 价格, 附近 DIF 最高)
    armed_until, day_hi = -1, -1e18
    for m in range(n):
        i = ids[m]
        day_hi = max(day_hi, h[i])
        t = times[m]
        in_win = "09:45" <= t <= R["last_open"]
        # 第 m-k 根成为确认的高点
        p = m - k
        if p >= k:
            win = [ids[x] for x in range(p - k, p + k + 1)]
            ip = ids[p]
            if h[ip] >= max(h[x] for x in win):
                dm = max(range(p - k, p + k + 1), key=lambda x: dif[ids[x]])
                dpk = dif[ids[dm]]
                P2 = (p, h[ip], dpk, dm)
                if pivots:
                    P1 = max(pivots, key=lambda z: z[1])
                    if (h[ip] >= P1[1] * 0.999 and p - P1[0] >= gap and P1[2] > 0 and dpk < 0.9 * P1[2]):
                        armed_until = m + hold
                        if info is not None:
                            info["armed"] = {"p1": P1, "p2": P2, "until": armed_until, "confirmed": m}
                        if in_win and "V1" not in out:
                            out["V1"] = i
                            if info is not None:
                                info["V1"] = info["armed"]
                pivots.append(P2)
        if in_win and pivots:
            P1 = max(pivots, key=lambda z: z[1])
            price_ok = h[i] >= P1[1] * 0.999 and m - P1[0] >= gap and m > P1[0] + k
            v0 = price_ok and P1[2] > 0 and dif[i] < 0.9 * P1[2]
            if v0 and "V0" not in out:
                out["V0"] = i
                if info is not None:
                    info["V0"] = {"p1": P1, "p2": (m, h[i], dif[i], m), "until": m, "confirmed": m}
            if price_ok and obv is not None:
                w1 = [ids[x] for x in range(P1[0] - k, min(len(ids), P1[0] + k + 1))]
                o_div = obv[i] < max(obv[x] for x in w1)
                if o_div and "O1" not in out:
                    out["O1"] = i
                if o_div and v0 and "O2" not in out:
                    out["O2"] = i
                if kk is not None and "K2" not in out:
                    kp = max(kk[x] for x in w1)
                    if kp >= 80 and kk[i] <= kp - 10:
                        out["K2"] = i
        if m == 0 or not in_win:
            continue
        if kk is not None and "K1" not in out and kk[ids[m - 1]] >= 80 and kk[ids[m - 1]] >= kd[ids[m - 1]] and kk[i] < kd[i] \
                and day_hi / c[i] - 1 <= band:
            out["K1"] = i
        dead = dif[ids[m - 1]] >= dea[ids[m - 1]] and dif[i] < dea[i]
        if not dead:
            continue
        near = day_hi / c[i] - 1 <= band
        if near and "B1" not in out:
            out["B1"] = i
        if m <= armed_until and near:
            if "V2" not in out:
                out["V2"] = i
                if info is not None:
                    info["V2"] = info.get("armed")
            if "V3" not in out:
                gc = any(dif[ids[g - 1]] < dea[ids[g - 1]] and dif[ids[g]] >= dea[ids[g]] for g in range(max(1, m - golden_win), m))
                if gc:
                    out["V3"] = i
                    if info is not None:
                        info["V3"] = info.get("armed")
    return out


def run():
    _state(running=True, msg="扫描", started=market.now().isoformat(timespec="seconds"), finished=None, pid=os.getpid())
    t0 = time.time()
    R = intraday.RULES
    one = SRC == "m1"
    k, gap, gwin, hold, step = (5, 15, 15, 60, 1) if one else (2, 3, 6, 12, 5)
    rng = np.random.default_rng(13)
    rec = {v: [] for v in VARS}          # (day, ret, fwd30, fwd60, rand_mean)
    try:
        syms = symbols(SRC)
        nd = 0
        for si, s in enumerate(syms):
            bars = load(s, SRC)
            if len(bars) < (2000 if one else 1500):
                continue
            o, h, l, c = (np.array([b[x] for b in bars], float) for x in ("open", "high", "low", "close"))
            vv = np.array([b.get("vol") or 0 for b in bars], float)
            dts = [b["dt"] for b in bars]
            days = {}
            for i, d in enumerate(dts):
                days.setdefault(d[:10], []).append(i)
            ds = sorted(days)
            if one:
                dif = np.zeros(len(c)); dea = np.zeros(len(c))
                for d in ds:
                    ids = days[d]
                    a, b, _ = intraday.macd([c[i] for i in ids])
                    dif[ids], dea[ids] = a, b
            else:
                a, b, _ = intraday.macd(list(c))
                dif, dea = np.array(a), np.array(b)
            # OBV（每天从开盘累计）、KDJ(9,3,3)（连续）
            obv = np.zeros(len(c))
            for n_, d in enumerate(ds):
                ids = days[d]
                pc = c[days[ds[n_ - 1]][-1]] if n_ else o[ids[0]]
                acc = 0.0
                for i in ids:
                    acc += vv[i] if c[i] > pc else -vv[i] if c[i] < pc else 0.0
                    obv[i] = acc
                    pc = c[i]
            K_, D_, _ = intraday.kdj(bars)
            KK, KD = np.array(K_), np.array(D_)
            for kk, d in enumerate(ds):
                ids = days[d]
                if kk < 5 or len(ids) < (200 if one else 40):
                    continue
                band, _ = intraday.band_of([[{"high": h[i], "low": l[i]} for i in days[x]] for x in ds[kk - 5:kk]])
                tp, sl = band, max(R["stop_min"], band * R["stop_band"])
                times = [dts[i][11:16] for i in ids]
                endm = next((m for m, t in enumerate(times) if t >= R["force"]), len(ids) - 1)
                end = ids[endm]
                nd += 1
                info = {}
                hits = scan_day(o, h, l, c, dif, dea, ids, times, band, k, gap, gwin, hold, info, obv=obv, kk=KK, kd=KD)
                if not hits:
                    continue
                cand = [ids[m] for m in range(len(ids)) if "09:45" <= times[m] <= R["last_open"] and ids[m] < end]
                # 同一天随机时点先卖的平均（这一天所有变体共用，抽 20 次）
                rm = float(np.mean([outcome(o, h, l, c, j, end, -1, tp, sl)[0] for j in rng.choice(cand, size=20)])) if cand else 0.0
                for v, i in hits.items():
                    if i >= end:
                        continue
                    r, _ = outcome(o, h, l, c, i, end, -1, tp, sl)
                    f30 = c[min(i + 30 // step, end)] / o[i + 1] - 1
                    f60 = c[min(i + 60 // step, end)] / o[i + 1] - 1
                    dr = vr = None
                    pair = info.get(v)
                    if pair:
                        p1, p2 = pair["p1"], pair["p2"]
                        dr = p2[2] / p1[2] if p1[2] else None
                        w1 = vv[[ids[x] for x in range(max(0, p1[0] - k), min(len(ids), p1[0] + k + 1))]].sum()
                        w2 = vv[[ids[x] for x in range(max(0, p2[0] - k), min(len(ids), p2[0] + k + 1))]].sum()
                        vr = w2 / w1 if w1 > 0 else None
                    rec[v].append((d, float(r), float(f30), float(f60), rm, dr, vr))
            if si % 10 == 0:
                _state(msg=f"扫描 {si}/{len(syms)}")
        res = {"meta": {"src": SRC, "symbols": len(syms), "stock_days": nd, "seconds": round(time.time() - t0),
                        "at": market.now().isoformat(timespec="seconds")}, "results": {}}
        for v, rows in rec.items():
            if not rows:
                res["results"][v] = {"n": 0}
                continue
            A = np.array([x[1:5] for x in rows])
            yrs = {}
            for d, r, _, _, rm, *_ in rows:
                yrs.setdefault(d[:4], []).append((r, rm))
            diff = A[:, 0] - A[:, 3]
            out = {"n": len(rows), "per_stock_day": len(rows) / max(1, nd), "gross": float(A[:, 0].mean()), "net": float(A[:, 0].mean() - COST),
                   "win": float((A[:, 0] > COST).mean()), "rand_gross": float(A[:, 3].mean()), "vs_rand": float(diff.mean()),
                   "z": float(diff.mean() / (diff.std(ddof=1) / np.sqrt(len(diff)))) if len(diff) > 2 and diff.std() > 0 else None,
                   "fwd30": float(A[:, 1].mean()), "fwd60": float(A[:, 2].mean()), "down60_share": float((A[:, 2] < 0).mean()),
                   "years": {y: {"n": len(z), "gross": float(np.mean([a for a, _ in z])), "rand": float(np.mean([b for _, b in z]))}
                             for y, z in sorted(yrs.items())}}
            out["years_beat_rand"] = sum(1 for z in out["years"].values() if z["gross"] > z["rand"])
            groups = {}
            for d, r, _, f60, rm, dr, vr in rows:
                if dr is None:
                    continue
                gs = ["DIF 比值 < 0.5" if dr < 0.5 else "DIF 比值 0.5–0.7" if dr < 0.7 else "DIF 比值 0.7–0.9",
                      "缩量背离（< 0.8 倍）" if vr is not None and vr < 0.8 else "没缩量"]
                if dr < 0.6 and vr is not None and vr < 0.8:
                    gs.append("明显（DIF 比值 < 0.6 且缩量）")
                for gname in gs:
                    groups.setdefault(gname, []).append((r, f60, rm))
            out["groups"] = {gname: {"n": len(z), "gross": float(np.mean([a for a, _, _ in z])), "rand": float(np.mean([b for _, _, b in z])),
                                     "fwd60": float(np.mean([b for _, b, _ in z])), "down60_share": float(np.mean([b < 0 for _, b, _ in z]))}
                             for gname, z in groups.items()}
            out["pass"] = bool(SRC == "b5h" and v in ("V2", "V3") and out["gross"] >= COST and (out["z"] or 0) >= 2
                               and out["years_beat_rand"] >= len(out["years"]) * 2 / 3)
            res["results"][v] = out
        v0 = res["results"].get("V0", {})
        for v in ("O1", "O2", "K1", "K2"):
            r_ = res["results"].get(v, {})
            if not r_.get("n") or not v0.get("n"):
                continue
            better = 0
            for y, z in r_["years"].items():
                z0 = v0["years"].get(y)
                if z0 and z["gross"] - z["rand"] > z0["gross"] - z0["rand"]:
                    better += 1
            r_["years_better_than_V0"] = better
            r_["better_than_V0"] = bool(r_["vs_rand"] > v0["vs_rand"] and r_["down60_share"] > v0["down60_share"]
                                        and better >= max(1, round(len(r_["years"]) * 5 / 7)))
        p1, _ = _paths()
        p1.write_text(json.dumps(_clean(res), ensure_ascii=False))
        _state(running=False, msg="完成", finished=market.now().isoformat(timespec="seconds"))
    except Exception as e:      # noqa: BLE001
        log.exception("tresearch9 失败")
        _state(running=False, msg=f"失败：{type(e).__name__} {e}"[:300], finished=market.now().isoformat(timespec="seconds"))


def start(src="b5h"):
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
    p = subprocess.Popen(["nice", "-n", "19", sys.executable, "-m", "app.tresearch9", src], cwd=root,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    _state(pid=p.pid)
    return {"ok": True, "msg": f"开始（低优先级后台进程 {p.pid}）"}


def status(src="b5h"):
    p1, sp = _paths(src)
    st = json.loads(sp.read_text()) if sp.exists() else {}
    return {"state": st, "result": json.loads(p1.read_text()) if p1.exists() else None}


if __name__ == "__main__":
    SRC = sys.argv[1] if len(sys.argv) > 1 else "b5h"
    run()
