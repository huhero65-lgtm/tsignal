"""四个指标用生产代码重算，同一引擎回测：样本内选阈值，样本外与分年检验。"""
import itertools, sys, numpy as np, pandas as pd
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from indicators import compute_all, INDICATORS
from engine import Data, backtest, summarize
p=pd.read_parquet("panel.parquet")
parts=[]
for cd,g in p.groupby("code",sort=False):
    x=g[["date","aopen","ahigh","alow","aclose","amount"]].rename(columns=lambda c:c[1:] if c.startswith("a") and c!="amount" else c)
    r=compute_all(x)
    r["code"]=cd
    parts.append(r[["code","date"]+["score_"+k for k in INDICATORS]])
S=pd.concat(parts,ignore_index=True)
f=pd.read_parquet("features.parquet")
S=f[["code","date"]].merge(S,on=["code","date"],how="left")
old=pd.read_parquet("scores.parquet").score_f10
print("综合分与研究版一致性: corr=",np.corrcoef(S.score_composite.fillna(0),old.fillna(0))[0,1].round(5),
      " max|diff|=",np.nanmax(np.abs(S.score_composite-old)).round(4))
S.to_parquet("scores_all.parquet")
D=Data(f); IS=("2016-01-04","2020-12-31"); OOS=("2021-01-04","2023-12-29")
for k in INDICATORS: print(k, S["score_"+k].describe(percentiles=[.02,.05,.5,.95,.98]).round(1).to_dict())
grids={"composite":([80,90,95],[-20,-40,-60]),"meanrev":([40,50,60,70],[-40,-50,-60,-70]),
       "chan":([30,40,50,60],[-30,-40,-50,-60]),"pattern":([20,25,40,45],[-20,-25,-40])}
rng=np.random.default_rng(7); rows=[]; best={}
for k,(Ss,Bs) in grids.items():
    sc=S["score_"+k].fillna(0).to_numpy(); cand=[]
    for s_,b_ in itertools.product(Ss,Bs):
        r=summarize(backtest(D,sc>=s_,sc<=b_,*IS,n_tr=1,tp_atr=2,sl_atr=2,max_days=40))
        cand.append((r["全部_年化超额均值%"],s_,b_))
    _,s_,b_=max(cand); best[k]=(s_,b_)
    row={"指标":INDICATORS[k][0],"阈值(卖/买)":f"{s_}/{b_}"}
    for per,(a,b) in (("样本内",IS),("样本外",OOS)):
        ss,bb=sc>=s_,sc<=b_
        r=summarize(backtest(D,ss,bb,a,b,n_tr=1,tp_atr=2,sl_atr=2,max_days=40))
        rnd=np.mean([backtest(D,rng.random(len(f))<ss.mean(),rng.random(len(f))<bb.mean(),a,b,n_tr=1,tp_atr=2,sl_atr=2,max_days=40).ann_excess.mean()*100 for _ in range(3)])
        row[per+"年化%"]=r["全部_年化超额均值%"]; row[per+"随机%"]=round(rnd,2); row[per+"跑赢持有"]=r["跑赢持有占比"]
        row[per+"轮/年"]=r["每年轮数"]; row[per+"胜率"]=r["单轮胜率"]
    for y in range(2016,2024):
        row[str(y)]=round(backtest(D,sc>=s_,sc<=b_,f"{y}-01-01",f"{y}-12-31",n_tr=1,tp_atr=2,sl_atr=2,max_days=40).ann_excess.mean()*100,2)
    rows.append(row); print(row,flush=True)
g=pd.DataFrame(rows); pd.set_option("display.width",300); print(g.to_string(index=False)); g.to_csv("backtest_all.csv",index=False)
print(best)
