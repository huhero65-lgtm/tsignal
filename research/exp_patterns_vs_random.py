"""第一轮：对比几套方案 vs 随机对照，样本内(2016-2020)和样本外(2021-2023)。"""
import numpy as np
import pandas as pd
from engine import Data, backtest, summarize

f = pd.read_parquet("features.parquet")
D = Data(f)
B = lambda s: f[s].fillna(False).to_numpy(bool)
hi = ((f.pos60 >= 0.8) & (f.dev20 >= 1)).to_numpy()
lo = ((f.pos60 <= 0.2) & (f.dev20 <= -1)).to_numpy()
dev = f.dev20.fillna(0).to_numpy(); rsi = f.rsi.fillna(50).to_numpy()

strategies = {
    # 经典形态组合（你提到的那几类）
    "A 经典形态+位置": ((B("T_frac_strong") | B("T_upshadow") | B("T_volfall") | B("T_engulf")) & hi,
                     (B("B_frac_strong") | B("B_dnshadow") | B("B_volrise_q") | B("B_engulf")) & lo),
    "A2 缠论分型+位置": (B("T_chan") & hi, B("B_chan") & lo),
    # 事件研究里较稳定的信号
    "C 超买超卖+背离": (B("T_rsi") | B("T_voldiv") | B("T_maxvol") | (dev >= 2.5),
                    B("B_rsi") | (dev <= -2.5)),
    # 纯均值回归（偏离 MA20 的 ATR 倍数）
    "D 偏离±2ATR": (dev >= 2, dev <= -2),
}
rng = np.random.default_rng(0)
rows = []
for per, (s, e) in {"样本内": ("2016-01-04", "2020-12-31"), "样本外": ("2021-01-04", "2023-12-29")}.items():
    for name, (ss, bs) in strategies.items():
        for exit_name, kw in {"信号买回": dict(max_days=60),
                              "信号+止盈止损": dict(tp_atr=2, sl_atr=2, max_days=30)}.items():
            r = backtest(D, ss, bs, s, e, **kw)
            rows.append({"区间": per, "出场": exit_name, **summarize(r, name)})
            # 随机对照：同样的卖出/买入频率
            ps, pb = ss.mean(), bs.mean()
            rs = []
            for seed in range(3):
                rr = backtest(D, rng.random(len(f)) < ps, rng.random(len(f)) < pb, s, e, **kw)
                rs.append(rr.ann_excess.mean() * 100)
            rows[-1]["随机对照%"] = round(np.mean(rs), 2)
        print(rows[-1], flush=True)
res = pd.DataFrame(rows)
pd.set_option("display.width", 250)
print(res.to_string(index=False))
res.to_csv("run1.csv", index=False)
