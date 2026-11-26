"""次日 14:30 操作（≈次日收盘价成交），信号用前一日收盘确认的原模型"""
import numpy as np, pandas as pd, engine
from engine import Data, backtest, summarize
f = pd.read_parquet("features.parquet"); s_old = pd.read_parquet("scores.parquet").score_f10.fillna(0).to_numpy()
D = Data(f); D.o = f.aclose.to_numpy(np.float64)   # j=t+1 用 t+1 收盘价
D.can_sell = ~(f.close <= f.down_limit + .005).to_numpy(); D.can_buy = ~(f.close >= f.up_limit - .005).to_numpy()
rng = np.random.default_rng(5); rows = []
for S, B in [(80,-60),(90,-20),(90,-60),(95,-60)]:
    r = {"S":S,"B":B}
    for per,(a,b) in {"IS":("2016-01-04","2020-12-31"),"OOS":("2021-01-04","2023-12-29")}.items():
        kw = dict(n_tr=1,tp_atr=2,sl_atr=2,max_days=40,slip=0.0015)
        x = summarize(backtest(D, s_old>=S, s_old<=B, a, b, **kw))
        rnd = np.mean([backtest(D, rng.random(len(f))<(s_old>=S).mean(), rng.random(len(f))<(s_old<=B).mean(), a, b, **kw).ann_excess.mean()*100 for _ in range(3)])
        r[per+"%"] = x["全部_年化超额均值%"]; r[per+"随机%"] = round(rnd,2)
    rows.append(r)
print(pd.DataFrame(rows).to_string(index=False))
