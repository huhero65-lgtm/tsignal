"""Gemini 给的三套分时做T策略检验（2026-12-24 用户转来）。

跑之前写定，5 分钟K（“3 分钟内收回”“盘口压单”“突发利好”这类 5 分钟K看不出来的条件略去），收盘出信号、下一根开盘成交，每只每天每套一次：
- 一 急跌黄金坑（先买）：9:40–10:15；当天最低离昨收 −3% ～ −5%，近 3 根最低离均价线 ≥ 2%；这根量 < 当天最大一根的 0.6 倍；
  且（近 2 根都不创新低 或 MACD 绿柱缩短）；昨收在 20 日均价上方。卖：碰均价线卖六成、其余到买入前的当天最高或 14:50；止损 = 买入时当天最低再下 1%。
  宽松版：跌 ≥ 2%、离均价线 ≥ 1.5%、不看 20 日均价。
- 二 脉冲反T（先卖）：近 6 根里有一根创新高、高出均价线 ≥ 2.5%、15 分钟涨 ≥ 1.5%、近 3 根量 < 前一波高点那 3 根；这根收盘跌破之前 3 根最低。
  买回：碰到均价线（0.3% 以内）后 MACD 柱回升，或 14:50；止损 = 当天最高再上 1%。宽松版：高出均价线 ≥ 1.5%、不看量。
- 三 尾盘隔日T：到 14:30 七成以上K线在均价线上方；14:35–14:50 缩量（< 当天均量）回踩均价线、离 14:30 跌幅 ≤ 1.5%、大盘当天在涨（代替“板块强势”）→ 买，次日卖；
  反过来（七成在线下、缩量反抽不过、大盘在跌）→ 卖，次日买回。次日出场分 9:30 开盘、9:45 两种。宽松版不看大盘。
- 对照：一、二 = 同一时刻所有股票同方向拿到 14:50；三 = 同一时刻所有股票同方向拿到次日同一时刻。
- b5h 125 只，2020-01 起；没有挑参数，三段都给。达标：2025 年起扣 0.13% 后为正、按天 t（扣成本后）≥ 2、六成月份为正，并且 2020–2024 也为正。
python -m app.tresearch15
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
from .tresearch10 import SF, SLOT, _ema, stat
from .tresearch12 import prep

log = logging.getLogger("tsignal.tresearch15")
A0, A1, T30, T50, N45 = SLOT["09:40"], SLOT["10:15"], SLOT["14:30"], SLOT["14:50"], SLOT["09:45"]
KEYS = ["急跌黄金坑", "急跌黄金坑（宽松）", "脉冲反T", "脉冲反T（宽松）", "尾盘先买 · 次日开盘卖", "尾盘先买 · 次日9:45卖", "尾盘先卖 · 次日开盘买", "尾盘先卖 · 次日9:45买",
        "尾盘先买（宽松）· 次日开盘卖", "尾盘先买（宽松）· 次日9:45卖", "尾盘先卖（宽松）· 次日开盘买", "尾盘先卖（宽松）· 次日9:45买"]


def _paths():
    from . import bsdata
    d = bsdata.folder()
    return d / "tresearch15.json", d / "tresearch15_state.json"


def _state(**kw):
    p = _paths()[1]
    try:
        st = json.loads(p.read_text())
    except Exception:      # noqa: BLE001
        st = {}
    st.update(kw)
    p.write_text(json.dumps(st, ensure_ascii=False))


@njit(cache=False)
def day_run(o, h, l, c, v, hist, pc, ma20, mk):
    """一只票一天（48 根齐全）。返回 (信号根 [6]，收益 [6])：前 4 个是策略一 / 二严格、宽松（当天出场），
    后 2 个只给信号（尾盘先买、先卖，位 1 = 宽松、位 2 = 严格），收益由外面算。"""
    sig = np.full(6, -1); ret = np.full(6, np.nan); grade = np.zeros(2, np.int64); vw = np.empty(48); pv = vv = 0.0
    for i in range(48):
        pv += (h[i] + l[i] + c[i]) / 3 * v[i]; vv += v[i]; vw[i] = pv / vv if vv > 0 else c[i]
    for e in range(2):                                      # 一
        d1, d2 = (.03, .02) if e == 0 else (.02, .015)
        for i in range(A0, A1 + 1):
            lo = l[:i + 1].min(); fall = 1 - lo / pc
            if fall < d1 or (e == 0 and (fall > .05 or not pc >= ma20)):
                continue
            far = False
            for j in range(max(0, i - 2), i + 1):
                far |= l[j] / vw[j] - 1 <= -d2
            calm = v[i] < .6 * v[:i + 1].max()
            hold = (i >= 2 and min(l[i], l[i - 1]) > lo) or (hist[i] < 0 and hist[i] > hist[i - 1])
            if not (far and calm and hold) or h[i] <= l[i] or h[i + 1] <= l[i + 1]:
                continue
            p = o[i + 1]; top = h[:i + 1].max(); stop = lo * .99; left = 1.0; g = 0.0
            for j in range(i + 1, SF + 1):
                if l[j] <= stop:
                    g += left * (min(o[j], stop) / p - 1); left = 0.0
                    break
                w = vw[j - 1]
                if left == 1.0 and p < w and h[j] >= w:
                    g += .6 * (max(o[j], w) / p - 1); left = .4
                if left == .4 and top > p and h[j] >= top:
                    g += left * (max(o[j], top) / p - 1); left = 0.0
                    break
            g += left * (c[SF] / p - 1)
            sig[e] = i; ret[e] = g
            break
    for e in range(2):                                      # 二
        dv = .025 if e == 0 else .015; spike = -99; hi = h[0]; hi_i = 0
        for i in range(1, T30 + 1):
            if h[i] > hi:
                a = max(0, i - 2)
                if i >= 3 and h[i] / vw[i] - 1 >= dv and h[i] / l[a:i + 1].min() - 1 >= .015 and (e == 1 or (i - hi_i >= 3 and v[a:i + 1].sum() < v[max(0, hi_i - 2):hi_i + 1].sum())):
                    spike = i
                hi = h[i]; hi_i = i
            if i < N45 or not (0 < i - spike <= 6) or c[i] >= l[i - 3:i].min() or h[i] <= l[i] or h[i + 1] <= l[i + 1]:
                continue
            p = o[i + 1]; stop = hi * 1.01; g = 1 - c[SF] / p; touched = False
            for j in range(i + 1, SF + 1):
                if h[j] >= stop:
                    g = 1 - max(o[j], stop) / p
                    break
                touched |= l[j] <= vw[j] * 1.003
                if touched and hist[j] > hist[j - 1] and j < SF:
                    g = 1 - o[j + 1] / p
                    break
            sig[2 + e] = i; ret[2 + e] = g
            break
    above = 0
    for i in range(T30 + 1):
        above += c[i] > vw[i]
    avg = v[:T30 + 1].mean()
    for q in range(2):                                      # 三
        if (above if q == 0 else T30 + 1 - above) < .7 * (T30 + 1):
            continue
        for i in range(T30 + 1, T50 + 1):
            if v[i] >= avg or h[i] <= l[i] or h[i + 1] <= l[i + 1]:
                continue
            if q == 0:
                hit = l[i] <= vw[i] * 1.002 and c[i] >= vw[i] * .998 and 0 <= 1 - c[i] / c[T30] <= .015
            else:
                hit = h[i] >= vw[i] * .998 and c[i] <= vw[i] * 1.002 and 0 <= c[i] / c[T30] - 1 <= .015
            if hit:
                sig[4 + q] = i; grade[q] = 2 if (mk[i] > 0) == (q == 0) else 1
                break
    return sig, ret, grade


def cube(x):
    """prep 的结果 → [天, 48, 开高低收量]（只留 48 根齐全的天，其余 nan）。"""
    P = np.full((x["nd"], 48, 5), np.nan)
    P[x["dk"], x["slot"]] = np.column_stack([x["o"], x["h"], x["l"], x["c"], x["v"]])
    P[~np.isfinite(P).all((1, 2))] = np.nan
    return P


def study(symbols, load, progress=lambda s: None):
    X, alld = [], set()
    for si, sym in enumerate(symbols):
        x = prep(load(sym))
        if x["nd"] < 30:
            continue
        dif = _ema(x["c"], 12) - _ema(x["c"], 26); hist = np.full((x["nd"], 48), np.nan); hist[x["dk"], x["slot"]] = dif - _ema(dif, 9)
        P = cube(x); dc = x["c"][x["day0"][1:] - 1]
        ma = np.array([dc[k - 20:k].mean() if k >= 20 else np.nan for k in range(x["nd"])])
        X.append((x["names"], P, hist, x["pc"], ma)); alld |= set(x["names"])
        if si % 20 == 0:
            progress(f"读数据 {si}/{len(symbols)}")
    days = sorted(alld); ix = {d: i for i, d in enumerate(days)}; nd = len(days)
    acc = np.zeros((nd, 48, 5)); cnt = np.zeros((nd, 48, 5))           # 0 大盘；1 拿到 14:50；2 隔夜到次日开盘；3 隔夜到 9:45（先买方向）；4 占位
    for names, P, hist, pc, ma in X:
        di = np.array([ix[d] for d in names]); ok = np.isfinite(pc) & np.isfinite(P[:, 0, 0])
        nx = np.r_[P[1:, 0, 0], np.nan]; n45 = np.r_[P[1:, N45, 3], np.nan]; good = np.r_[ok[1:], False]
        ent = np.full((len(names), 48), np.nan); ent[:, :-1] = P[:, 1:, 0]
        for k, z, w in ((0, P[:, :, 3] / pc[:, None] - 1, ok), (1, P[:, SF, 3][:, None] / ent - 1, ok), (2, nx[:, None] / ent - 1, ok & good), (3, n45[:, None] / ent - 1, ok & good)):
            m = np.isfinite(z) & w[:, None]
            acc[di, :, k] += np.where(m, z, 0); cnt[di, :, k] += m
    mean = acc / np.maximum(cnt, 1); ev = {k: [] for k in KEYS}
    for si, (names, P, hist, pc, ma) in enumerate(X):
        for t in range(20, len(names)):
            if not np.isfinite(pc[t]) or not np.isfinite(P[t, 0, 0]):
                continue
            D = ix[names[t]]; q = P[t]
            s, r, g = day_run(q[:, 0], q[:, 1], q[:, 2], q[:, 3], q[:, 4], hist[t], pc[t], ma[t], mean[D, :, 0])
            for j in range(4):
                if s[j] >= 0:
                    ev[KEYS[j]].append((D, r[j], mean[D, s[j], 1] * (1 if j < 2 else -1)))
            if t + 1 < len(names) and np.isfinite(pc[t + 1]) and np.isfinite(P[t + 1, 0, 0]):
                for z in range(2):
                    if s[4 + z] < 0:
                        continue
                    i = s[4 + z]; p = q[i + 1, 0]; sg = 1 if z == 0 else -1
                    for y, (out, b) in enumerate(((P[t + 1, 0, 0], 2), (P[t + 1, N45, 3], 3))):
                        e = (D, (out / p - 1) * sg, mean[D, i, b] * sg)
                        ev[KEYS[8 + z * 2 + y]].append(e)
                        if g[z] == 2:
                            ev[KEYS[4 + z * 2 + y]].append(e)
        if si % 20 == 0:
            progress(f"回测 {si}/{len(X)}")
    y = np.array(days); res = {"meta": {"symbols": len(X), "first": days[0], "last": days[-1]}, "rules": {}}
    for k, v in ev.items():
        if len(v) < 30:
            res["rules"][k] = {"n": len(v)}
            continue
        d, r, b = (np.array(z) for z in zip(*v)); d = d.astype(int)
        out = {p: stat(d[m], r[m], b[m], days) for p, m in (("train", y[d] < "2024"), ("valid", (y[d] >= "2024") & (y[d] < "2025")), ("test", y[d] >= "2025"))}
        T = out["test"]; out["all"] = stat(d, r, b, days)
        out["pass"] = bool(T.get("net", -1) > 0 and T.get("t_net", 0) >= 2 and T["months_pos"] >= .6 * T["months"] and out["train"].get("net", -1) > 0 and out["valid"].get("net", -1) > 0)
        res["rules"][k] = out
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
        log.exception("tresearch15 失败")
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
    p = subprocess.Popen(["nice", "-n", "19", sys.executable, "-m", "app.tresearch15"], cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return {"ok": True, "msg": f"开始（低优先级后台进程 {p.pid}）"}


if __name__ == "__main__":
    run()
