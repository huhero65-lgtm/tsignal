"""双涨停 + 三低一高（2026-12-09，用户补充：多看低价、低位、低市值、高换手）。
事件、买卖点同 exp_dbl（推荐方案：牛市挂一板中位 / 熊市挂起点；止损起点 −7%，二板收盘价先卖一半，10 天时间止损）。
三低一高（都在起点那天 = 第一板前一天看）：
  低价   不复权收盘价 ≤ 10 元（另看当天全市场价格最低 30%）
  低位   同 exp_dbl：近 120 日区间下 40% 且前 60 日涨幅 ≤ 20%
  低市值 流通市值当天全市场最低 30%（另看 ≤ 50 亿）
  高换手 两个板里最大换手 ≥ 10%
流通市值 = 流通股本 × 不复权收盘；2024 年以后的流通股本为估算，价格用腾讯前复权（离现在越近越接近不复权）。
  python research/exp_dbl3.py 本地数据目录 拉取数据目录 输出目录
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exp_hot as H  # noqa: E402
import exp_dbl as D  # noqa: E402


def raw_panel(local, fetched, dates, syms):
    cols = ["date", "code", "close", "amount", "vwap", "turnover"]
    a = pd.concat([pd.read_parquet(f, columns=cols) for f in sorted(Path(local).glob("daily_20*.parquet"))], ignore_index=True)
    a["date"] = pd.to_datetime(a.date).dt.strftime("%Y-%m-%d")
    a["fs"] = (a.amount.astype(float) / a.vwap.astype(float)) / (a.turnover.astype(float) / 100)
    fs0 = a[a.date >= "2023-12-20"].groupby("code").fs.median()
    a = a.rename(columns={"code": "symbol"})
    a["fcap"] = a.fs * a.close.astype(float)
    b = pd.concat([pd.read_parquet(f) for f in sorted(Path(fetched).glob("stocks_2024*.parquet"))], ignore_index=True)
    b = b[(b.date > "2023-12-29") & (b.date <= H.END)].drop_duplicates(["symbol", "date"])
    fs1 = pd.read_parquet(Path(fetched) / "floats.parquet").set_index("symbol").float_shares
    w = ((pd.to_datetime(b.date) - pd.Timestamp("2023-12-29")).dt.days / (pd.Timestamp(H.END) - pd.Timestamp("2023-12-29")).days).clip(0, 1)
    f0, f1 = b.symbol.map(fs0).astype(float), b.symbol.map(fs1).astype(float)
    b["fs"] = np.where(f0.notna() & f1.notna(), f0 + (f1 - f0) * w, np.where(f0.notna(), f0, f1))
    b["fcap"] = b.fs * b.close
    d = pd.concat([a[["date", "symbol", "close", "fcap"]], b[["date", "symbol", "close", "fcap"]]], ignore_index=True)
    rc = d.pivot(index="date", columns="symbol", values="close").reindex(index=dates, columns=syms)
    fc = d.pivot(index="date", columns="symbol", values="fcap").reindex(index=dates, columns=syms)
    return rc, fc


def main(local, fetched, out):
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    W = H.load_panel(local, fetched)
    mret = H.market_ew(W)
    dates, syms = W["close"].index, W["close"].columns
    E = D.find_events(W, D.regime(list(dates)))
    rc, fc = raw_panel(local, fetched, dates, syms)
    prk = rc.rank(axis=1, pct=True).to_numpy()
    crk = fc.rank(axis=1, pct=True).to_numpy()
    RC, FC = rc.to_numpy(), fc.to_numpy()
    d0 = E.d1 - 1
    E["price"] = RC[d0, E.j]; E["fcap_yi"] = FC[d0, E.j] / 1e8
    E["p_rank"] = prk[d0, E.j]; E["c_rank"] = crk[d0, E.j]
    E["lowp"] = E.price <= 10
    E["lowp_r"] = E.p_rank <= 0.3
    E["lowc"] = E.c_rank <= 0.3
    E["lowc50"] = E.fcap_yi <= 50
    E["hito"] = np.maximum(E.to1, E.to2) >= 10
    E["sdyg"] = E.lowp & E.low & E.lowc & E.hito
    E.drop(columns=["j"]).to_csv(out / "dbl3_events.csv", index=False, encoding="utf-8-sig")
    S = D.Sim(W, mret)
    sets = {
        "全部两连板": E.index == E.index,
        "低价（≤10元）": E.lowp, "低价（全市场最低30%）": E.lowp_r, "低位": E.low,
        "低市值（最低30%）": E.lowc, "低市值（≤50亿）": E.lowc50, "高换手（板上≥10%）": E.hito,
        "三低（价≤10·低位·市值最低30%）": E.lowp & E.low & E.lowc,
        "三低一高": E.sdyg,
        "三低一高（市值≤50亿）": E.lowp & E.low & E.lowc50 & E.hito,
        "三低一高 + 涨速": E.sdyg & E.fast,
        "低价+低市值+高换手（不看位置）": E.lowp & E.lowc & E.hito,
    }
    res, groups = [], []
    for nm, m in sets.items():
        for kwn, kw in (("推荐卖法", dict(stop=0.07, tgt="C2", tmax=10)), ("固定10天", dict(hold=10))):
            rs = []
            for ev in E[m].itertuples():
                r = S.trade(ev, "牛市中位/熊市起点", **kw)
                if r:
                    rs.append({**r, "date": ev.date, "bull": ev.bull})
            R = pd.DataFrame(rs)
            st = D.stats(R, f"{nm}｜{kwn}")
            st["事件数"] = int(m.sum()); st["成交率"] = len(R) / max(int(m.sum()), 1)
            res.append(st)
            if kwn == "推荐卖法" and nm in ("三低一高", "三低（价≤10·低位·市值最低30%）", "全部两连板") and len(R):
                for v, g in R.groupby("bull"):
                    groups.append({"分组": f"{nm}｜{'牛市' if v else '熊市'}", **{k: x for k, x in D.stats(g, '').items() if k != '方案'}})
    Sm = pd.DataFrame(res)
    Sm.to_csv(out / "dbl3_summary.csv", index=False, encoding="utf-8-sig")
    pd.set_option("display.width", 320); pd.set_option("display.max_columns", 20); pd.set_option("display.max_rows", 60)
    print(Sm.round(4).to_string(index=False))
    G = pd.DataFrame(groups)
    G.to_csv(out / "dbl3_groups.csv", index=False, encoding="utf-8-sig")
    print(G.round(4).to_string(index=False))


if __name__ == "__main__":
    main(*sys.argv[1:4])
