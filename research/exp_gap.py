"""高开之后（开盘买）当天收盘、次日收盘的胜率：按高开幅度、昨天是否涨停、位置、放量、大盘环境分组（2026-12-17）。
没有历史竞价量数据，所以只能看“高开”在什么背景下更容易收在开盘价上方；竞价额占比要等 auction 记录攒够再验证。"""
import sys

import numpy as np
import pandas as pd

import exp_hot as H

LOC, FET = "/home/claude/data", "/home/claude/hot_p"


def regime(dates):
    txt = [x for x in open("data_small/sh_regime.txt").read().split("\n") if x.strip() and not x.startswith("#")][-1].split()
    sw = sorted(("20" + t[:2] + "-" + t[2:4] + "-" + t[4:6], t[6]) for t in txt)
    out, cur, j = [], "X", 0
    for d in dates:
        while j < len(sw) and sw[j][0] <= d:
            cur = sw[j][1]
            j += 1
        out.append(cur == "B")
    return np.array(out)


def main():
    W = H.load_panel(LOC, FET)
    dates = W["close"].index
    syms = W["close"].columns
    o, h, l, c = (W[k].to_numpy() for k in ("open", "high", "low", "close"))
    amt, to = W["amt"].to_numpy(), W["to"].to_numpy()
    upc, upo, st = W["up_close"].to_numpy(), W["up_open"].to_numpy(), W["st"].to_numpy()
    T, N = c.shape
    pc = np.vstack([np.full(N, np.nan), c[:-1]])
    gap = o / pc - 1
    roc = c / o - 1
    c1 = np.vstack([c[1:], np.full(N, np.nan)])
    ro1 = c1 / o - 1
    main_b = np.array([s[:2] in ("60", "00") for s in syms])
    # 背景
    age = np.cumsum(~np.isnan(c), axis=0)
    r20 = pc / np.vstack([np.full((21, N), np.nan), c[:-21]]) - 1                  # 到昨天为止 20 日涨幅
    lo250 = pd.DataFrame(c).rolling(250, min_periods=120).min().shift(1).to_numpy()
    hi250 = pd.DataFrame(c).rolling(250, min_periods=120).max().shift(1).to_numpy()
    pos = (pc - lo250) / (hi250 - lo250)                                            # 昨收在一年区间里的位置
    to_y = np.vstack([np.full(N, np.nan), to[:-1]])
    to20 = pd.DataFrame(to).rolling(20, min_periods=10).mean().shift(2).to_numpy()  # 昨天之前 20 日均换手
    vr = to_y / to20                                                                # 昨天放量倍数
    upc_y = np.vstack([np.zeros(N, bool), upc[:-1]])
    mk = np.nanmean(np.where((gap > -0.2) & (gap < 0.2), gap, np.nan), axis=1)      # 当天全市场平均开盘涨跌
    mret = H.market_ew(W).reindex(dates).to_numpy()
    mret_y = np.concatenate([[np.nan], mret[:-1]])
    bull = regime(list(dates))
    ok = (main_b[None, :] & ~st & ~upo & (age > 60) & (gap >= 0.02) & (gap < 0.095) & np.isfinite(roc) & (amt > 3e7))
    ti, si = np.nonzero(ok)
    df = pd.DataFrame({"date": dates[ti], "gap": gap[ti, si], "roc": roc[ti, si], "ro1": ro1[ti, si], "r20": r20[ti, si],
                       "pos": pos[ti, si], "vr": vr[ti, si], "upy": upc_y[ti, si], "mk": mk[ti], "my": mret_y[ti], "bull": bull[ti],
                       "toy": to_y[ti, si]})
    df["yr"] = df.date.str[:4]
    print("事件数", len(df), "期间", df.date.min(), df.date.max(), flush=True)

    def show(name, g):
        a = g.agg(n=("roc", "size"), win=("roc", lambda x: (x > 0).mean()), oc=("roc", "mean"), oc_med=("roc", "median"),
                  o1=("ro1", "mean"), w1=("ro1", lambda x: (x > 0).mean()))
        a["win"] = (a.win * 100).round(1)
        a["w1"] = (a.w1 * 100).round(1)
        for k in ("oc", "oc_med", "o1"):
            a[k] = (a[k] * 100).round(2)
        print(f"\n== {name}\n" + a.to_string(), flush=True)
        a.to_csv(f"results/gap_{name}.csv")

    show("全部", df.groupby(lambda i: "全部"))
    show("高开幅度", df.groupby(pd.cut(df.gap, [0.02, 0.04, 0.06, 0.095], right=False)))
    show("昨天涨停", df.groupby("upy"))
    show("位置_一年区间", df.groupby(pd.cut(df.pos, [-0.01, 0.2, 0.4, 0.6, 0.8, 1.01])))
    show("20日涨幅", df.groupby(pd.cut(df.r20, [-1, -0.1, 0, 0.1, 0.3, 10])))
    show("昨天放量倍数", df.groupby(pd.cut(df.vr, [0, 0.8, 1.5, 3, 100])))
    show("当天全市场平均开盘", df.groupby(pd.cut(df.mk, [-1, -0.005, 0, 0.005, 1])))
    show("昨天大盘等权涨跌", df.groupby(pd.cut(df.my, [-1, -0.02, -0.005, 0.005, 0.02, 1])))
    show("上证年线", df.groupby("bull"))
    show("年份", df.groupby("yr"))
    # 组合：低位 + 昨天没涨停 + 当天大盘不弱
    good = (df.pos < 0.4) & (~df.upy) & (df.mk >= 0) & (df.vr >= 1.5)
    bad = (df.pos > 0.8) & (df.r20 > 0.3)
    show("组合", df.groupby(np.where(good, "低位+昨放量+大盘不弱+非接力", np.where(bad, "高位+20日涨>30%", "其它"))))
    show("组合_分年", df[good].groupby("yr"))
    show("组合_不含2024", df[good & (df.yr != "2024")].groupby(lambda i: "低位+昨放量+大盘不弱+非接力，去掉2024"))
    strong_mk = (df.mk >= 0.005)
    show("大盘高开日_分高开", df[strong_mk].groupby(pd.cut(df[strong_mk].gap, [0.02, 0.04, 0.06, 0.095], right=False)))
    show("大盘高开日_不含2024", df[strong_mk & (df.yr != "2024")].groupby(pd.cut(df[strong_mk & (df.yr != "2024")].gap, [0.02, 0.04, 0.06, 0.095], right=False)))
    show("个股独立高开_大盘平开或低开", df[df.mk < 0.0].groupby(pd.cut(df[df.mk < 0.0].gap, [0.02, 0.04, 0.06, 0.095], right=False)))
    show("接力_昨涨停_分高开", df[df.upy].groupby(pd.cut(df[df.upy].gap, [0.02, 0.04, 0.06, 0.095], right=False)))


if __name__ == "__main__":
    main()
