"""精简版事件研究：x=相对股票池超额(按日加权)，a=绝对收益减无条件均值(事件加权，按日期聚类t)"""
import sys, numpy as np, pandas as pd
from features import SIG_T, SIG_B
f = pd.read_parquet("features.parquet")
per = sys.argv[1]
f = f[(f.date>="2016-01-01")&(f.date<="2020-12-31")] if per=="IS" else f[f.date>="2021-01-01"]
f = f.dropna(subset=["atr","pos60","f10"])
f["P_hi"]=(f.pos60>=0.8)&(f.dev20>=1); f["P_lo"]=(f.pos60<=0.2)&(f.dev20<=-1)
f["P_hi2"]=f.dev20>=2; f["P_lo2"]=f.dev20<=-2
base={h:f[f"f{h}"].mean() for h in (5,10,20)}
def st(m,h):
    s=f.loc[m,["date",f"x{h}",f"f{h}"]]
    dx=s.groupby("date")[f"x{h}"].mean(); 
    s=s.assign(a=s[f"f{h}"]-base[h]); da=s.groupby("date").a.sum()
    # 聚类t: 按日期求和后的方差
    ta=s.a.mean()/ (np.sqrt((da**2).sum())/len(s)) if len(s)>30 else np.nan
    return dx.mean()*1e4, dx.mean()/dx.std()*np.sqrt(len(dx)), s.a.mean()*1e4, ta
rows=[]
for side,sigs,pos in (("顶",SIG_T+["P_hi","P_hi2"],"P_hi"),("底",SIG_B+["P_lo","P_lo2"],"P_lo")):
  for s in sigs:
    for flt in ("-","pos"):
      if flt=="pos" and s.startswith("P_"): continue
      m=f[s].astype(bool) & (f[pos] if flt=="pos" else True)
      if m.sum()<50: continue
      r={"side":side,"sig":s,"flt":flt,"n":int(m.sum())}
      for h in (5,10,20):
        x,tx,a,ta=st(m,h); r[f"x{h}"]=round(x,1); r[f"tx{h}"]=round(tx,1); r[f"a{h}"]=round(a,1); r[f"ta{h}"]=round(ta,1)
      rows.append(r)
r=pd.DataFrame(rows); pd.set_option("display.width",250)
print(per); print(r.to_string(index=False)); r.to_csv(f"es2_{per}.csv",index=False)
