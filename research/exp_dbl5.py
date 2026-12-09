"""双涨停 + 三低 + 放量倍数分档（用户：涨停当天应该也会放量）。原 exp_dbl4：双涨停 + 三低（用户定义：价 ≤ 10 元、低位、市值 ≤ 200 亿）+ 板上换手分档；买点 / 持有天数对比（2026-12-09）。总市值 2023 年以前用本地 total_mv（元），之后用流通市值近似。在 research 目录下运行。"""
import sys; sys.path.insert(0,'.')
from pathlib import Path
import numpy as np, pandas as pd
import exp_hot as H, exp_dbl as D, exp_dbl3 as D3
W=H.load_panel('/home/claude/data','/home/claude/hot_p'); mret=H.market_ew(W)
dates,syms=W['close'].index,W['close'].columns
E=D.find_events(W,D.regime(list(dates)))
rc,fc=D3.raw_panel('/home/claude/data','/home/claude/hot_p',dates,syms)
a=pd.concat([pd.read_parquet(f,columns=['date','code','total_mv']) for f in sorted(Path('/home/claude/data').glob('daily_20*.parquet'))])
a['date']=pd.to_datetime(a.date).dt.strftime('%Y-%m-%d')
tm=a.pivot(index='date',columns='code',values='total_mv').reindex(index=dates,columns=syms)   # 单位：元
TM=tm.to_numpy(); FC=fc.to_numpy(); RC=rc.to_numpy(); d0=(E.d1-1).to_numpy(); jj=E.j.to_numpy()
cap=np.where(np.isfinite(TM[d0,jj]),TM[d0,jj],FC[d0,jj])/1e8      # 2023 年以前总市值，之后用流通市值近似
E['cap']=cap; E['lowp']=RC[d0,jj]<=10; E['lowc']=E.cap<=200
TO=W['to'].to_numpy(); E['tob']=np.maximum(E.to1,E.to2)
base=E.lowp&E.low&E.lowc
E['vr']=E.tob/E.to_pre.clip(lower=0.1)          # 板上最大换手 / 板前 20 日均换手（放量倍数）
E['vr1']=E.to1/E.to_pre.clip(lower=0.1)
sets={'三低':base}
for lo,hi in ((0,2),(2,3),(3,5),(5,10),(10,1e9)):
    sets[f'三低｜放量{lo}~{hi if hi<1e9 else "∞"}倍']=base&(E.vr>=lo)&(E.vr<hi)
for lo,hi in ((0,5),(5,10),(10,15),(15,1e9)):
    sets[f'三低｜板上换手{lo}~{hi if hi<1e9 else "∞"}%']=base&(E.tob>=lo)&(E.tob<hi)
sets['三低｜放量≥3倍 且 板上换手<10%']=base&(E.vr>=3)&(E.tob<10)
sets['三低｜放量≥3倍 且 板上换手≥10%']=base&(E.vr>=3)&(E.tob>=10)
sets['三低｜放量<3倍 且 板上换手<10%']=base&(E.vr<3)&(E.tob<10)
sets['三低｜第一板放量≥3倍 且 板上换手<10%']=base&(E.vr1>=3)&(E.tob<10)
S=D.Sim(W,mret); rows=[]
for nm,m in sets.items():
    rs=[]
    for ev in E[m].itertuples():
        r=S.trade(ev,'都挂起点',hold=10)
        if r: rs.append({**r,'date':ev.date,'bull':ev.bull})
    R=pd.DataFrame(rs); st=D.stats(R,nm); st['事件']=int(m.sum()); rows.append(st)
Sm=pd.DataFrame(rows); Sm.to_csv('/home/claude/dbl3/dbl5_summary.csv',index=False,encoding='utf-8-sig')
pd.set_option('display.width',300); pd.set_option('display.max_columns',20); pd.set_option('display.max_rows',80)
print(Sm[['方案','笔数','事件','平均收益','中位','胜率','最差5%','年份为正','2015-20','2021-26']].round(4).to_string(index=False))
