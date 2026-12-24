"""公开研究里的几种日内 / 隔夜规律，拿来做T够不够成本（2026-12-24 用户：“分析外面一般成熟的方案”）。

来源：A 股隔夜收益平均为负（T+1 折价）、开盘头半小时反转、日内动量（隔夜 + 前面的涨跌预测尾盘）。
跑之前写定，b5h 125 只，每只每天一次，不带止损（只看规律本身够不够大）：
- 隔夜：14:50 卖（14:55 那根开盘成交），次日开盘 / 10:00 买回；按当天到 14:50 的涨跌把当天的票分五组。
- 头半小时 / 全天：9:35 买（第一根走完），10:00 / 14:50 卖；按开盘跳空分五组。
- 尾盘：14:00 买（14:05 那根开盘成交），收盘卖；按昨收到 14:00 的涨跌分五组。
每一组都算“先买”和“先卖”两个方向。2020–2023、2024 两段较差的净收益最高的那条去 2025 年起检验。
达标：检验期扣 0.13% 后为正、按天 t（扣成本后）≥ 2、六成月份为正。
python -m app.tresearch16
"""
import json
import logging
import os
import sys
import time

import numpy as np

from . import market
from .tresearch7 import _clean
from .tresearch10 import SLOT, stat
from .tresearch12 import prep
from .tresearch15 import cube

log = logging.getLogger("tsignal.tresearch16")
T1000, T1400, T1450 = SLOT["10:00"], SLOT["14:00"], SLOT["14:50"]


def _paths():
    from . import bsdata
    d = bsdata.folder()
    return d / "tresearch16.json", d / "tresearch16_state.json"


def _state(**kw):
    p = _paths()[1]
    try:
        st = json.loads(p.read_text())
    except Exception:      # noqa: BLE001
        st = {}
    st.update(kw)
    p.write_text(json.dumps(st, ensure_ascii=False))


def trades(P, pc):
    """一只票：{做法: (先买方向的毛收益, 分组用的量)}，每天一个，做不了为 nan。"""
    n = len(P); f = lambda s: np.where(P[:, s, 1] > P[:, s, 2], P[:, s, 0], np.nan)      # noqa: E731  一字的那根不做
    nx = lambda x: np.r_[x[1:], np.nan]      # noqa: E731
    ok = np.isfinite(pc); nok = np.r_[ok[1:], False]
    c = lambda s: P[:, s, 3]      # noqa: E731
    g = P[:, 0, 0] / pc - 1; late = f(T1450 + 1); aft = f(T1400 + 1); first = np.where(P[:, 1, 1] > P[:, 1, 2], c(0), np.nan)
    out = {"隔夜 14:50→次日开盘": (np.where(nok, nx(P[:, 0, 0]), np.nan) / late - 1, c(T1450) / pc - 1),
           "隔夜 14:50→次日10:00": (np.where(nok, nx(c(T1000)), np.nan) / late - 1, c(T1450) / pc - 1),
           "9:35→10:00": (c(T1000) / first - 1, g), "9:35→14:50": (c(T1450) / first - 1, g),
           "14:00→收盘": (c(47) / aft - 1, c(T1400) / pc - 1)}
    return {k: (np.where(ok, r, np.nan), q) for k, (r, q) in out.items()} if n else {}


def study(symbols, load, progress=lambda s: None):
    rows, alld = [], set()
    for si, s in enumerate(symbols):
        x = prep(load(s))
        if x["nd"] < 30:
            continue
        rows.append((x["names"], trades(cube(x), x["pc"]))); alld |= set(x["names"])
        if si % 20 == 0:
            progress(f"读数据 {si}/{len(symbols)}")
    days = sorted(alld); ix = {d: i for i, d in enumerate(days)}; y = np.array(days)
    sp = {"train": y < "2024", "valid": (y >= "2024") & (y < "2025"), "test": y >= "2025"}
    res = {"meta": {"symbols": len(rows), "first": days[0], "last": days[-1]}, "rules": {}}; best = None
    for k in rows[0][1]:
        R = np.full((len(days), len(rows)), np.nan); Q = R.copy()
        for j, (nm, t) in enumerate(rows):
            i = [ix[d] for d in nm]; R[i, j], Q[i, j] = t[k]
        ok = np.isfinite(R) & np.isfinite(Q); Q[~ok] = np.nan
        rk = np.argsort(np.argsort(np.where(ok, Q, np.inf), 1), 1) / np.maximum(ok.sum(1), 1)[:, None]
        big = ok.sum(1) >= min(30, len(rows)); grp = np.where(ok & big[:, None], np.minimum((rk * 5).astype(int), 4), -1); base = np.nanmean(np.where(ok, R, np.nan), 1) if ok.any(1).all() else np.array([r[o].mean() if o.any() else 0 for r, o in zip(R, ok)])
        for g in (-1, 0, 1, 2, 3, 4):
            m = grp >= 0 if g < 0 else grp == g
            d, j = np.nonzero(m); r = R[d, j]
            for sg, lab in ((1, "先买"), (-1, "先卖")):
                nm = f"{k} · {lab} · {'全部' if g < 0 else ['跌最多', '偏跌', '中间', '偏涨', '涨最多'][g]}"
                out = res["rules"][nm] = {p: stat(d[w[d]], sg * r[w[d]], sg * base[d[w[d]]], days) for p, w in sp.items()}
                a, b = out["train"].get("net"), out["valid"].get("net")
                if a is not None and b is not None and (best is None or min(a, b) > best[0]):
                    best = (min(a, b), nm)
        progress(k)
    if best:
        t = res["rules"][best[1]]["test"]
        res["best"] = {"name": best[1], **res["rules"][best[1]], "pass": bool(t.get("net", -1) > 0 and t.get("t_net", 0) >= 2 and t["months_pos"] >= .6 * t["months"])}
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
        log.exception("tresearch16 失败")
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
    p = subprocess.Popen(["nice", "-n", "19", sys.executable, "-m", "app.tresearch16"], cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return {"ok": True, "msg": f"开始（低优先级后台进程 {p.pid}）"}


if __name__ == "__main__":
    run()
