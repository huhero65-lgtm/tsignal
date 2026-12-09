"""双涨停 + 三低 + 用户修正版三低一高：价 ≤ 30 元、低位、市值 ≤ 200 亿；一高 = 板上换手相对板前至少放量 5 倍。原 exp_dbl4：双涨停 + 三低（用户定义：价 ≤ 10 元、低位、市值 ≤ 200 亿）+ 板上换手分档；买点 / 持有天数对比（2026-12-09）。总市值 2023 年以前用本地 total_mv（元），之后用流通市值近似。在 research 目录下运行。"""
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
E['vr']=E.tob/E.to_pre.clip(lower=0.1)
m=base&(E.vr>=5)
S=D.Sim(W,mret); rows=[]
def lim_of(ev,mode):
    half1=ev.p0*(1+ev.g1/2); half_all=ev.p0+0.5*(ev.c2-ev.p0)
    if mode=='都挂起点': return ev.p0
    if mode=='牛市一板涨幅50%/熊市起点': return half1 if ev.bull else ev.p0
    if mode=='牛市两板总涨幅50%/熊市起点': return half_all if ev.bull else ev.p0
    if mode=='都挂两板总涨幅50%': return half_all
for nm,mm in (('价≤30三低+板上换手<10%',base&(E.tob<10)),('价≤30三低+板上换手<5%',base&(E.tob<5)),('价10~30元三低+板上换手<10%',base&(E.tob<10)&(RC[d0,jj]>10)),('价≤10三低+板上换手<10%',base&(E.tob<10)&(RC[d0,jj]<=10))):
  for mode in ('牛市一板涨幅50%/熊市起点','都挂起点'):
    for h in (10,20):
      rs=[]
      for ev in E[mm].itertuples():
        k,px=S.buy(ev,lim_of(ev,mode))
        if k is None: continue
        xs=S.exit(ev,k,px,hold=h)
        if not xs: continue
        ret=sum(w*(p/px-1) for _,p,w in xs)-D.COST; last=max(d for d,_,_ in xs)
        rs.append({'ret':ret,'ex':ret-(S.mk[last]/S.mk[k-1]-1),'days':last-k+1,'date':ev.date,'bull':ev.bull})
      R=pd.DataFrame(rs); st=D.stats(R,f'{nm}｜{mode}｜拿{h}天'); st['事件']=int(mm.sum()); st['成交率']=len(R)/max(int(mm.sum()),1)
      for v,lab in ((True,'牛市'),(False,'熊市')):
          g=R[R.bull==v]; st[f'{lab}笔数']=len(g); st[f'{lab}平均']=g.ret.mean()
      rows.append(st)
Sm=pd.DataFrame(rows); Sm.to_csv('/home/claude/dbl3/dbl8_summary.csv',index=False,encoding='utf-8-sig')
pd.set_option('display.width',300); pd.set_option('display.max_columns',20); pd.set_option('display.max_rows',80)
print(Sm[['方案','笔数','成交率','平均收益','胜率','最差5%','年份为正','2015-20','2021-26','牛市笔数','牛市平均','熊市笔数','熊市平均']].round(4).to_string(index=False))
