"""防卖飞规则，按年份看表现（v1 线性分数，S90/B-20）"""
import numpy as np, pandas as pd
from engine import Data, backtest
f=pd.read_parquet("features.parquet"); sc=pd.read_parquet("scores.parquet").score_f10.fillna(0).to_numpy()
m=pd.read_parquet("market.parquet")
m["ma60"]=m.idx.rolling(60).mean(); m["ma120"]=m.idx.rolling(120).mean()
mm=f[["date"]].merge(m[["idx","ma60","ma120","breadth"]],left_on="date",right_index=True,how="left")
mkt_up=((mm.idx>mm.ma60)&(mm.ma60>mm.ma60.shift(1))).fillna(False).to_numpy()  # 注意: shift在合并表上近似, 下面重算
mu=(m.idx>m.ma60)&(m.ma60.diff(5)>0); mkt_up=f.date.map(mu).fillna(False).to_numpy()
mu2=(m.idx>m.ma120); mkt_up2=f.date.map(mu2).fillna(False).to_numpy()
st_up=((f.aclose>f.ma60)&(f.ma60_slope>0.5)).to_numpy()
D=Data(f)
base_s, base_b = sc>=90, sc<=-20
V={"基准(40%机动仓)":dict(ss=base_s),
   "大盘MA60上升不卖":dict(ss=base_s&~mkt_up),
   "大盘在MA120上不卖":dict(ss=base_s&~mkt_up2),
   "个股强上升不卖":dict(ss=base_s&~st_up),
   "卖飞3ATR止损买回":dict(ss=base_s,sl_atr=3),
   "卖飞2ATR止损买回":dict(ss=base_s,sl_atr=2),
   "机动仓20%":dict(ss=base_s,swing_frac=0.2),
}
years=[(str(y),f"{y}-01-01",f"{y}-12-31") for y in range(2016,2024)]
rows=[]
for nm,kw in V.items():
    ss=kw.pop("ss"); r={"方案":nm}
    for y,a,b in years:
        r[y]=round(backtest(D,ss,base_b,a,b,n_tr=1,tp_atr=2,max_days=40,**kw).ann_excess.mean()*100,2)
    r["8年均值"]=round(np.mean([r[y] for y,_,_ in years]),2); r["最差年"]=min(r[y] for y,_,_ in years)
    r["2016-23整体"]=round(backtest(D,ss,base_b,"2016-01-04","2023-12-29",n_tr=1,tp_atr=2,max_days=40,**kw).ann_excess.mean()*100,2)
    rows.append(r); print(r,flush=True)
g=pd.DataFrame(rows); pd.set_option("display.width",250); print(g.to_string(index=False)); g.to_csv("run5.csv",index=False)
# 大盘年度涨跌参考
print((m.idx.resample("YE").last().pct_change()*100).round(1))
