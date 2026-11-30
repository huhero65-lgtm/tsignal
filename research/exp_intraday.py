"""分时挑买卖点（2026-11-30）：缠论 v2 出信号后，次日用 5 分钟线挑成交价，和"次日开盘价成交"比。

  python research/exp_intraday.py 5分钟线.parquet

数据：自选 10 只 baostock 前复权日K（/home/claude/w10/bao_daily.parquet）和 5 分钟线（2019 年起）。
做法：按线上规则（阈值 40/−40，止盈 2 / 止损 1.5 倍 ATR，最长 15 天）在日K上回放，得到每一笔成交（开仓、平仓，
卖出或买入）及成交日。每种分时规则只改成交价，不改买卖的日子，所以每笔的改善可以直接相加：
卖出改善 = 成交价 / 开盘价 − 1，买入改善 = 1 − 成交价 / 开盘价（买得更便宜为正）。
"年降成本变化" = 机动仓 25% × 每年各笔改善之和。另用随机日子的同方向成交做对照，区分"信号日特有"和"普遍规律"。

规则（卖出；买入镜像）：
- 开盘价（现行）
- 10:00 价、收盘价
- 均价线：09:35 之后第一次 5 分钟收盘 ≥ 当日分时均价时卖，否则收盘卖
- 挂单：开盘价 +0.5% / +1% / +2% 挂卖单，盘中最高价碰到就按挂单价成交，否则收盘卖
- 冲高回落：10:00 之后，价格从当日最高回落 1% 时卖，否则收盘卖
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
import exp_chip as X  # noqa: E402
from engine2 import run_pairs  # noqa: E402

RULES = ["开盘价（现行）", "10:00 价", "收盘价", "均价线", "挂单 0.5%", "挂单 1%", "挂单 2%", "冲高回落 1%"]


def exec_prices(m, sell):
    """m: 当天 5 分钟线（按时间排序）。返回 {规则: 成交价}。sell=True 卖出，False 买入（镜像）。"""
    o = m.open.iloc[0]; c = m.close.to_numpy(); h = m.high.to_numpy(); l = m.low.to_numpy(); t = m.time.to_numpy()
    vol = m.volume.to_numpy(); amt = m.amount.to_numpy()
    # 分时均价：用每根 5 分钟的典型价（前复权）按成交量加权，只用到当时为止的数据
    # （baostock 成交额是不复权的，不能直接除；早先用收盘价换算比例，带了未来信息，已改）
    typ = (h + l + c) / 3
    vw = np.cumsum(typ * vol) / np.maximum(np.cumsum(vol), 1)
    out = {"开盘价（现行）": o, "收盘价": c[-1]}
    i10 = np.flatnonzero(t >= "1000")
    out["10:00 价"] = c[i10[0]] if len(i10) else c[-1]
    ok = (t >= "0935") & ((c >= vw) if sell else (c <= vw))
    out["均价线"] = c[np.flatnonzero(ok)[0]] if ok.any() else c[-1]
    for x, nm in ((0.005, "挂单 0.5%"), (0.01, "挂单 1%"), (0.02, "挂单 2%")):
        lim = o * (1 + x) if sell else o * (1 - x)
        hit = (h.max() >= lim) if sell else (l.min() <= lim)
        out[nm] = lim if hit else c[-1]
    px = c[-1]
    ext = h[0] if sell else l[0]
    for j in range(len(c)):
        ext = max(ext, h[j]) if sell else min(ext, l[j])
        if t[j] >= "1000" and ((sell and c[j] <= ext * 0.99) or (not sell and c[j] >= ext * 1.01)):
            px = c[j]; break
    out["冲高回落 1%"] = px
    return out


def main(min5_path):
    watch = X.watch_data()
    m5 = pd.read_parquet(min5_path)
    m5 = m5[m5.volume > 0]
    by = {k: g.sort_values("time") for k, g in m5.groupby(["code", "date"])}
    rows = []
    rng = np.random.default_rng(1)
    for code, A in watch.items():
        ii = np.flatnonzero(A["day"] >= A["first_ok"]); st, en = int(ii[0]), int(ii[-1]) + 1
        k, op, cl, r, rs = run_pairs(A["o"], A["c"], A["atr"], A["F"]["chan_v2"], A["can_sell"], A["can_buy"], A["stamp"],
                                     40, -40, 2.0, 1.5, 15, True, True, st, en)
        legs = []
        for kind, a, b in zip(k, op, cl):
            legs.append((a, kind == -1, "开仓")); legs.append((b, kind != -1, "平仓"))   # 正T 开仓卖、平仓买
        # 随机对照：同样数量、同样方向，随机挑日子
        days_ok = np.arange(st + 1, en)
        rnd = [(int(rng.choice(days_ok)), s, "随机") for _, s, _ in legs]
        for i, sell, role in legs + rnd:
            d = A["day"][i]
            m = by.get((code, d))
            if m is None or len(m) < 40:
                continue
            if abs(m.open.iloc[0] / A["o"][i] - 1) > 0.002:      # 5 分钟线和日K对不上（复权差异等）就跳过
                continue
            px = exec_prices(m, sell)
            base = px["开盘价（现行）"]
            row = {"code": code, "date": d, "year": d[:4], "role": role, "side": "卖出" if sell else "买入", "group": A["group"]}
            for nm, p in px.items():
                row[nm] = (p / base - 1) if sell else (1 - p / base)
            rows.append(row)
    R = pd.DataFrame(rows)
    R.to_csv("/home/claude/w10/intraday_legs.csv", index=False)
    yrs = sum((len(np.flatnonzero(A["day"] >= A["first_ok"]))) / 242 for A in watch.values())
    sig = R[R.role != "随机"]; rnd = R[R.role == "随机"]
    print(f"信号成交 {len(sig)} 笔，随机 {len(rnd)} 笔，合计 {yrs:.1f} 只·年", flush=True)
    out = []
    for nm in RULES:
        out.append({"规则": nm, "每笔平均改善%": sig[nm].mean() * 100, "胜率%": (sig[nm] > 0).mean() * 100,
                    "年降成本变化": 0.25 * sig[nm].sum() / yrs * 100,
                    "卖出笔%": sig[sig.side == "卖出"][nm].mean() * 100, "买入笔%": sig[sig.side == "买入"][nm].mean() * 100,
                    "随机日%": rnd[nm].mean() * 100,
                    "2019-22%": sig[sig.year <= "2022"][nm].mean() * 100, "2023-26%": sig[sig.year >= "2023"][nm].mean() * 100})
    O = pd.DataFrame(out).round(3)
    pd.set_option("display.width", 250); print(O.to_string(index=False))
    O.to_csv("/home/claude/w10/intraday_results.csv", index=False)


if __name__ == "__main__":
    main(sys.argv[1])
