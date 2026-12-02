"""自选股 15 分钟三买扫描（2026-12-02）：腾讯 15 分钟线最近 320 根（约 20 个交易日，不复权），
按严格缠论（research/chan_strict.py，笔级别中枢）逐根回放，找三类买点，并看现在的状态。在 GitHub Actions 上跑。

  python research/scan_3buy.py 输出目录 600519.SH 000001.SZ ...

状态分四种：
- 已出三买：最近 2 个交易日（32 根）内出现三买，且现价仍在中枢上沿 ZG 之上（三买还成立）
- 三买已失效：出现过三买，但之后跌回中枢（跌破 ZG）
- 突破后回踩中：最近一个中枢已被向上突破，现在正在回调、还没跌回中枢，也还没确认——可能形成三买
- 无：其他
输出：result.csv、每只有三买或回踩中的股票一张图（PNG）。
"""
import sys
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
import chan_strict as CS  # noqa: E402

URL = "https://ifzq.gtimg.cn/appstock/app/kline/mkline"
HTTP = httpx.Client(timeout=15, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"})
RECENT = 32


DAY_URL = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"


def fetch(sym, tf="m15"):
    """tf: m15 / m30 / m60（腾讯分钟线 320 根）或 day（前复权日线 320 根）。"""
    code, ex = sym.split(".")
    key = ex.lower() + code
    for _ in range(3):
        try:
            if tf == "day":
                js = HTTP.get(DAY_URL, params={"param": f"{key},day,,,320,qfq"}).json()
                d = js["data"][key]
                rows = [(str(x[0]).replace("-", ""), float(x[1]), float(x[3]), float(x[4]), float(x[2])) for x in (d.get("qfqday") or d.get("day") or [])]
                q = (d.get("qt") or {}).get(key) or []
                return pd.DataFrame(rows, columns=["dt", "open", "high", "low", "close"]), (q[1] if len(q) > 1 else sym)
            js = HTTP.get(URL, params={"param": f"{key},{tf},,320"}).json()
            d = js["data"][key]
            rows = [(str(x[0]), float(x[1]), float(x[3]), float(x[4]), float(x[2])) for x in d.get(tf) or []]
            q = (d.get("qt") or {}).get(key) or []
            name = q[1] if len(q) > 1 else sym
            return pd.DataFrame(rows, columns=["dt", "open", "high", "low", "close"]), name
        except Exception:      # noqa: BLE001
            continue
    return pd.DataFrame(), sym


def scan(df, level="bi", recent=RECENT):
    h, l, c = (df[k].to_numpy(float) for k in ("high", "low", "close"))
    events, S = CS.replay(h, l, c, level=level, window=400, gap=4)
    n = len(c)
    buys = [e for e in events if e[1] == 3]
    pts = S.pts[-400:]
    units = CS.stroke_units(pts) if level == "bi" else CS.segment_units(pts, CS.segments(pts))
    H = CS.hubs(units)
    last = c[-1]
    out = {"bars": n, "close": last, "status": "无", "when": "", "zg": None, "zd": None, "stop": None, "note": ""}
    if buys:
        i, code, stop, name, flags, endk = buys[-1]
        # 这个三买对应的中枢：ZG ≈ stop
        zg = stop
        broke = (l[endk:] < zg).any() if endk < n else False
        # 前面有没有一买 / 类一买 / 二买（在最近一次一卖、类一卖之后）：区分“反转后的第一个三买”和“中继 / 反弹里的三买”
        before = [e for e in events if e[0] <= i and e is not buys[-1]]
        lb = max([e[0] for e in before if e[1] in (1, 4, 2)], default=-1)
        ls = max([e[0] for e in before if e[1] in (-1, -4)], default=-1)
        out["pre12"] = "有" if lb > ls else "无"
        if n - 1 - i <= recent:
            out.update(when=str(df.dt.iat[endk]), zg=zg, stop=zg, depth=round((l[endk] / zg - 1) * 100, 1))
            if broke or last < zg:
                out["status"] = "三买已失效"
                out["note"] = "确认后又跌回中枢上沿下方"
            else:
                out["status"] = "已出三买"
                out["note"] = f"现价比中枢上沿高 {(last / zg - 1) * 100:.1f}%"
        out["last3"] = str(df.dt.iat[endk])
    if out["status"] == "无" and H:
        hb = H[-1]
        if hb["leave"] is not None and hb["dir"] in (1, -1):
            leave = units[hb["leave"]]
            if leave["dir"] == 1 and leave["p1"] > hb["zg"] and units[-1]["dir"] == -1 and last > hb["zg"]:
                out.update(status="突破后回踩中", zg=hb["zg"], zd=hb["zd"],
                           note=f"中枢 {hb['zd']:.2f}~{hb['zg']:.2f}，现价离上沿 {(last / hb['zg'] - 1) * 100:+.1f}%，回踩不破 {hb['zg']:.2f} 再起来才算三买")
    return out, events, S, H, units


def plot(df, name, sym, res, S, H, units, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    for f in ("Noto Sans CJK SC", "Noto Sans CJK JP", "WenQuanYi Zen Hei"):
        if any(f in x.name for x in font_manager.fontManager.ttflist):
            plt.rcParams["font.sans-serif"] = [f]
            break
    plt.rcParams["axes.unicode_minus"] = False
    k0 = max(0, len(df) - 160)
    d = df.iloc[k0:].reset_index(drop=True)
    fig, ax = plt.subplots(figsize=(11, 5.2), dpi=130)
    for i, r in d.iterrows():
        col = "#D93025" if r.close >= r.open else "#188038"
        ax.plot([i, i], [r.low, r.high], color=col, lw=0.7)
        ax.add_patch(plt.Rectangle((i - 0.3, min(r.open, r.close)), 0.6, max(abs(r.close - r.open), 1e-6), color=col))
    xs = [p[2] - k0 for p in S.pts if p[2] >= k0]
    ys = [p[1] for p in S.pts if p[2] >= k0]
    ax.plot(xs, ys, color="#1A73E8", lw=1.2, label="笔")
    for hb in H:
        a, b = units[hb["k0"]]["i0"] - k0, units[hb["k1"]]["i1"] - k0
        if b < 0:
            continue
        ax.add_patch(plt.Rectangle((max(a, 0), hb["zd"]), b - max(a, 0), hb["zg"] - hb["zd"], fill=True, alpha=0.12, color="#E37400"))
        ax.text(max(a, 0) + 1, hb["zg"], f"中枢 {hb['zd']:.2f}~{hb['zg']:.2f}", fontsize=8, va="bottom", color="#B06000")
    if res.get("when"):
        j = int(np.flatnonzero(d.dt.to_numpy() == res["when"])[0]) if (d.dt == res["when"]).any() else None
        if j is not None:
            ax.scatter([j], [d.low.iat[j]], s=90, color="#D93025", zorder=5)
            ax.annotate("三买", (j, d.low.iat[j]), xytext=(j + 3, d.low.iat[j] - (d.high.max() - d.low.min()) * 0.06),
                        fontsize=11, color="#D93025", arrowprops=dict(arrowstyle="->", color="#D93025"))
    if res.get("zg"):
        ax.axhline(res["zg"], color="#888", lw=0.8, ls="--")
    step = max(1, len(d) // 8)
    ax.set_xticks(range(0, len(d), step))
    ax.set_xticklabels([str(x)[4:8] + " " + str(x)[8:12] for x in d.dt.iloc[::step]], fontsize=8)
    ax.set_title(f"{name} {sym[:6]}  15分钟  {res['status']}", fontsize=12)
    ax.grid(alpha=0.2)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def main(out, syms):
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    rows = []
    for sym in syms:
        df, name = fetch(sym)
        if len(df) < 60:
            rows.append({"symbol": sym, "name": name, "status": "数据不足"})
            continue
        res, events, S, H, units = scan(df)
        threes = [(str(df.dt.iat[e[5]]), round(e[2], 2)) for e in events if e[1] == 3][-3:]
        rows.append({"symbol": sym, "name": name, "last_bar": df.dt.iat[-1], **{k: v for k, v in res.items()},
                     "recent3": "；".join(f"{t[:8]} {t[8:12]} 上沿{z}" for t, z in threes)})
        if res["status"] in ("已出三买", "突破后回踩中", "三买已失效"):
            plot(df, name, sym, res, S, H, units, out / f"{sym[:6]}_{name}.png")
        print(sym, name, res["status"], res.get("note", ""), flush=True)
    pd.DataFrame(rows).to_csv(out / "result.csv", index=False, encoding="utf-8-sig")


def matrix(out, syms):
    """每只股票 × 周期（15/30/60 分钟、日线）× 级别（笔中枢 / 线段中枢）的三买状态。最近 = 最近 2 个交易日内（日线 5 天）。"""
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    per_day = {"m15": 16, "m30": 8, "m60": 4, "day": 1}
    rows = []
    for sym in syms:
        for tf in ("m15", "m30", "m60", "day"):
            df, name = fetch(sym, tf)
            if len(df) < 60:
                rows.append({"symbol": sym, "name": name, "tf": tf, "status": "数据不足"}); continue
            for level in ("bi", "seg"):
                rec = per_day[tf] * (5 if tf == "day" else 2)
                res, events, S, H, units = scan(df, level, rec)
                n3 = sum(1 for e in events if e[1] == 3)
                rows.append({"symbol": sym, "name": name, "tf": tf, "level": level, "bars": len(df), "last": df.dt.iat[-1],
                             "status": res["status"], "when": res.get("when", ""), "zg": res.get("zg"), "depth": res.get("depth"),
                             "close": df.close.iat[-1], "n3_total": n3, "pre12": res.get("pre12", "")})
                if res["status"] in ("已出三买", "突破后回踩中") and level == "seg":
                    plot(df, name, sym, {**res, "status": f"{tf} 线段中枢 {res['status']}"}, S, H, units, out / f"{sym[:6]}_{tf}_seg.png")
        print(sym, flush=True)
    pd.DataFrame(rows).to_csv(out / "matrix.csv", index=False, encoding="utf-8-sig")


if __name__ == "__main__":
    if sys.argv[1] == "--matrix":
        matrix(sys.argv[2], sys.argv[3:])
    else:
        main(sys.argv[1], sys.argv[2:])
