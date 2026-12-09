"""双涨停 + 三低（用户定义：价 ≤ 10 元、低位、市值 ≤ 200 亿）+ 板上换手分档；买点 / 持有天数对比（2026-12-09）。总市值 2023 年以前用本地 total_mv（元），之后用流通市值近似。在 research 目录下运行。"""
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
sets={'三低（市值≤200亿）':base,'三低+一高（板上换手≥10%）':base&(E.tob>=10),'三低+板上换手≥5%':base&(E.tob>=5),
      '三低+板上换手<10%':base&(E.tob<10),'三低+换手突增（板前≤3%·板上≥8%且4倍）':base&E.spike}
S=D.Sim(W,mret); rows=[]
for nm,m in sets.items():
  for bm in ('都挂起点','牛市中位/熊市起点'):
    for kwn,kw in (('拿10天',dict(hold=10)),('拿20天',dict(hold=20)),('推荐卖法',dict(stop=0.07,tgt='C2',tmax=10))):
      rs=[]
      for ev in E[m].itertuples():
        r=S.trade(ev,bm,**kw)
        if r: rs.append({**r,'date':ev.date,'bull':ev.bull})
      R=pd.DataFrame(rs); st=D.stats(R,f'{nm}｜{bm}｜{kwn}'); st['事件']=int(m.sum()); rows.append(st)
      if nm.startswith('三低（') and bm=='都挂起点' and kwn=='拿10天':
        for v,g in R.groupby('bull'): rows.append(D.stats(g,f'   ↳{"牛市" if v else "熊市"}'))
Sm=pd.DataFrame(rows); Sm.to_csv('/home/claude/dbl3/dbl4_summary.csv',index=False,encoding='utf-8-sig')
pd.set_option('display.width',300); pd.set_option('display.max_columns',20); pd.set_option('display.max_rows',80)
print(Sm[['方案','笔数','事件','平均收益','中位','胜率','最差5%','年份为正','2015-20','2021-26']].round(4).to_string(index=False))
