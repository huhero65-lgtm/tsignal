"""当天 14:30 出信号、当天成交的口径：
- 用收盘价近似 14:30 价格（日线数据限制；14:30 之后的高低点和成交量其实还未知，见下方敏感性测试）
- 模型目标改为 当天收盘 → t+10 收盘 收益；成交价 = 当天收盘价，额外加 0.1% 滑点表示 14:30 与收盘的差
- 当天收盘跌停不能卖、涨停不能买"""
import itertools, numpy as np, pandas as pd
import engine
from engine import Data, backtest, summarize
from composite import make_X
f = pd.read_parquet("features.parquet")
X = make_X(f)
fc10 = f.groupby("code").aclose.shift(-10) / f.aclose - 1
ok = X.notna().all(axis=1) & fc10.notna()
IS = ok & (f.date >= "2016-01-01") & (f.date <= "2020-12-31"); OOS = ok & (f.date >= "2021-01-01")
def fit(Xm, mask, y):
    mu, sd = Xm[mask].mean(), Xm[mask].std(); Z = ((Xm - mu) / sd).fillna(0).to_numpy()
    w = np.linalg.solve(Z[mask].T @ Z[mask] + 1000*np.eye(Z.shape[1]), Z[mask].T @ (y[mask]-y[mask].mean()).to_numpy())
    p = Z @ w; p[~ok.to_numpy()] = np.nan
    qs = np.nanquantile(p[mask.to_numpy()], np.linspace(0,1,201)); s = -np.interp(p, qs, np.linspace(-100,100,201)); s[np.isnan(p)] = 0
    return s, dict(zip(Xm.columns, np.round(w*1e4,1)))
y = fc10.clip(-.3,.3)
s_same, w = fit(X, IS, y)
print("权重(bp/σ):", w)
for nm, m in (("IS", IS), ("OOS", OOS)):
    d = pd.DataFrame({"s": s_same[m.to_numpy()], "r": fc10[m]}); d["q"] = pd.qcut(-d.s, 10, labels=False)
    print(nm, "十分位(按预测由低到高)未来10日收益bp:", (d.groupby("q").r.mean()*1e4).round(0).tolist())
s_old = pd.read_parquet("scores.parquet").score_f10.fillna(0).to_numpy()

D = Data(f)
o_next = f.aopen.to_numpy(np.float64)
o_close = f.groupby("code").aclose.shift(1).fillna(f.aopen).to_numpy()   # 引擎在 j=t+1 取价 → 这里放 t 日收盘
lim_dn = (f.close <= f.down_limit + 0.005); lim_up = (f.close >= f.up_limit - 0.005)
cs_close = (~f.groupby("code")["close"].transform(lambda s: s).pipe(lambda _: lim_dn).groupby(f.code).shift(1).fillna(False).astype(bool)).to_numpy()
cb_close = (~lim_up.groupby(f.code).shift(1).fillna(False).astype(bool)).to_numpy()
cs_open, cb_open = D.can_sell.copy(), D.can_buy.copy()
PER = {"样本内": ("2016-01-04","2020-12-31"), "样本外": ("2021-01-04","2023-12-29")}
rng = np.random.default_rng(3)
def run(mode, sc, S, B, extra_slip):
    if mode == "当天尾盘":
        D.o, D.can_sell, D.can_buy = o_close, cs_close, cb_close
    else:
        D.o, D.can_sell, D.can_buy = o_next, cs_open, cb_open
    out = {}
    for per, (a, b) in PER.items():
        kw = dict(n_tr=1, tp_atr=2, sl_atr=2, max_days=40, slip=0.0005 + extra_slip)
        r = summarize(backtest(D, sc >= S, sc <= B, a, b, **kw))
        rnd = np.mean([backtest(D, rng.random(len(f)) < (sc>=S).mean(), rng.random(len(f)) < (sc<=B).mean(), a, b, **kw).ann_excess.mean()*100 for _ in range(3)])
        out[per] = (r["全部_年化超额均值%"], round(rnd,2), r["跑赢持有占比"], r["每年轮数"])
    return out
rows = []
cases = [("次日开盘(原方案)", "次日开盘", s_old, 0.0), ("当天尾盘+原模型", "当天尾盘", s_old, 0.001), ("当天尾盘+重训模型", "当天尾盘", s_same, 0.001)]
for (name, mode, sc, sl) in cases:
    for S, B in [(90,-20),(90,-60),(95,-60)]:
        o = run(mode, sc, S, B, sl)
        rows.append({"方案": name, "S": S, "B": B, "IS%": o["样本内"][0], "IS随机%": o["样本内"][1], "OOS%": o["样本外"][0], "OOS随机%": o["样本外"][1], "OOS跑赢": o["样本外"][2], "轮/年": o["样本外"][3]})
    print(name, "done", flush=True)
g = pd.DataFrame(rows); g["IS超随机"] = (g["IS%"]-g["IS随机%"]).round(2); g["OOS超随机"] = (g["OOS%"]-g["OOS随机%"]).round(2)
pd.set_option("display.width", 250); print(g.to_string(index=False)); g.to_csv("run6.csv", index=False)
print(g.groupby("方案")[["IS%","OOS%","IS超随机","OOS超随机"]].mean().round(2))
np.save("score_sameday.npy", s_same)
