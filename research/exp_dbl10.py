"""双涨停 + 三低 + 定稿规则加止损的对比（拿满 10 天为上限）。原 exp_dbl4：双涨停 + 三低（用户定义：价 ≤ 10 元、低位、市值 ≤ 200 亿）+ 板上换手分档；买点 / 持有天数对比（2026-12-09）。总市值 2023 年以前用本地 total_mv（元），之后用流通市值近似。在 research 目录下运行。"""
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
E['cap']=cap; E['lowp']=RC[d0,jj]<=30; E['lowc']=E.cap<=200
TO=W['to'].to_numpy(); E['tob']=np.maximum(E.to1,E.to2)
base=E.lowp&E.low&E.lowc
m=base&(E.tob<10)
S=D.Sim(W,mret); rows=[]
C,O,L,DO=S.C,S.O,S.L,S.DO
def run(ev,k,px,stop,ref,mode):
    j=ev.j; lvl=(px if ref=='买入价' else ev.p0)*(1-stop) if stop else -1
    d=k
    while d<k+10 and d<S.n-1:
        if mode=='盘中' and stop and d>k and np.isfinite(L[d,j]) and L[d,j]<=lvl:
            return min(O[d,j],lvl), d
        if mode=='收盘' and stop and np.isfinite(C[d,j]) and C[d,j]<lvl:
            kk,p=S._sell_open(j,d)
            return (p,kk) if kk is not None else (C[d,j],d)
        d+=1
    d=min(k+9,S.n-1)
    while d>k and not np.isfinite(C[d,j]): d-=1
    return C[d,j], d
variants=[('不止损（定稿）',None,'买入价','收盘')]
for st in (0.05,0.08,0.10,0.15):
    variants.append((f'收盘跌破买入价{st:.0%}，次日开盘卖',st,'买入价','收盘'))
for st in (0.05,0.08,0.10):
    variants.append((f'盘中跌破买入价{st:.0%}就卖',st,'买入价','盘中'))
for st in (0.07,0.10):
    variants.append((f'收盘跌破起涨点{st:.0%}，次日开盘卖',st,'起点','收盘'))
for nm,stp,ref,mode in variants:
    rs=[]
    for ev in E[m].itertuples():
        k,px=S.buy(ev,ev.p0)
        if k is None or k+10>=S.n: continue
        p,last=run(ev,k,px,stp,ref,mode)
        ret=p/px-1-D.COST
        rs.append({'ret':ret,'ex':ret-(S.mk[last]/S.mk[k-1]-1),'days':last-k+1,'date':ev.date,'bull':ev.bull,'stopped':last<k+9})
    R=pd.DataFrame(rs); st=D.stats(R,nm); st['止损触发比例']=R.stopped.mean(); st['最差1%']=R.ret.quantile(0.01); st['最差单笔']=R.ret.min()
    rows.append(st)
Sm=pd.DataFrame(rows); Sm.to_csv('/home/claude/dbl3/dbl10_summary.csv',index=False,encoding='utf-8-sig')
pd.set_option('display.width',300); pd.set_option('display.max_columns',20); pd.set_option('display.max_rows',80)
print(Sm[['方案','笔数','平均收益','胜率','止损触发比例','最差5%','最差1%','最差单笔','年份为正','2015-20','2021-26']].round(4).to_string(index=False))
