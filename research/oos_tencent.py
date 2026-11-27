"""真样本外检验（2024-01 ~ 最新）：腾讯日K + 生产指标代码 + 研究回测引擎。

  python research/oos_tencent.py tencent_daily.parquet [研究面板目录]

1. 一致性：2023 年腾讯数据算出的分数 vs 研究面板（真实成交额、后复权）算出的分数。
2. 样本外：2024 年起，5 个指标按线上阈值回测，和同频随机对照比较；分年。
口径与 docs/strategy.md 第 4 节相同（60% 底仓 + 40% 机动仓、次日开盘成交、开盘涨跌停不可成交、费用滑点）。
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "research"))
from indicators import INDICATORS, THRESHOLDS, TRACK_PARAMS, compute_all  # noqa: E402
from engine import Data, backtest, summarize  # noqa: E402


def limit_pct(code, name, date):
    if code.endswith(".BJ"):
        return 0.30
    if "ST" in str(name).upper():
        return 0.05
    if code.startswith("688") or (code.startswith(("300", "301")) and date >= "2020-08-24"):
        return 0.20
    return 0.10


def prepare(t, pool):
    t = t.sort_values(["code", "date"]).reset_index(drop=True)
    t["amount"] = t.vol * 100 * (t.open + t.high + t.low + t.close) / 4
    prev = t.groupby("code").rclose.shift(1)
    pct = np.array([limit_pct(c, n, d) for c, n, d in zip(t.code, t.name, t.date)])
    up = (prev * (1 + pct)).round(2)
    dn = (prev * (1 - pct)).round(2)
    t["open_at_up"] = (t.ropen >= up - 0.005).fillna(False)
    t["open_at_down"] = (t.ropen <= dn + 0.005).fillna(False)
    pc = t.groupby("code").close.shift(1)
    tr = pd.concat([t.high - t.low, (t.high - pc).abs(), (t.low - pc).abs()], axis=1).max(axis=1)
    t["atr"] = tr.groupby(t.code).transform(lambda s: s.rolling(20, min_periods=20).mean())
    t = t.merge(pool[["code", "group"]], on="code")
    parts = []
    for cd, g in t.groupby("code", sort=False):
        r = compute_all(g[["date", "open", "high", "low", "close", "amount"]].reset_index(drop=True))
        r["code"] = cd
        parts.append(r[["code", "date"] + ["score_" + k for k in INDICATORS]])
    S = pd.concat(parts, ignore_index=True)
    t = t.merge(S, on=["code", "date"], how="left")
    t["aopen"], t["aclose"] = t.open, t.close
    t["date"] = pd.to_datetime(t.date)
    return t.sort_values(["code", "date"]).reset_index(drop=True)


def consistency(f, panel_dir):
    """2023-04 ~ 2023-12：腾讯 vs 研究面板。研究面板用生产代码重算（含 chan2）。"""
    p = pd.read_parquet(Path(panel_dir) / "panel.parquet")
    p = p[p.code.isin(f.code.unique()) & (p.date >= "2022-01-01")]
    parts = []
    for cd, g in p.groupby("code", sort=False):
        x = g[["date", "aopen", "ahigh", "alow", "aclose", "amount"]].rename(
            columns={"aopen": "open", "ahigh": "high", "alow": "low", "aclose": "close"})
        x["date"] = x.date.dt.strftime("%Y-%m-%d")
        r = compute_all(x.reset_index(drop=True))
        r["code"] = cd
        parts.append(r[["code", "date"] + ["score_" + k for k in INDICATORS]])
    R = pd.concat(parts, ignore_index=True)
    R["date"] = pd.to_datetime(R.date)
    m = f[["code", "date"] + ["score_" + k for k in INDICATORS]].merge(R, on=["code", "date"], suffixes=("_t", "_r"))
    m = m[(m.date >= "2023-04-01") & (m.date <= "2023-12-29")]
    rows = []
    for k in INDICATORS:
        a, b = m["score_" + k + "_t"].fillna(0), m["score_" + k + "_r"].fillna(0)
        s, bb = THRESHOLDS[k]
        sa, sb = a >= s, b >= s
        ba, bbb = a <= bb, b <= bb
        rows.append({"指标": INDICATORS[k][0], "样本": len(m), "相关系数": round(np.corrcoef(a, b)[0, 1], 3),
                     "平均绝对差": round((a - b).abs().mean(), 2),
                     "顶部区域一致率": round((sa & sb).sum() / max((sa | sb).sum(), 1), 3),
                     "底部区域一致率": round((ba & bbb).sum() / max((ba | bbb).sum(), 1), 3),
                     "顶部天数 腾讯/面板": f"{int(sa.sum())}/{int(sb.sum())}"})
    return pd.DataFrame(rows)


def oos(f, start="2024-01-02", end=None, seeds=5):
    end = end or str(f.date.max().date())
    D = Data(f)
    kw = dict(n_tr=1, tp_atr=TRACK_PARAMS["tp_atr"], sl_atr=TRACK_PARAMS["sl_atr"], max_days=TRACK_PARAMS["max_days"])
    rng = np.random.default_rng(7)
    years = sorted({str(d.year) for d in f.date if str(d.date()) >= start})
    rows = []
    for k in INDICATORS:
        sc = f["score_" + k].fillna(0).to_numpy()
        s, b = THRESHOLDS[k]
        ss, bb = sc >= s, sc <= b
        r = summarize(backtest(D, ss, bb, start, end, **kw))
        rnd = [backtest(D, rng.random(len(f)) < ss.mean(), rng.random(len(f)) < bb.mean(), start, end, **kw).ann_excess.mean() * 100
               for _ in range(seeds)]
        row = {"指标": INDICATORS[k][0], "阈值": f"{s}/{b}", "年化%": r["全部_年化超额均值%"], "随机%": round(np.mean(rnd), 2),
               "随机标准差": round(np.std(rnd), 2), "跑赢持有": r["跑赢持有占比"], "轮/年": r["每年轮数"], "胜率": r["单轮胜率"],
               "大盘%": r["大盘_年化超额均值%"], "中盘%": r["中盘_年化超额均值%"]}
        for y in years:
            row[y] = round(backtest(D, ss, bb, max(start, f"{y}-01-01"), f"{y}-12-31", **kw).ann_excess.mean() * 100, 2)
        rows.append(row)
        print(row, flush=True)
    return pd.DataFrame(rows), start, end


if __name__ == "__main__":
    path = sys.argv[1]
    panel_dir = sys.argv[2] if len(sys.argv) > 2 else "/home/claude/swing"
    pool = pd.read_csv(ROOT / "research/data/pool.csv")
    f = prepare(pd.read_parquet(path), pool)
    f.to_parquet(Path(path).with_name("tencent_features.parquet"))
    pd.set_option("display.width", 250)
    print("== 一致性（2023-04 ~ 2023-12，腾讯 vs 研究面板）")
    C = consistency(f, panel_dir)
    print(C.to_string(index=False))
    print("== 真样本外")
    O, a, b = oos(f)
    print(f"区间 {a} ~ {b}")
    print(O.to_string(index=False))
    C.to_csv(Path(path).with_name("oos_consistency.csv"), index=False)
    O.to_csv(Path(path).with_name("oos_2024.csv"), index=False)
