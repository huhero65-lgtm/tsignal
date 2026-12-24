"""四大分时战法检验（2026-12-24 用户给的：均价线偏离、量价背离、分时形态、指标共振）。

跑之前写定。都写成“顶这一边”（先卖后买），底（先买后卖）把价格取倒数走同一套；5 分钟K，收盘出信号、下一根开盘成交，9:45–14:30，每只每天每条第一次：
- 1 均价线：dev 高出均价线 ≥ 2% 且 MACD 柱在缩短；dev_flat 同上，且均价线走平（30 分钟变化 < 0.15%，震荡市）；
  trend 均价线一小时往下、近 12 根八成在线下，反抽碰到均价线又收在线下的阴线（底 = 上升趋势回踩均价线不破）。
- 2 量价背离：vol 创日内新高但近 3 根量 < 前高那 3 根的 0.8 倍；vol_ok 之后 6 根内出现放量（> 前 3 根均量 1.5 倍）反向K线再做。
- 3 形态：mtop 双顶（两个顶隔 ≥ 6 根、第二个不过前高且量更小，跌破颈线）；box_y 碰昨天最高又收回来；box_am 10:30 后碰早盘最高又收回来（箱体 ≥ 1 带宽）。
- 4 指标：macd_div 近 12 根有 MACD 顶背离、随后死叉；rsi RSI6 上到 80 后回到 80 下；res 死叉且近 6 根 RSI6 到过 70。
- 5 共振：近 6 根里上面四类至少有 3 类出现过；two 至少 2 类。
- 出场：E1 止盈 1 带宽、E2 止盈 2 带宽、E3 不止盈、E4 回到均价线；都带止损 max(1%, 1.5 带宽)，14:50 还原。
- b5h 125 只；2020–2023 训练、2024 验证，按两段里较差的净收益挑，2025-01 起检验（检验期已经用过几次，过了也要再模拟跟踪）。
  对照 = 同一天同一时刻所有股票同样做。达标：扣 0.13% 后为正、比对照的按天 t ≥ 2、六成月份为正。
python -m app.tresearch14
"""
import json
import logging
import os
import sys
import time

import numpy as np
from numba import njit

from . import market
from .tresearch7 import _clean
from .tresearch10 import S0, S1, SF, SLOT, _ema, _outcomes, first_per, passed, stat
from .tresearch12 import prep

log = logging.getLogger("tsignal.tresearch14")
NAMES = ["dev", "dev_flat", "trend", "vol", "vol_ok", "mtop", "box_y", "box_am", "macd_div", "rsi", "res", "two", "three"]
FAMILY = {"均价线": ("dev", "dev_flat", "trend"), "量价背离": ("vol", "vol_ok"), "形态": ("mtop", "box_y", "box_am"), "指标共振": ("macd_div", "rsi", "res"), "多类一起": ("two", "three")}
EXITS = ("E1", "E2", "E3", "E4")
AM = SLOT["10:30"]


def _paths():
    from . import bsdata
    d = bsdata.folder()
    return d / "tresearch14.json", d / "tresearch14_state.json"


def _state(**kw):
    p = _paths()[1]
    try:
        st = json.loads(p.read_text())
    except Exception:      # noqa: BLE001
        st = {}
    st.update(kw)
    p.write_text(json.dumps(st, ensure_ascii=False))


@njit(cache=False)
def _rsi(c, n):
    r = np.full(len(c), 50.0); g = d = 0.0
    for i in range(1, len(c)):
        x = c[i] - c[i - 1]
        g += (max(x, 0) - g) / n; d += (max(-x, 0) - d) / n
        r[i] = 100 * g / (g + d) if g + d > 0 else 50.0
    return r


@njit(cache=False)
def scan(o, h, l, c, v, slot, day0, bands, nd, dif, hist, rsi):
    """每根K线的 13 个标记，都只用这根及以前。"""
    n = len(c); G = np.zeros((n, 13), np.bool_)
    for d in range(1, nd):
        a, b = day0[d], day0[d + 1]; bd = bands[d]
        if not bd > 0:
            continue
        yh = h[day0[d - 1]:a].max()
        vw = np.empty(b - a); pv = vv = 0.0
        hi = -1.0; hi_i = a; P1 = P2 = -1; neck = 0.0; armed = False; am = -1.0; amlo = 1e18
        lastdiv = lastvol = -99; fam = np.full(4, -99); below = 0
        for i in range(a, b):
            k = i - a
            pv += (h[i] + l[i] + c[i]) / 3 * v[i]; vv += v[i]; vw[k] = pv / vv if vv > 0 else c[i]
            q = i - 2                                       # 前后各 2 根确认的顶，这根走完才知道
            if q - 2 >= a and h[q] >= h[q - 2:q + 3].max() and h[q] > h[q + 1]:
                if P2 < 0 or q > P2:
                    P1, P2 = P2, q
                    armed = False
                    if P1 >= 0 and P2 - P1 >= 6 and h[P2] <= h[P1] * 1.001 and h[P2] >= h[P1] * (1 - bd / 2):
                        neck = l[P1:P2 + 1].min()
                        va = v[max(a, P1 - 2):P1 + 1].sum(); vb = v[max(a, P2 - 2):P2 + 1].sum()
                        armed = vb < va and h[P1] / neck - 1 >= bd / 2
            newhi = k >= 3 and h[i] > hi
            v3 = v[max(a, i - 2):i + 1].sum(); vp = v[max(a, hi_i - 2):hi_i + 1].sum()
            sep = i - hi_i >= 3
            vol = newhi and sep and v3 < .8 * vp
            if (newhi or h[i] >= hi * .999) and sep and dif[i] < .9 * dif[max(a, hi_i - 2):hi_i + 3].max():
                lastdiv = i
            if slot[i] <= AM:
                am = max(am, h[i]); amlo = min(amlo, l[i])
            x = np.zeros(11, np.bool_)
            if k >= 3:
                dv = c[i] / vw[k] - 1
                x[0] = dv >= .02 and hist[i] < hist[i - 1]
                x[1] = x[0] and k >= 6 and abs(vw[k] / vw[k - 6] - 1) < .0015
                if k >= 12:
                    below = 0
                    for j in range(k - 12, k):
                        below += c[a + j] < vw[j]
                    x[2] = vw[k] < vw[k - 6] and vw[k - 6] < vw[k - 12] and below >= 10 and h[i] >= vw[k] * .999 and c[i] < vw[k] and c[i] < o[i]
                x[3] = vol
                x[4] = 0 < i - lastvol <= 6 and c[i] < o[i] and v[i] > 1.5 * v[i - 3:i].mean()
                x[5] = armed and c[i] < neck and c[i - 1] >= neck
                x[6] = h[i] >= yh and c[i] < yh and c[i] < o[i]
                x[7] = slot[i] > AM and am / amlo - 1 >= bd and h[i] >= am * .999 and c[i] < am and c[i] < o[i]
                dead = hist[i - 1] >= 0 and hist[i] < 0
                x[8] = dead and i - lastdiv <= 12
                x[9] = rsi[i - 1] >= 80 and rsi[i] < 80
                x[10] = dead and rsi[max(a, i - 6):i + 1].max() >= 70
            if vol:
                lastvol = i
            if x[5]:
                armed = False
            if x[0] or x[2]:
                fam[0] = i
            if x[3] or x[4]:
                fam[1] = i
            if x[5] or x[6] or x[7]:
                fam[2] = i
            if x[8] or x[9] or x[10]:
                fam[3] = i
            if h[i] > hi:
                hi = h[i]; hi_i = i
            if slot[i] < S0 or slot[i] > S1:
                continue
            m = 0
            for j in range(4):
                m += i - fam[j] <= 6
            G[i, :11] = x
            hit = x.any()
            G[i, 11] = hit and m >= 2; G[i, 12] = hit and m >= 3
    return G


@njit(cache=False)
def to_vwap(o, h, l, c, v, day0, slot, side, bands, nd):
    """E4：回到均价线（用上一根走完时的均价线挂单）就还原；带止损，最迟 14:50。真实价格。"""
    n = len(c); R = np.full(n, np.nan)
    for d in range(nd):
        a, b = day0[d], day0[d + 1]; bd = bands[d]; end = -1
        if not bd > 0:
            continue
        vw = np.empty(b - a); pv = vv = 0.0
        for i in range(a, b):
            pv += (h[i] + l[i] + c[i]) / 3 * v[i]; vv += v[i]; vw[i - a] = pv / vv if vv > 0 else c[i]
            if slot[i] == SF:
                end = i
        if end < 0:
            continue
        sl = max(.01, 1.5 * bd)
        for i in range(a, end):
            if slot[i] < S0 or slot[i] > S1 or h[i] <= l[i] or h[i + 1] <= l[i + 1]:
                continue
            p = o[i + 1]; r = (c[end] / p - 1) * side
            for j in range(i + 1, end + 1):
                w = vw[j - 1 - a]
                if side == 1:
                    if l[j] <= p * (1 - sl):
                        r = min(o[j], p * (1 - sl)) / p - 1
                        break
                    if p < w and h[j] >= w:
                        r = max(o[j], w) / p - 1
                        break
                else:
                    if h[j] >= p * (1 + sl):
                        r = 1 - max(o[j], p * (1 + sl)) / p
                        break
                    if p > w and l[j] <= w:
                        r = 1 - min(o[j], w) / p
                        break
            R[i] = r
    return R


def marks(x, side):
    if side == -1:
        o, h, l, c, bd = x["o"], x["h"], x["l"], x["c"], x["bands"]
    else:
        o, h, l, c, bd = 100 / x["o"], 100 / x["l"], 100 / x["h"], 100 / x["c"], x["bands"]
    dif = _ema(c, 12) - _ema(c, 26); hist = dif - _ema(dif, 9)
    return scan(o, h, l, c, x["v"], x["slot"], x["day0"], bd, x["nd"], dif, hist, _rsi(c, 6))


def study(symbols, load, progress=lambda s: None):
    rec = {-1: [], 1: []}; alld = {}; B = {s: {} for s in (-1, 1)}
    for si, sym in enumerate(symbols):
        x = prep(load(sym))
        if x["nd"] < 20:
            continue
        di = np.array([alld.setdefault(d, len(alld)) for d in x["names"]])[x["dk"]]
        for side in (-1, 1):
            R = np.column_stack([_outcomes(x["o"], x["h"], x["l"], x["c"], x["day0"], x["slot"], side, x["bands"], x["nd"]),
                                 to_vwap(x["o"], x["h"], x["l"], x["c"], x["v"], x["day0"], x["slot"], side, x["bands"], x["nd"])])
            G = marks(x, side); w = np.isfinite(R).all(1)
            b = B[side].setdefault("s", np.zeros((3000, 48, 4))); bn = B[side].setdefault("n", np.zeros((3000, 48)))
            np.add.at(b, (di[w], x["slot"][w]), R[w]); np.add.at(bn, (di[w], x["slot"][w]), 1)
            k = w & G.any(1)
            rec[side].append((G[k], R[k], di[k], x["slot"][k], np.full(k.sum(), si)))
        if si % 10 == 0:
            progress(f"扫描 {si}/{len(symbols)}")
    raw = list(alld); order = np.argsort(raw); days = [raw[i] for i in order]; rank = np.empty(len(raw), int); rank[order] = np.arange(len(raw)); y = np.array(days)
    res = {"meta": {"symbols": len(symbols), "first": days[0], "last": days[-1]}}
    for side, key in ((-1, "先卖"), (1, "先买")):
        G, R, d0, s, sym = (np.concatenate(z) for z in zip(*rec[side])); d = rank[d0]
        base = (B[side]["s"] / np.maximum(B[side]["n"], 1)[:, :, None])[d0, s]; uk = sym.astype(np.int64) * 10000 + d
        sp = {"train": y[d] < "2024", "valid": (y[d] >= "2024") & (y[d] < "2025"), "test": y[d] >= "2025"}
        out = {"rules": {}, "family": {}}; sc = {}
        for j, nm in enumerate(NAMES):
            i = np.flatnonzero(G[:, j]); i = i[first_per(uk[i])]
            for e, en in enumerate(EXITS):
                r = out["rules"][f"{nm} {en}"] = {p: stat(d[i][m[i]], R[i, e][m[i]], base[i, e][m[i]], days) for p, m in sp.items()}
                if r["train"].get("n", 0) >= 300 and r["valid"].get("n", 0) >= 80:
                    sc[f"{nm} {en}"] = min(r["train"]["net"], r["valid"]["net"])
        pick = lambda ks: max(ks, key=sc.get) if ks else None      # noqa: E731
        for f, ns in FAMILY.items():
            k = pick([x for x in sc if x.split()[0] in ns])
            if k:
                out["family"][f] = {"name": k, **out["rules"][k], "pass": "net" in out["rules"][k]["test"] and passed(out["rules"][k]["test"])}
        k = pick(list(sc))
        if k:
            out["best"] = {"name": k, **out["rules"][k], "pass": "net" in out["rules"][k]["test"] and passed(out["rules"][k]["test"])}
        res[key] = out
    return res


def run():
    from . import bsdata
    t0 = time.time()
    _state(running=True, msg="读数据", started=market.now().isoformat(timespec="seconds"), finished=None, pid=os.getpid())
    try:
        res = study(bsdata.symbols("b5h"), lambda s: bsdata.load(s, "b5h"), lambda m: _state(msg=m))
        res["meta"]["seconds"] = round(time.time() - t0)
        _paths()[0].write_text(json.dumps(_clean(res), ensure_ascii=False))
        _state(running=False, msg="完成", finished=market.now().isoformat(timespec="seconds"))
    except Exception as e:      # noqa: BLE001
        log.exception("tresearch14 失败")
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
    p = subprocess.Popen(["nice", "-n", "19", sys.executable, "-m", "app.tresearch14"], cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return {"ok": True, "msg": f"开始（低优先级后台进程 {p.pid}）"}


if __name__ == "__main__":
    run()
